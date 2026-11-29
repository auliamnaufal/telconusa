import json

import pytest

from app.assets.models import SerializedUnit
from app.core import ledger
from app.core.models import AuditLog


def balance(db, warehouse="WH-BDG"):
    db.expire_all()
    return ledger.get_balance(db, warehouse, "ONT-01")


def post(client, auth, serial, action, reason="tidak kembali dari lapangan", role="SCM_MANAGER", key=None):
    headers = auth(role)
    if key:
        headers["Idempotency-Key"] = key
    body = {} if reason is None else {"reason": reason}
    return client.post(f"/api/v1/assets/units/{serial}/{action}", json=body, headers=headers)


@pytest.fixture
def returned_unit(seeded_db, svc, issue_unit):
    serial = issue_unit()
    svc.mark_returned(seeded_db, serial_numbers=[serial])
    seeded_db.commit()
    return serial


def test_unit_with_technician_can_be_marked_lost_and_stays_out_of_available_stock(client, auth, seeded_db, issue_unit, unit_of):
    serial = issue_unit()
    seeded_db.commit()
    before = balance(seeded_db)
    snapshot = (before.qty_physical, before.qty_available, before.qty_damaged)

    response = post(client, auth, serial, "mark-lost", role="WAREHOUSE_STAFF")

    assert response.status_code == 200
    assert response.json()["status"] == "LOST"
    assert response.json()["history"][-1]["to_status"] == "LOST"
    after = balance(seeded_db)
    assert (after.qty_physical, after.qty_available, after.qty_damaged) == snapshot
    assert unit_of(serial).status == "LOST"
    audit = seeded_db.query(AuditLog).filter_by(entity_id=serial, action="UNIT_MARKED_LOST").one()
    assert json.loads(audit.detail)["reason"] == "tidak kembali dari lapangan"


def test_installed_unit_can_be_marked_lost(client, auth, seeded_db, svc, issue_unit):
    serial = issue_unit()
    svc.mark_installed(seeded_db, serial_numbers=[serial], ticket_code="TKT-000001")
    seeded_db.commit()

    response = post(client, auth, serial, "mark-lost")

    assert response.status_code == 200
    assert response.json()["status"] == "LOST"


def test_unit_in_stock_cannot_be_marked_lost(client, auth, seeded_db):
    serial = seeded_db.query(SerializedUnit).filter_by(status="IN_STOCK").first().serial_number

    response = post(client, auth, serial, "mark-lost")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "INVALID_TRANSITION"


def test_write_off_of_a_faulty_unit_removes_it_from_the_damaged_balance(client, auth, seeded_db, returned_unit):
    inspected = client.post(
        f"/api/v1/assets/units/{returned_unit}/inspect", json={"result": "FAULTY", "notes": None}, headers=auth("WAREHOUSE_STAFF")
    )
    assert inspected.status_code == 200
    before = balance(seeded_db)
    snapshot = (before.qty_physical, before.qty_damaged, before.qty_available)

    response = post(client, auth, returned_unit, "write-off", reason="papan sirkuit terbakar")

    assert response.status_code == 200
    assert response.json()["status"] == "WRITTEN_OFF"
    after = balance(seeded_db)
    assert (after.qty_physical, after.qty_damaged, after.qty_available) == (snapshot[0] - 1, snapshot[1] - 1, snapshot[2])
    assert seeded_db.query(AuditLog).filter_by(entity_id=returned_unit, action="UNIT_WRITTEN_OFF").count() == 1


def test_write_off_of_a_lost_unit_leaves_the_balance_alone(client, auth, seeded_db, issue_unit):
    serial = issue_unit()
    seeded_db.commit()
    assert post(client, auth, serial, "mark-lost").status_code == 200
    before = balance(seeded_db)
    snapshot = (before.qty_physical, before.qty_damaged, before.qty_available)

    response = post(client, auth, serial, "write-off", reason="hilang lebih dari 30 hari")

    assert response.status_code == 200
    after = balance(seeded_db)
    assert (after.qty_physical, after.qty_damaged, after.qty_available) == snapshot


def test_written_off_unit_cannot_change_again(client, auth, seeded_db, issue_unit):
    serial = issue_unit()
    seeded_db.commit()
    assert post(client, auth, serial, "mark-lost").status_code == 200
    assert post(client, auth, serial, "write-off").status_code == 200

    for action in ("write-off", "mark-lost"):
        response = post(client, auth, serial, action)
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "INVALID_TRANSITION"


def test_warehouse_staff_cannot_write_off(client, auth, seeded_db, issue_unit):
    serial = issue_unit()
    seeded_db.commit()
    assert post(client, auth, serial, "mark-lost").status_code == 200

    assert post(client, auth, serial, "write-off", role="WAREHOUSE_STAFF").status_code == 403


@pytest.mark.parametrize("action", ["mark-lost", "write-off"])
@pytest.mark.parametrize("reason", [None, "", "   "])
def test_reason_is_required(client, auth, seeded_db, issue_unit, action, reason):
    serial = issue_unit()
    seeded_db.commit()

    response = post(client, auth, serial, action, reason=reason)

    assert response.status_code == 422


def test_mark_lost_is_idempotent_with_the_same_key(client, auth, seeded_db, issue_unit):
    serial = issue_unit()
    seeded_db.commit()

    first = post(client, auth, serial, "mark-lost", key="lost-1")
    second = post(client, auth, serial, "mark-lost", key="lost-1")

    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert seeded_db.query(AuditLog).filter_by(entity_id=serial, action="UNIT_MARKED_LOST").count() == 1

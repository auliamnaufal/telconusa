import pytest

from app.assets.models import SerializedUnit
from app.core import ledger
from app.core.models import AuditLog


@pytest.fixture
def returned_unit(seeded_db, svc, issue_unit):
    serial = issue_unit(warehouse="WH-BDG")
    svc.mark_returned(seeded_db, serial_numbers=[serial])
    seeded_db.commit()
    return serial


def balance(db):
    db.expire_all()
    return ledger.get_balance(db, "WH-BDG", "ONT-01")


def inspect(client, auth, serial, result, role="WAREHOUSE_STAFF", key=None, notes="cek fisik"):
    headers = auth(role)
    if key:
        headers["Idempotency-Key"] = key
    return client.post(f"/api/v1/assets/units/{serial}/inspect", json={"result": result, "notes": notes}, headers=headers)


def test_returned_unit_is_not_available_before_inspection(seeded_db, returned_unit):
    stock = balance(seeded_db)
    assert (stock.qty_physical, stock.qty_available) == (19, 19)
    assert seeded_db.get(SerializedUnit, returned_unit).status == "RETURNED"


def test_good_result_puts_the_unit_back_in_stock_and_raises_the_balance(client, auth, seeded_db, returned_unit):
    response = inspect(client, auth, returned_unit, "GOOD")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "IN_STOCK"
    assert (body["stock_request_no"], body["technician_employee_id"]) == (None, None)
    assert [(row["from_status"], row["to_status"]) for row in body["history"]][-2:] == [
        ("WITH_TECHNICIAN", "RETURNED"),
        ("RETURNED", "IN_STOCK"),
    ]
    stock = balance(seeded_db)
    assert (stock.qty_physical, stock.qty_available, stock.qty_damaged) == (20, 20, 0)


def test_faulty_result_raises_damaged_but_not_available(client, auth, seeded_db, returned_unit):
    response = inspect(client, auth, returned_unit, "FAULTY")

    assert response.status_code == 200 and response.json()["status"] == "FAULTY"
    stock = balance(seeded_db)
    assert (stock.qty_physical, stock.qty_damaged, stock.qty_available) == (20, 1, 19)


@pytest.mark.parametrize("serial_source", ["in_stock", "inspected"])
def test_unit_that_is_not_returned_cannot_be_inspected(client, auth, seeded_db, returned_unit, serial_source):
    if serial_source == "inspected":
        assert inspect(client, auth, returned_unit, "GOOD").status_code == 200
        serial = returned_unit
    else:
        serial = seeded_db.query(SerializedUnit).filter_by(warehouse_code="WH-BDG", status="IN_STOCK").first().serial_number

    response = inspect(client, auth, serial, "GOOD")

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "INVALID_TRANSITION"
    assert error["details"]["requested"] == "IN_STOCK" and "allowed" in error["details"]


def test_inspection_writes_an_audit_row_with_actor_and_correlation_id(client, auth, seeded_db, returned_unit):
    headers = auth("SCM_MANAGER", sub="EMP-0007")
    headers["X-Correlation-Id"] = "ORD-2026-000123"
    response = client.post(
        f"/api/v1/assets/units/{returned_unit}/inspect", json={"result": "GOOD", "notes": "ok"}, headers=headers
    )
    assert response.status_code == 200

    seeded_db.expire_all()
    row = seeded_db.query(AuditLog).filter_by(entity="SerializedUnit", entity_id=returned_unit).one()
    assert (row.actor, row.role, row.action, row.correlation_id) == ("EMP-0007", "SCM_MANAGER", "UNIT_INSPECTED", "ORD-2026-000123")


def test_repeating_the_same_idempotency_key_does_not_count_the_unit_twice(client, auth, seeded_db, returned_unit):
    first = inspect(client, auth, returned_unit, "GOOD", key="insp-1")
    second = inspect(client, auth, returned_unit, "GOOD", key="insp-1")

    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert balance(seeded_db).qty_physical == 20


def test_only_warehouse_roles_can_inspect_and_the_result_is_validated(client, auth, seeded_db, returned_unit):
    assert inspect(client, auth, returned_unit, "GOOD", role="PROCUREMENT_STAFF").status_code == 403
    assert inspect(client, auth, returned_unit, "GOOD", role="DIRECTOR").status_code == 403
    assert inspect(client, auth, returned_unit, "MAYBE").status_code == 422
    assert client.post(f"/api/v1/assets/units/{returned_unit}/inspect", json={"result": "GOOD"}).status_code == 401
    assert inspect(client, auth, "SN-ONT-2026-999999", "GOOD").status_code == 404

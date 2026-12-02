import pytest

from app.core.errors import ScmError


def give(issue_unit, technician, count, start=1):
    """Keluarkan `count` unit ke teknisi, masing-masing lewat permintaan barang sendiri."""
    return [
        issue_unit(request_no=f"SR-2026-{n:06d}", technician=technician, ticket=f"TKT-{n:06d}")
        for n in range(start, start + count)
    ]


def test_tenth_unit_is_allowed_and_the_eleventh_is_refused(seeded_db, svc, issue_unit):
    give(issue_unit, "EMP-0042", 9)
    give(issue_unit, "EMP-0042", 1, start=10)  # sekarang tepat 10

    with pytest.raises(ScmError) as caught:
        give(issue_unit, "EMP-0042", 1, start=11)

    error = caught.value
    assert (error.code, error.status) == ("TECHNICIAN_LIMIT_EXCEEDED", 409)
    assert error.details == {"current": 10, "requested": 1, "limit": 10}


def test_refused_issue_leaves_the_unit_reserved(seeded_db, svc, issue_unit, unit_of):
    give(issue_unit, "EMP-0042", 10)
    (serial,) = svc.reserve_units(seeded_db, item_sku="ONT-01", warehouse_code="WH-BDG", qty=1, stock_request_no="SR-2026-000099")

    with pytest.raises(ScmError):
        svc.mark_with_technician(
            seeded_db, stock_request_no="SR-2026-000099", serial_numbers=[serial], technician_employee_id="EMP-0042"
        )

    assert unit_of(serial).status == "RESERVED"


def test_installed_and_returned_units_do_not_count(seeded_db, svc, issue_unit):
    held = give(issue_unit, "EMP-0042", 10)
    svc.mark_installed(seeded_db, serial_numbers=[held[0]], ticket_code="TKT-000001")
    svc.mark_returned(seeded_db, serial_numbers=[held[1]])

    give(issue_unit, "EMP-0042", 2, start=11)  # kembali tepat 10, tidak ditolak


def test_limit_is_per_technician(seeded_db, svc, issue_unit):
    give(issue_unit, "EMP-0042", 10)
    give(issue_unit, "EMP-0043", 1, start=11)


def test_holdings_endpoint_lists_units_held_by_the_technician(client, auth, seeded_db, svc, issue_unit):
    held = give(issue_unit, "EMP-0042", 3)
    svc.mark_installed(seeded_db, serial_numbers=[held[0]], ticket_code="TKT-000001")
    seeded_db.commit()

    response = client.get("/api/v1/assets/technicians/EMP-0042", headers=auth("SCM_MANAGER"))

    assert response.status_code == 200
    body = response.json()
    assert (body["employee_id"], body["count"], body["limit"]) == ("EMP-0042", 2, 10)
    assert sorted(row["serial_number"] for row in body["units"]) == sorted(held[1:])
    assert {row["status"] for row in body["units"]} == {"WITH_TECHNICIAN"}


def test_holdings_for_a_technician_with_nothing_is_empty(client, auth, seeded_db):
    response = client.get("/api/v1/assets/technicians/EMP-9999", headers=auth("WAREHOUSE_STAFF"))

    assert response.status_code == 200
    assert response.json() == {"employee_id": "EMP-9999", "count": 0, "limit": 10, "units": []}


def test_holdings_require_an_scm_role(client, auth, seeded_db):
    assert client.get("/api/v1/assets/technicians/EMP-0042").status_code == 401
    assert client.get("/api/v1/assets/technicians/EMP-0042", headers=auth("FINANCE_MANAGER")).status_code == 403

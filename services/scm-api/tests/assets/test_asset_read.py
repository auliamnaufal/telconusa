from app.assets.models import SerializedUnit


def test_list_units_paginates_and_filters(client, auth, seeded_db):
    response = client.get("/api/v1/assets/units?warehouse_code=WH-BDG&item_sku=ONT-01&limit=5", headers=auth("WAREHOUSE_STAFF"))

    assert response.status_code == 200
    assert len(response.json()) == 5
    assert response.headers["X-Total-Count"] == "20"
    assert {row["warehouse_code"] for row in response.json()} == {"WH-BDG"}
    assert set(response.json()[0]) >= {"serial_number", "item_sku", "status", "technician_employee_id", "received_at"}

    page2 = client.get("/api/v1/assets/units?warehouse_code=WH-BDG&limit=5&page=2", headers=auth("WAREHOUSE_STAFF")).json()
    assert {row["serial_number"] for row in page2}.isdisjoint({row["serial_number"] for row in response.json()})


def test_list_units_filters_by_status_technician_and_serial(client, auth, seeded_db, svc, issue_unit):
    serial = issue_unit(technician="EMP-0042")
    seeded_db.commit()

    by_status = client.get("/api/v1/assets/units?status=WITH_TECHNICIAN", headers=auth("SCM_MANAGER")).json()
    assert [row["serial_number"] for row in by_status] == [serial]
    by_tech = client.get("/api/v1/assets/units?technician_employee_id=EMP-0042", headers=auth("SCM_MANAGER")).json()
    assert [row["serial_number"] for row in by_tech] == [serial]
    by_serial = client.get(f"/api/v1/assets/units?serial_number={serial}", headers=auth("DIRECTOR")).json()
    assert [row["serial_number"] for row in by_serial] == [serial]
    assert client.get("/api/v1/assets/units?status=FAULTY&warehouse_code=WH-BDG", headers=auth("SCM_MANAGER")).json() == []


def test_unit_detail_shows_all_four_steps_in_order(client, auth, seeded_db, svc, issue_unit):
    serial = issue_unit()
    svc.mark_installed(seeded_db, serial_numbers=[serial], ticket_code="TKT-000001")
    seeded_db.commit()

    response = client.get(f"/api/v1/assets/units/{serial}", headers=auth("PROCUREMENT_STAFF"))

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "INSTALLED" and body["installed_ticket_code"] == "TKT-000001"
    assert [(row["from_status"], row["to_status"]) for row in body["history"]] == [
        (None, "IN_STOCK"),
        ("IN_STOCK", "RESERVED"),
        ("RESERVED", "WITH_TECHNICIAN"),
        ("WITH_TECHNICIAN", "INSTALLED"),
    ]
    assert body["history"][-1]["ref"] == "TKT-000001"
    assert body["history"][-1]["at"].endswith("+07:00")


def test_unknown_serial_is_404_in_the_standard_error_format(client, auth, seeded_db):
    response = client.get("/api/v1/assets/units/SN-ONT-2026-999999", headers=auth("SCM_MANAGER"))

    assert response.status_code == 404
    error = response.json()["error"]
    assert error["code"] == "UNIT_NOT_FOUND"
    assert set(error) == {"code", "message", "details", "correlation_id"}


def test_read_endpoints_require_an_scm_role(client, auth, seeded_db):
    assert client.get("/api/v1/assets/units").status_code == 401
    assert client.get("/api/v1/assets/units", headers=auth("FINANCE_MANAGER")).status_code == 403
    assert seeded_db.query(SerializedUnit).count() > 0

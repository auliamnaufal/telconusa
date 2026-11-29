"""SCM-D-09: skenario demo utama (spec bagian 11), lewat event bertanda tangan dan API HTTP.

`ticket.created` -> `READY_TO_ISSUE` -> `ticket.assigned` -> issue -> `ticket.items_reported`
-> `RETURNED` -> pemeriksaan unit.
"""
import pytest

from app.assets.models import SerializedUnit
from app.core import ledger
from app.main import app

from e2e_support import assert_balances_match_units, request_of, unit

ISSUE_BODY = {"lines": [{"item_sku": "ONT-01", "qty": 1}, {"item_sku": "CBL-FO", "qty": 50}]}


def _inspect_route_exists() -> bool:
    return any(getattr(route, "path", "") == "/api/v1/assets/units/{serial_number}/inspect" for route in app.routes)


def _issue(client, auth, stock_request_no):
    response = client.post(
        f"/api/v1/stock-requests/{stock_request_no}/issue", json=ISSUE_BODY, headers=auth("WAREHOUSE_STAFF", "EMP-0020")
    )
    assert response.status_code == 200, response.text
    return response.json()


def _report(send, request, lines):
    response = send(
        "ticket.items_reported",
        {"ticket_code": request.ticket_code, "stock_request_no": request.stock_request_no, "reported_by": "EMP-0042",
         "lines": lines, "reported_at": "2026-11-25T15:00:00+07:00"},
    )
    assert response.status_code == 200, response.text


def test_installation_ticket_runs_from_created_to_returned(
    client, auth, send, open_ticket, seeded_db, events_of, validate_event
):
    assert_balances_match_units(seeded_db)
    ont_before = ledger.get_balance(seeded_db, "WH-BDG", "ONT-01").qty_physical

    # 1. ticket.created: stok cukup, langsung direservasi.
    request = open_ticket("TKT-000901", technician=None)
    assert request.status == "READY_TO_ISSUE"
    assert [data["stock_request_no"] for _, data, _ in events_of("stockrequest.ready")] == [request.stock_request_no]
    assert_balances_match_units(seeded_db)

    # 2. ticket.assigned mengisi teknisi tanpa mengubah status.
    assigned = send(
        "ticket.assigned",
        {"ticket_code": "TKT-000901", "subscription_code": "SUB-000901", "technician_employee_id": "EMP-0042",
         "assigned_by": "EMP-0010", "city_code": "BDG", "assigned_at": "2026-11-25T10:00:00+07:00"},
    )
    assert assigned.status_code == 200, assigned.text
    request = request_of(seeded_db, "TKT-000901")
    assert (request.status, request.technician_employee_id) == ("READY_TO_ISSUE", "EMP-0042")

    # 3. Gudang mengeluarkan paket ke teknisi.
    assert _issue(client, auth, request.stock_request_no)["status"] == "ISSUED"
    issued = [data for _, data, _ in events_of("stock.issued")]
    assert len(issued) == 1
    validate_event("stock.issued", issued[0])
    ont_line = next(line for line in issued[0]["lines"] if line["item_sku"] == "ONT-01")
    [serial] = ont_line["serial_numbers"]
    assert unit(seeded_db, serial).status == "WITH_TECHNICIAN"

    # 4. Teknisi melapor: ONT terpasang, sisa kabel kembali.
    _report(send, request, [
        {"item_sku": "ONT-01", "used": 1, "returned": 0, "serial_numbers_installed": [serial]},
        {"item_sku": "CBL-FO", "used": 30, "returned": 20},
    ])
    request = request_of(seeded_db, "TKT-000901")
    assert request.status == "RETURNED" and request.discrepancy is False
    returned = [data for _, data, _ in events_of("stock.returned")]
    assert len(returned) == 1 and returned[0]["has_discrepancy"] is False
    validate_event("stock.returned", returned[0])

    # Nomor seri di stock.issued adalah unit yang kini INSTALLED di tiket itu.
    installed = unit(seeded_db, serial)
    assert (installed.status, installed.installed_ticket_code) == ("INSTALLED", "TKT-000901")

    seeded_db.expire_all()
    assert ledger.get_balance(seeded_db, "WH-BDG", "ONT-01").qty_physical == ont_before - 1
    cable = ledger.get_balance(seeded_db, "WH-BDG", "CBL-FO")
    assert (cable.qty_physical, cable.qty_reserved) == (18500 - 50 + 20, 0)
    assert_balances_match_units(seeded_db)


@pytest.mark.skipif(not _inspect_route_exists(), reason="Pemeriksaan unit retur menunggu SCM-C-03")
def test_unused_ont_is_inspected_back_into_stock(client, auth, send, open_ticket, seeded_db):
    request = open_ticket("TKT-000902")
    issued = _issue(client, auth, request.stock_request_no)
    assert issued["status"] == "ISSUED"
    serial = _issued_serial(seeded_db, request.stock_request_no)
    seeded_db.expire_all()
    available_before = ledger.get_available(seeded_db, "WH-BDG", "ONT-01")

    _report(send, request, [
        {"item_sku": "ONT-01", "used": 0, "returned": 1},
        {"item_sku": "CBL-FO", "used": 50, "returned": 0},
    ])
    assert unit(seeded_db, serial).status == "RETURNED"
    assert ledger.get_available(seeded_db, "WH-BDG", "ONT-01") == available_before, "belum diperiksa"

    response = client.post(
        f"/api/v1/assets/units/{serial}/inspect", json={"result": "GOOD", "notes": "Segel utuh"},
        headers=auth("WAREHOUSE_STAFF", "EMP-0020"),
    )
    assert response.status_code == 200, response.text
    assert unit(seeded_db, serial).status == "IN_STOCK"
    seeded_db.expire_all()
    assert ledger.get_available(seeded_db, "WH-BDG", "ONT-01") == available_before + 1
    assert_balances_match_units(seeded_db)


def _issued_serial(db, stock_request_no: str) -> str:
    db.expire_all()
    [row] = db.query(SerializedUnit.serial_number).filter_by(stock_request_no=stock_request_no).all()
    return row[0]

import pytest

from app.assets.models import SerializedUnit, UnitStatusLog
from app.core import ledger
from app.core.errors import ScmError


def logs(db, serial):
    db.expire_all()
    return db.query(UnitStatusLog).filter_by(serial_number=serial).all()


def test_register_units_creates_in_stock_units_with_sequential_serials_and_a_log(seeded_db, svc):
    serials = svc.register_units(seeded_db, item_sku="ONT-01", warehouse_code="WH-BDG", qty=3, gr_no="GR-2026-0001")

    assert len(serials) == 3 and len(set(serials)) == 3
    assert all(serial.startswith("SN-ONT-") for serial in serials)
    for serial in serials:
        unit = seeded_db.get(SerializedUnit, serial)
        assert (unit.status, unit.warehouse_code, unit.received_gr_no) == ("IN_STOCK", "WH-BDG", "GR-2026-0001")
        assert unit.received_at is not None
        (row,) = logs(seeded_db, serial)
        assert (row.from_status, row.to_status, row.ref) == (None, "IN_STOCK", "GR-2026-0001")


def test_register_units_rejects_non_serialized_items(seeded_db, svc):
    with pytest.raises(ScmError) as caught:
        svc.register_units(seeded_db, item_sku="CBL-FO", warehouse_code="WH-BDG", qty=1, gr_no="GR-2026-0001")
    assert caught.value.code == "ITEM_NOT_SERIALIZED"


def test_reserve_units_takes_the_oldest_first(seeded_db, svc):
    oldest = (
        seeded_db.query(SerializedUnit)
        .filter_by(item_sku="ONT-01", warehouse_code="WH-BDG", status="IN_STOCK")
        .order_by(SerializedUnit.received_at, SerializedUnit.serial_number)
        .limit(2)
        .all()
    )

    taken = svc.reserve_units(seeded_db, item_sku="ONT-01", warehouse_code="WH-BDG", qty=2, stock_request_no="SR-2026-000001")

    assert taken == [unit.serial_number for unit in oldest]
    for serial in taken:
        unit = seeded_db.get(SerializedUnit, serial)
        assert (unit.status, unit.stock_request_no) == ("RESERVED", "SR-2026-000001")


def test_reserve_units_with_a_shortage_changes_nothing(seeded_db, svc):
    with pytest.raises(ScmError) as caught:
        svc.reserve_units(seeded_db, item_sku="ONT-01", warehouse_code="WH-BDG", qty=21, stock_request_no="SR-2026-000001")

    assert caught.value.code == "INSUFFICIENT_STOCK" and caught.value.status == 409
    assert caught.value.details["available"] == 20
    seeded_db.expire_all()
    assert seeded_db.query(SerializedUnit).filter_by(status="RESERVED").count() == 0
    assert seeded_db.query(UnitStatusLog).filter(UnitStatusLog.to_status == "RESERVED").count() == 0


def test_release_units_returns_reserved_units_to_stock(seeded_db, svc):
    taken = svc.reserve_units(seeded_db, item_sku="ONT-01", warehouse_code="WH-BDG", qty=2, stock_request_no="SR-2026-000001")

    svc.release_units(seeded_db, stock_request_no="SR-2026-000001")

    for serial in taken:
        unit = seeded_db.get(SerializedUnit, serial)
        assert (unit.status, unit.stock_request_no) == ("IN_STOCK", None)
    assert svc.units_for_request(seeded_db, stock_request_no="SR-2026-000001") == []


def test_released_units_can_be_reserved_again(seeded_db, svc):
    svc.reserve_units(seeded_db, item_sku="ONT-01", warehouse_code="WH-BDG", qty=20, stock_request_no="SR-2026-000001")
    svc.release_units(seeded_db, stock_request_no="SR-2026-000001")
    again = svc.reserve_units(seeded_db, item_sku="ONT-01", warehouse_code="WH-BDG", qty=20, stock_request_no="SR-2026-000002")
    assert len(again) == 20


def test_mark_with_technician_only_accepts_units_reserved_for_that_request(seeded_db, svc):
    (mine,) = svc.reserve_units(seeded_db, item_sku="ONT-01", warehouse_code="WH-BDG", qty=1, stock_request_no="SR-2026-000001")
    (other,) = svc.reserve_units(seeded_db, item_sku="ONT-01", warehouse_code="WH-BDG", qty=1, stock_request_no="SR-2026-000002")

    with pytest.raises(ScmError) as caught:
        svc.mark_with_technician(
            seeded_db, stock_request_no="SR-2026-000001", serial_numbers=[mine, other], technician_employee_id="EMP-0042"
        )
    assert caught.value.code == "SERIAL_NOT_RESERVED" and caught.value.status == 409
    assert seeded_db.get(SerializedUnit, mine).status == "RESERVED", "gagal sebagian tidak mengubah unit yang sah"

    assert svc.mark_with_technician(
        seeded_db, stock_request_no="SR-2026-000001", serial_numbers=[mine], technician_employee_id="EMP-0042"
    ) == [mine]
    unit = seeded_db.get(SerializedUnit, mine)
    assert (unit.status, unit.technician_employee_id) == ("WITH_TECHNICIAN", "EMP-0042")


def test_invalid_transition_answers_409_with_allowed_states(seeded_db, svc):
    from fastapi import HTTPException

    unit = seeded_db.query(SerializedUnit).filter_by(item_sku="ONT-01", warehouse_code="WH-BDG", status="IN_STOCK").first()

    with pytest.raises(HTTPException) as caught:
        svc.mark_installed(seeded_db, serial_numbers=[unit.serial_number], ticket_code="TKT-000001")

    assert caught.value.status_code == 409
    assert caught.value.detail["code"] == "INVALID_TRANSITION"
    assert caught.value.detail["details"]["allowed"] == ["FAULTY", "RESERVED"]


def test_every_status_change_writes_one_log_row_in_order(seeded_db, svc, issue_unit):
    from app.assets.service import history

    serial = issue_unit()
    svc.mark_installed(seeded_db, serial_numbers=[serial], ticket_code="TKT-000001")

    steps = [(row.from_status, row.to_status) for row in history(seeded_db, serial)]
    assert steps == [
        (None, "IN_STOCK"),
        ("IN_STOCK", "RESERVED"),
        ("RESERVED", "WITH_TECHNICIAN"),
        ("WITH_TECHNICIAN", "INSTALLED"),
    ]
    unit = seeded_db.get(SerializedUnit, serial)
    assert (unit.status, unit.installed_ticket_code) == ("INSTALLED", "TKT-000001")


def test_mark_returned_skips_faulty_units_and_changes_only_the_rest(seeded_db, svc):
    ledger.reserve(seeded_db, warehouse_code="WH-BDG", item_sku="ONT-01", qty=2, ref_type="STOCK_REQUEST", ref_no="SR-2026-000001")
    first, second = svc.reserve_units(seeded_db, item_sku="ONT-01", warehouse_code="WH-BDG", qty=2, stock_request_no="SR-2026-000001")
    svc.mark_with_technician(seeded_db, stock_request_no="SR-2026-000001", serial_numbers=[first, second], technician_employee_id="EMP-0042")
    svc.mark_faulty(seeded_db, serial_number=second, notes="port patah")

    svc.mark_returned(seeded_db, serial_numbers=[first, second])

    assert seeded_db.get(SerializedUnit, first).status == "RETURNED"
    assert seeded_db.get(SerializedUnit, second).status == "FAULTY"
    assert len([row for row in logs(seeded_db, second) if row.to_status == "RETURNED"]) == 0


def test_units_for_request_follow_the_unit_through_issue(seeded_db, svc, issue_unit):
    serial = issue_unit(request_no="SR-2026-000007")
    assert svc.units_for_request(seeded_db, stock_request_no="SR-2026-000007") == [serial]


def test_dispatch_and_receive_move_units_between_warehouses_and_keep_history(seeded_db, svc):
    moved = svc.dispatch_units(seeded_db, item_sku="ONT-01", from_warehouse_code="WH-BKS", qty=2, transfer_no="TRF-2026-0001")

    in_transit = seeded_db.get(SerializedUnit, moved[0])
    assert (in_transit.warehouse_code, in_transit.status) == ("WH-BKS", "IN_STOCK")
    with pytest.raises(ScmError):  # unit dalam perjalanan tidak bisa direservasi sampai diterima
        svc.reserve_units(seeded_db, item_sku="ONT-01", warehouse_code="WH-BKS", qty=38, stock_request_no="SR-2026-000001")

    assert svc.receive_units(seeded_db, transfer_no="TRF-2026-0001", to_warehouse_code="WH-SBY") == moved
    for serial in moved:
        unit = seeded_db.get(SerializedUnit, serial)
        assert (unit.warehouse_code, unit.status, unit.stock_request_no) == ("WH-SBY", "IN_STOCK", None)
        from app.assets.service import history

        assert [row.ref for row in history(seeded_db, serial)] == ["SEED", "TRF-2026-0001:DISPATCH", "TRF-2026-0001:RECEIVE"]


def test_dispatch_with_a_shortage_changes_nothing(seeded_db, svc):
    with pytest.raises(ScmError) as caught:
        svc.dispatch_units(seeded_db, item_sku="ONT-01", from_warehouse_code="WH-SBY", qty=16, transfer_no="TRF-2026-0001")
    assert caught.value.code == "INSUFFICIENT_STOCK"
    seeded_db.expire_all()
    assert seeded_db.query(SerializedUnit).filter(SerializedUnit.stock_request_no == "TRF-2026-0001").count() == 0

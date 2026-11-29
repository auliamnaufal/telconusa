"""Fixture Slice C: implementasi nyata `AssetService` di atas data seed, dan helper alur ONT."""
import pytest

from app.assets.models import SerializedUnit
from app.assets.service import AssetService
from app.core import ledger


@pytest.fixture
def svc():
    return AssetService()


@pytest.fixture
def issue_unit(seeded_db, svc):
    """Jalankan reservasi -> pengeluaran sampai `WITH_TECHNICIAN` seperti Slice A; kembalikan nomor serinya."""

    def _issue(request_no="SR-2026-000001", warehouse="WH-BDG", technician="EMP-0042", ticket="TKT-000001"):
        ledger.reserve(seeded_db, warehouse_code=warehouse, item_sku="ONT-01", qty=1, ref_type="STOCK_REQUEST", ref_no=request_no)
        (serial,) = svc.reserve_units(seeded_db, item_sku="ONT-01", warehouse_code=warehouse, qty=1, stock_request_no=request_no)
        ledger.issue(seeded_db, warehouse_code=warehouse, item_sku="ONT-01", qty=1, ref_type="STOCK_REQUEST", ref_no=request_no)
        svc.mark_with_technician(seeded_db, stock_request_no=request_no, serial_numbers=[serial], technician_employee_id=technician)
        return serial

    return _issue


@pytest.fixture
def unit_of(seeded_db):
    def _get(serial: str) -> SerializedUnit:
        seeded_db.expire_all()
        return seeded_db.get(SerializedUnit, serial)

    return _get

"""Pembantu tes SCM-D-09 yang bukan fixture (diimpor oleh conftest dan berkas tes)."""
from app.assets.models import SerializedUnit
from app.core import ledger
from app.core.models import InventoryBalance, Item
from app.stock.models import StockRequest

# Unit yang tercatat di `qty_physical` gudang (lihat tests/core/test_seed_data.py).
LIVE_UNIT_STATUSES = ("IN_STOCK", "RESERVED", "FAULTY")


def ticket(ticket_code: str, city: str = "BDG", items=None) -> dict:
    items = items if items is not None else [("ONT-01", 1, "UNIT"), ("CBL-FO", 50, "METER")]
    return {
        "ticket_code": ticket_code,
        "type": "INSTALLATION",
        "order_no": "ORD-2026-000901",
        "subscription_code": "SUB-000901",
        "customer_code": "CUS-000901",
        "install_address": {"address_code": "ADR-000901", "address": "Jl. Dago No. 12", "city_code": city, "postal_code": "40135"},
        "recipient": {"name": "Andi", "whatsapp": "6281234567890", "email": "andi@gmail.com"},
        "required_items": [{"item_sku": sku, "qty": qty, "unit": unit} for sku, qty, unit in items],
    }


def request_of(db, ticket_code: str) -> StockRequest:
    db.expire_all()
    return db.query(StockRequest).filter_by(ticket_code=ticket_code).one()


def unit(db, serial_number: str) -> SerializedUnit:
    db.expire_all()
    return db.get(SerializedUnit, serial_number)


def assert_balances_match_units(db) -> None:
    """Invarian seed (spec): untuk SKU serial, `qty_physical` = unit hidup dan `qty_damaged` = unit FAULTY."""
    db.expire_all()
    serialized = [item.sku for item in db.query(Item).filter(Item.is_serialized.is_(True))]
    for balance in db.query(InventoryBalance).filter(InventoryBalance.item_sku.in_(serialized)):
        units = db.query(SerializedUnit).filter_by(item_sku=balance.item_sku, warehouse_code=balance.warehouse_code)
        live = units.filter(SerializedUnit.status.in_(LIVE_UNIT_STATUSES)).count()
        reserved = units.filter(SerializedUnit.status == "RESERVED").count()
        faulty = units.filter(SerializedUnit.status == "FAULTY").count()
        where = f"{balance.item_sku}@{balance.warehouse_code}"
        assert balance.qty_physical == live, where
        assert balance.qty_reserved == reserved, where
        assert balance.qty_damaged == faulty, where
        assert ledger.get_available(db, balance.warehouse_code, balance.item_sku) >= 0, where

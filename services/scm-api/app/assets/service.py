"""Logika bisnis Slice C: register unit bernomor seri, riwayat status, dan pemeriksaan retur.

Semua fungsi berjalan di transaksi pemanggil dan tidak melakukan commit. Setiap perubahan status
unit lewat `_move`, satu-satunya tempat yang menulis `UnitStatusLog` dan memeriksa mesin status
`UNIT`. Saldo hanya berubah lewat `app.core.ledger`.
"""
import threading
import time
import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.assets.models import SerializedUnit, UnitStatusLog
from app.core import audit, clock, ledger, machines
from app.core.auth import Actor
from app.core.codes import new_serial_number
from app.core.errors import ScmError
from app.core.models import Item, Warehouse

SYSTEM_ACTOR = "system"
REF_TYPE = "UNIT"
TECHNICIAN_UNIT_LIMIT = 10  # brief: satu teknisi memegang maksimal 10 unit ONT (SCM-C-06)


# ---------------------------------------------------------------------------- pembacaan


def get_unit(db: Session, serial_number: str, for_update: bool = False) -> SerializedUnit:
    query = db.query(SerializedUnit).filter(SerializedUnit.serial_number == serial_number)
    if for_update:
        query = query.with_for_update()
    unit = query.first()
    if unit is None:
        raise ScmError("UNIT_NOT_FOUND", f"Unit {serial_number} tidak ditemukan", 404, {"serial_number": serial_number})
    return unit


def _units(db: Session, serial_numbers: list[str], for_update: bool = True) -> list[SerializedUnit]:
    """Unit menurut urutan `serial_numbers`; nomor seri yang tak dikenal menjawab `404 UNIT_NOT_FOUND`."""
    if not serial_numbers:
        return []
    query = db.query(SerializedUnit).filter(SerializedUnit.serial_number.in_(serial_numbers))
    if for_update:
        query = query.with_for_update()
    found = {unit.serial_number: unit for unit in query.all()}
    for serial in serial_numbers:
        if serial not in found:
            raise ScmError("UNIT_NOT_FOUND", f"Unit {serial} tidak ditemukan", 404, {"serial_number": serial})
    return [found[serial] for serial in serial_numbers]


def _is_serialized(db: Session, item_sku: str) -> None:
    item = db.get(Item, item_sku)
    if item is None:
        raise ScmError("UNKNOWN_ITEM", f"Barang {item_sku} tidak dikenal", 422, {"item_sku": item_sku})
    if not item.is_serialized:
        raise ScmError("ITEM_NOT_SERIALIZED", f"Barang {item_sku} tidak dilacak per nomor seri", 422, {"item_sku": item_sku})


def list_units(
    db: Session,
    *,
    status: str | None,
    warehouse_code: str | None,
    technician_employee_id: str | None,
    item_sku: str | None,
    serial_number: str | None,
    page: int,
    limit: int,
) -> tuple[list[SerializedUnit], int]:
    query = db.query(SerializedUnit)
    if status:
        query = query.filter(SerializedUnit.status == status)
    if warehouse_code:
        query = query.filter(SerializedUnit.warehouse_code == warehouse_code)
    if technician_employee_id:
        query = query.filter(SerializedUnit.technician_employee_id == technician_employee_id)
    if item_sku:
        query = query.filter(SerializedUnit.item_sku == item_sku)
    if serial_number:
        query = query.filter(SerializedUnit.serial_number.like(f"%{serial_number}%"))
    total = query.count()
    rows = (
        query.order_by(SerializedUnit.received_at.desc(), SerializedUnit.serial_number)
        .offset((page - 1) * limit)
        .limit(limit)
        .all()
    )
    return rows, total


def history(db: Session, serial_number: str) -> list[UnitStatusLog]:
    """Riwayat status urut waktu. `at` beresolusi detik di MySQL, jadi `id` (berawalan waktu, lihat `log_id`)
    menjadi pemutus seri agar urutan kejadian dalam detik yang sama tetap benar."""
    return (
        db.query(UnitStatusLog)
        .filter(UnitStatusLog.serial_number == serial_number)
        .order_by(UnitStatusLog.at, UnitStatusLog.id)
        .all()
    )


def to_summary(unit: SerializedUnit) -> dict[str, Any]:
    return {
        "serial_number": unit.serial_number,
        "item_sku": unit.item_sku,
        "warehouse_code": unit.warehouse_code,
        "status": unit.status,
        "stock_request_no": unit.stock_request_no,
        "technician_employee_id": unit.technician_employee_id,
        "installed_ticket_code": unit.installed_ticket_code,
        "received_gr_no": unit.received_gr_no,
        "received_at": clock.to_wib_iso(unit.received_at),
    }


def to_detail(db: Session, unit: SerializedUnit) -> dict[str, Any]:
    body = to_summary(unit)
    body["history"] = [
        {
            "from_status": row.from_status,
            "to_status": row.to_status,
            "ref": row.ref,
            "by": row.by,
            "at": clock.to_wib_iso(row.at),
        }
        for row in history(db, unit.serial_number)
    ]
    return body


def held_units(db: Session, technician_employee_id: str) -> list[SerializedUnit]:
    """Unit yang sedang dipegang teknisi (`WITH_TECHNICIAN`); unit `INSTALLED`, `RETURNED`, dan lainnya tidak dihitung."""
    return (
        db.query(SerializedUnit)
        .filter(SerializedUnit.technician_employee_id == technician_employee_id, SerializedUnit.status == "WITH_TECHNICIAN")
        .order_by(SerializedUnit.received_at, SerializedUnit.serial_number)
        .all()
    )


def held_count(db: Session, technician_employee_id: str) -> int:
    return (
        db.query(SerializedUnit)
        .filter(SerializedUnit.technician_employee_id == technician_employee_id, SerializedUnit.status == "WITH_TECHNICIAN")
        .count()
    )


def technician_holdings(db: Session, technician_employee_id: str) -> dict[str, Any]:
    units = held_units(db, technician_employee_id)
    return {
        "employee_id": technician_employee_id,
        "count": len(units),
        "limit": TECHNICIAN_UNIT_LIMIT,
        "units": [to_summary(unit) for unit in units],
    }


# ---------------------------------------------------------------------------- perubahan status


_log_clock_lock = threading.Lock()
_last_log_ns = 0


def log_id() -> str:
    """Kunci baris riwayat sepanjang 36 karakter, naik ketat menurut waktu (20 digit ns + 16 hex acak).

    Resolusi `time.time_ns()` bisa kasar (sekitar 15 ms di Windows), sehingga dua panggilan berturut-turut
    dapat mengembalikan angka yang sama dan urutan riwayat jatuh ke bagian acak. Karena itu bagian waktu
    dipaksa naik minimal 1 ns dari kunci sebelumnya dalam proses ini."""
    global _last_log_ns
    with _log_clock_lock:
        _last_log_ns = max(time.time_ns(), _last_log_ns + 1)
        stamp = _last_log_ns
    return f"{stamp:020d}{uuid.uuid4().hex[:16]}"


def _log(db: Session, unit: SerializedUnit, from_status: str | None, to_status: str, ref: str | None, by: str) -> None:
    db.add(
        UnitStatusLog(
            id=log_id(), serial_number=unit.serial_number, from_status=from_status, to_status=to_status,
            ref=ref, by=by, at=clock.utcnow(),
        )
    )


def _move(db: Session, unit: SerializedUnit, to_status: str, ref: str | None, by: str) -> None:
    """Satu-satunya jalur ganti status: periksa mesin `UNIT`, naikkan `version`, tulis `UnitStatusLog`."""
    from_status = unit.status
    machines.UNIT.assert_transition(from_status, to_status)
    unit.status = to_status
    unit.version = (unit.version or 1) + 1
    _log(db, unit, from_status, to_status, ref, by)


def _actor_id(actor: Actor | str | None) -> str:
    if isinstance(actor, Actor):
        return actor.sub
    return actor or SYSTEM_ACTOR


class AssetService:
    """Implementasi `AssetPort` (SCM-C-01). Tidak ada yang commit; pemanggil yang commit."""

    def register_units(self, db: Session, *, item_sku: str, warehouse_code: str, qty: int, gr_no: str) -> list[str]:
        if not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0:
            raise ScmError("INVALID_QUANTITY", "Jumlah harus bilangan bulat lebih dari 0", 422, {"qty": qty})
        _is_serialized(db, item_sku)
        if db.get(Warehouse, warehouse_code) is None:
            raise ScmError("UNKNOWN_WAREHOUSE", f"Gudang {warehouse_code} tidak dikenal", 422, {"warehouse_code": warehouse_code})
        now = clock.utcnow()
        serials: list[str] = []
        for _ in range(qty):
            serial = new_serial_number(db)
            db.add(
                SerializedUnit(
                    serial_number=serial,
                    item_sku=item_sku,
                    warehouse_code=warehouse_code,
                    status="IN_STOCK",
                    received_gr_no=gr_no,
                    received_at=now,
                    version=1,
                )
            )
            serials.append(serial)
        db.flush()
        for serial in serials:
            db.add(
                UnitStatusLog(id=log_id(), serial_number=serial, from_status=None, to_status="IN_STOCK", ref=gr_no, by=SYSTEM_ACTOR, at=now)
            )
        db.flush()
        return serials

    def reserve_units(
        self, db: Session, *, item_sku: str, warehouse_code: str, qty: int, stock_request_no: str
    ) -> list[str]:
        if not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0:
            raise ScmError("INVALID_QUANTITY", "Jumlah harus bilangan bulat lebih dari 0", 422, {"qty": qty})
        candidates = (
            db.query(SerializedUnit)
            .filter(
                SerializedUnit.item_sku == item_sku,
                SerializedUnit.warehouse_code == warehouse_code,
                SerializedUnit.status == "IN_STOCK",
                SerializedUnit.stock_request_no.is_(None),  # unit dalam transfer tidak boleh direservasi
            )
            .order_by(SerializedUnit.received_at, SerializedUnit.serial_number)
            .limit(qty)
            .with_for_update()
            .all()
        )
        if len(candidates) < qty:
            # Diperiksa sebelum ada perubahan: kekurangan tidak menyisakan unit setengah direservasi.
            raise ScmError(
                "INSUFFICIENT_STOCK",
                f"Unit {item_sku} di gudang {warehouse_code} tidak cukup",
                409,
                {"sku": item_sku, "warehouse_code": warehouse_code, "requested": qty, "available": len(candidates)},
            )
        for unit in candidates:
            _move(db, unit, "RESERVED", stock_request_no, SYSTEM_ACTOR)
            unit.stock_request_no = stock_request_no
        db.flush()
        return [unit.serial_number for unit in candidates]

    def release_units(self, db: Session, *, stock_request_no: str) -> None:
        units = (
            db.query(SerializedUnit)
            .filter(SerializedUnit.stock_request_no == stock_request_no, SerializedUnit.status == "RESERVED")
            .with_for_update()
            .all()
        )
        for unit in units:
            _move(db, unit, "IN_STOCK", stock_request_no, SYSTEM_ACTOR)
            unit.stock_request_no = None
        db.flush()

    def units_for_request(self, db: Session, *, stock_request_no: str) -> list[str]:
        rows = (
            db.query(SerializedUnit.serial_number)
            .filter(SerializedUnit.stock_request_no == stock_request_no)
            .order_by(SerializedUnit.received_at, SerializedUnit.serial_number)
            .all()
        )
        return [row[0] for row in rows]

    def mark_with_technician(
        self, db: Session, *, stock_request_no: str, serial_numbers: list[str], technician_employee_id: str
    ) -> list[str]:
        units = _units(db, serial_numbers)
        for unit in units:
            if unit.status != "RESERVED" or unit.stock_request_no != stock_request_no:
                raise ScmError(
                    "SERIAL_NOT_RESERVED",
                    f"Nomor seri {unit.serial_number} bukan unit reservasi {stock_request_no}",
                    409,
                    {"serial_number": unit.serial_number, "status": unit.status},
                )
        current = held_count(db, technician_employee_id)
        if current + len(units) > TECHNICIAN_UNIT_LIMIT:
            raise ScmError(
                "TECHNICIAN_LIMIT_EXCEEDED",
                f"Teknisi {technician_employee_id} akan memegang lebih dari {TECHNICIAN_UNIT_LIMIT} unit",
                409,
                {"current": current, "requested": len(units), "limit": TECHNICIAN_UNIT_LIMIT},
            )
        for unit in units:
            _move(db, unit, "WITH_TECHNICIAN", stock_request_no, technician_employee_id)
            unit.technician_employee_id = technician_employee_id
        db.flush()
        return list(serial_numbers)

    def mark_installed(self, db: Session, *, serial_numbers: list[str], ticket_code: str) -> None:
        units = _units(db, serial_numbers)
        for unit in units:
            machines.UNIT.assert_transition(unit.status, "INSTALLED")  # periksa semua dulu: tanpa perubahan setengah jalan
        for unit in units:
            _move(db, unit, "INSTALLED", ticket_code, unit.technician_employee_id or SYSTEM_ACTOR)
            unit.installed_ticket_code = ticket_code
        db.flush()

    def mark_returned(self, db: Session, *, serial_numbers: list[str]) -> None:
        units = [unit for unit in _units(db, serial_numbers) if unit.status != "FAULTY"]  # unit rusak sudah dinilai
        for unit in units:
            machines.UNIT.assert_transition(unit.status, "RETURNED")
        for unit in units:
            _move(db, unit, "RETURNED", unit.stock_request_no, unit.technician_employee_id or SYSTEM_ACTOR)
        db.flush()

    def mark_faulty(self, db: Session, *, serial_number: str, notes: str | None = None) -> None:
        # `notes` tidak punya kolom di unit; riwayat status mencatat dari, ke, ref, dan pelaku.
        unit = get_unit(db, serial_number, for_update=True)
        _move(db, unit, "FAULTY", unit.stock_request_no, unit.technician_employee_id or SYSTEM_ACTOR)
        db.flush()

    # --- perpindahan antar-gudang (dipakai SCM-D-10) ---

    def dispatch_units(
        self, db: Session, *, item_sku: str, from_warehouse_code: str, qty: int, transfer_no: str
    ) -> list[str]:
        """Pilih `qty` unit `IN_STOCK` tertua di gudang asal dan tandai dalam perjalanan (`stock_request_no`
        diisi `transfer_no`, status tetap `IN_STOCK`). Unit itu tidak bisa direservasi sampai `receive_units`."""
        if not isinstance(qty, int) or isinstance(qty, bool) or qty <= 0:
            raise ScmError("INVALID_QUANTITY", "Jumlah harus bilangan bulat lebih dari 0", 422, {"qty": qty})
        candidates = (
            db.query(SerializedUnit)
            .filter(
                SerializedUnit.item_sku == item_sku,
                SerializedUnit.warehouse_code == from_warehouse_code,
                SerializedUnit.status == "IN_STOCK",
                SerializedUnit.stock_request_no.is_(None),
            )
            .order_by(SerializedUnit.received_at, SerializedUnit.serial_number)
            .limit(qty)
            .with_for_update()
            .all()
        )
        if len(candidates) < qty:
            raise ScmError(
                "INSUFFICIENT_STOCK",
                f"Unit {item_sku} di gudang {from_warehouse_code} tidak cukup",
                409,
                {"sku": item_sku, "warehouse_code": from_warehouse_code, "requested": qty, "available": len(candidates)},
            )
        for unit in candidates:
            unit.stock_request_no = transfer_no
            unit.version = (unit.version or 1) + 1
            _log(db, unit, "IN_STOCK", "IN_STOCK", f"{transfer_no}:DISPATCH", SYSTEM_ACTOR)
        db.flush()
        return [unit.serial_number for unit in candidates]

    def receive_units(self, db: Session, *, transfer_no: str, to_warehouse_code: str) -> list[str]:
        """Pindahkan unit transfer itu ke gudang tujuan; `received_at` asli dipertahankan agar FIFO tetap benar."""
        if db.get(Warehouse, to_warehouse_code) is None:
            raise ScmError("UNKNOWN_WAREHOUSE", f"Gudang {to_warehouse_code} tidak dikenal", 422, {"warehouse_code": to_warehouse_code})
        units = (
            db.query(SerializedUnit)
            .filter(SerializedUnit.stock_request_no == transfer_no, SerializedUnit.status == "IN_STOCK")
            .order_by(SerializedUnit.received_at, SerializedUnit.serial_number)
            .with_for_update()
            .all()
        )
        for unit in units:
            unit.warehouse_code = to_warehouse_code
            unit.stock_request_no = None
            unit.version = (unit.version or 1) + 1
            _log(db, unit, "IN_STOCK", "IN_STOCK", f"{transfer_no}:RECEIVE", SYSTEM_ACTOR)
        db.flush()
        return [unit.serial_number for unit in units]


# ---------------------------------------------------------------------------- pemeriksaan retur (SCM-C-03)


def inspect_unit(db: Session, serial_number: str, result: str, notes: str | None, actor: Actor, correlation_id: str | None = None) -> dict[str, Any]:
    """`RETURNED` -> `IN_STOCK` (hasil `GOOD`, saldo baik naik) atau `FAULTY` (saldo rusak naik)."""
    unit = get_unit(db, serial_number, for_update=True)
    target = "IN_STOCK" if result == "GOOD" else "FAULTY"
    _move(db, unit, target, unit.stock_request_no, _actor_id(actor))  # ref <= 40 karakter; catatan masuk audit  # 409 INVALID_TRANSITION bila bukan RETURNED
    if result == "GOOD":
        ledger_op = ledger.return_good
        unit.stock_request_no = None
        unit.technician_employee_id = None
        unit.installed_ticket_code = None
    else:
        ledger_op = ledger.return_damaged
    ledger_op(
        db,
        warehouse_code=unit.warehouse_code,
        item_sku=unit.item_sku,
        qty=1,
        ref_type=REF_TYPE,
        ref_no=unit.serial_number,
        correlation_id=correlation_id,
        actor=actor,
    )
    audit.record(
        db,
        actor,
        "UNIT_INSPECTED",
        "SerializedUnit",
        unit.serial_number,
        {"result": result, "notes": notes, "to_status": target},
        correlation_id,
    )
    db.flush()
    return to_detail(db, unit)


# ---------------------------------------------------------------------------- unit hilang dan hapus buku (SCM-C-05)


def mark_lost(db: Session, serial_number: str, reason: str, actor: Actor, correlation_id: str | None = None) -> dict[str, Any]:
    """`WITH_TECHNICIAN` atau `INSTALLED` -> `LOST`. Unit itu sudah keluar dari saldo gudang saat dikeluarkan,
    jadi saldo tidak berubah dan unit `LOST` tidak pernah masuk stok tersedia."""
    unit = get_unit(db, serial_number, for_update=True)
    from_status = unit.status
    _move(db, unit, "LOST", unit.installed_ticket_code or unit.stock_request_no, _actor_id(actor))
    audit.record(
        db, actor, "UNIT_MARKED_LOST", "SerializedUnit", unit.serial_number,
        {"reason": reason, "from_status": from_status, "technician_employee_id": unit.technician_employee_id},
        correlation_id,
    )
    db.flush()
    return to_detail(db, unit)


def write_off(db: Session, serial_number: str, reason: str, actor: Actor, correlation_id: str | None = None) -> dict[str, Any]:
    """`FAULTY` atau `LOST` -> `WRITTEN_OFF` (status akhir). Unit `FAULTY` ada di saldo rusak gudang, jadi
    saldo fisik dan rusaknya turun lewat `ledger.write_off`; unit `LOST` sudah tidak ada di saldo."""
    unit = get_unit(db, serial_number, for_update=True)
    from_status = unit.status
    _move(db, unit, "WRITTEN_OFF", unit.stock_request_no, _actor_id(actor))  # 409 INVALID_TRANSITION bila bukan FAULTY/LOST
    if from_status == "FAULTY":
        ledger.write_off(
            db,
            warehouse_code=unit.warehouse_code,
            item_sku=unit.item_sku,
            qty=1,
            ref_type=REF_TYPE,
            ref_no=unit.serial_number,
            correlation_id=correlation_id,
            actor=actor,
        )
    audit.record(
        db, actor, "UNIT_WRITTEN_OFF", "SerializedUnit", unit.serial_number,
        {"reason": reason, "from_status": from_status}, correlation_id,
    )
    db.flush()
    return to_detail(db, unit)

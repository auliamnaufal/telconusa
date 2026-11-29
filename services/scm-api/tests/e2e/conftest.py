"""Fixture SCM-D-09: alur demo lintas slice dengan implementasi port yang sebenarnya.

`ProcurementPort` (Slice B) dan `StockRequestPort` (Slice A) memakai implementasi terdaftar, tidak
diganti. Yang dipalsukan hanya sistem di luar SCM: Finance (`httpx.MockTransport`).

`AssetPort` (SCM-C-01) belum ada. Selama port itu masih stub, `InterimAssets` di bawah dipakai: ia
menulis ke tabel `serialized_units` dan `unit_status_logs` yang sama, sehingga invarian saldo = unit
tetap bisa diperiksa. Begitu Slice C mendaftarkan `ports.assets`, fixture ini otomatis memakai
implementasi nyata dan `InterimAssets` boleh dihapus.
"""
import json

import httpx
import pytest
from sqlalchemy import text

from app.assets.models import SerializedUnit, UnitStatusLog
from app.core import clock
from app.core.codes import new_serial_number
from app.core.errors import ScmError
from app.core.jobs import run_job_once
from app.core.models import OutboxEvent
from app.core.ports import _Unimplemented, override, ports
from app.procurement import finance_client

from e2e_support import request_of, ticket


class InterimAssets:
    """Pengganti sementara `AssetPort` sampai SCM-C-01 selesai; berperilaku sesuai docstring port."""

    def _log(self, db, unit: SerializedUnit, to_status: str, ref: str | None, by: str = "system") -> None:
        db.add(UnitStatusLog(serial_number=unit.serial_number, from_status=unit.status, to_status=to_status, ref=ref, by=by))
        unit.status = to_status
        unit.version = (unit.version or 1) + 1

    def _units(self, db, serial_numbers):
        units = db.query(SerializedUnit).filter(SerializedUnit.serial_number.in_(list(serial_numbers))).all()
        return {unit.serial_number: unit for unit in units}

    def register_units(self, db, *, item_sku, warehouse_code, qty, gr_no):
        serials = []
        for _ in range(qty):
            unit = SerializedUnit(
                serial_number=new_serial_number(db), item_sku=item_sku, warehouse_code=warehouse_code,
                status="IN_STOCK", received_gr_no=gr_no, received_at=clock.utcnow(),
            )
            db.add(unit)
            db.add(UnitStatusLog(serial_number=unit.serial_number, from_status=None, to_status="IN_STOCK", ref=gr_no, by="system"))
            serials.append(unit.serial_number)
        db.flush()
        return serials

    def reserve_units(self, db, *, item_sku, warehouse_code, qty, stock_request_no):
        units = (
            db.query(SerializedUnit)
            .filter_by(item_sku=item_sku, warehouse_code=warehouse_code, status="IN_STOCK")
            .order_by(SerializedUnit.received_at, SerializedUnit.serial_number)
            .limit(qty)
            .all()
        )
        if len(units) < qty:
            raise ScmError("INSUFFICIENT_STOCK", f"Unit {item_sku} di {warehouse_code} kurang", 409)
        for unit in units:
            self._log(db, unit, "RESERVED", stock_request_no)
            unit.stock_request_no = stock_request_no
        db.flush()
        return [unit.serial_number for unit in units]

    def release_units(self, db, *, stock_request_no):
        for unit in db.query(SerializedUnit).filter_by(stock_request_no=stock_request_no, status="RESERVED"):
            self._log(db, unit, "IN_STOCK", stock_request_no)
            unit.stock_request_no = None
        db.flush()

    def units_for_request(self, db, *, stock_request_no):
        rows = db.query(SerializedUnit.serial_number).filter_by(stock_request_no=stock_request_no)
        return sorted(row[0] for row in rows)

    def mark_with_technician(self, db, *, stock_request_no, serial_numbers, technician_employee_id):
        units = self._units(db, serial_numbers)
        for serial in serial_numbers:
            unit = units.get(serial)
            if unit is None or unit.stock_request_no != stock_request_no or unit.status != "RESERVED":
                raise ScmError("SERIAL_NOT_RESERVED", f"{serial} bukan unit reservasi {stock_request_no}", 409)
        for serial in serial_numbers:
            self._log(db, units[serial], "WITH_TECHNICIAN", stock_request_no)
            units[serial].technician_employee_id = technician_employee_id
        db.flush()
        return list(serial_numbers)

    def mark_installed(self, db, *, serial_numbers, ticket_code):
        for unit in self._units(db, serial_numbers).values():
            self._log(db, unit, "INSTALLED", ticket_code)
            unit.installed_ticket_code = ticket_code
        db.flush()

    def mark_returned(self, db, *, serial_numbers):
        for unit in self._units(db, serial_numbers).values():
            if unit.status != "FAULTY":
                self._log(db, unit, "RETURNED", unit.stock_request_no)
        db.flush()

    def mark_faulty(self, db, *, serial_number, notes=None):
        unit = self._units(db, [serial_number])[serial_number]
        self._log(db, unit, "FAULTY", notes)
        db.flush()


def asset_port_is_real() -> bool:
    return not isinstance(ports.assets, _Unimplemented)


@pytest.fixture(autouse=True)
def asset_port():
    if asset_port_is_real():
        yield ports.assets
        return
    interim = InterimAssets()
    with override(assets=interim):
        yield interim


class FakeFinance:
    """Finance di luar SCM; `mode`: `approve`, `reject`, atau `down`."""

    def __init__(self) -> None:
        self.mode = "approve"
        self.calls = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        if self.mode == "down":
            raise httpx.ConnectError("Finance mati", request=request)
        body = json.loads(request.content)
        return httpx.Response(
            200,
            json={"cost_center_code": body["cost_center_code"], "requested": body["amount"],
                  "remaining": 215_000_000, "approved": self.mode == "approve"},
        )


@pytest.fixture(autouse=True)
def finance(monkeypatch):
    fake = FakeFinance()
    monkeypatch.setattr(finance_client, "transport", httpx.MockTransport(fake.handler))
    return fake


@pytest.fixture
def run_job(session_factory):
    """Satu putaran pekerjaan berkala, seperti yang dijalankan relay di latar belakang."""

    def _run(name: str):
        return run_job_once(name, session_factory)

    return _run


@pytest.fixture
def send(client, signed_event):
    def _send(event_type: str, data: dict, event_id: str | None = None):
        raw, headers, _ = signed_event(event_type, data, data.get("ticket_code", "TKT-000901"), event_id)
        return client.post("/internal/events", content=raw, headers=headers)

    return _send


@pytest.fixture
def open_ticket(send, seeded_db):
    """`ticket.created` (+ `ticket.assigned`); kembalikan `StockRequest` yang terbentuk."""

    def _open(ticket_code: str, city: str = "BDG", items=None, technician: str | None = "EMP-0042", event_id=None):
        response = send("ticket.created", ticket(ticket_code, city, items), event_id=event_id)
        assert response.status_code == 200, response.text
        if technician:
            assigned = send(
                "ticket.assigned",
                {"ticket_code": ticket_code, "subscription_code": "SUB-000901", "technician_employee_id": technician,
                 "assigned_by": "EMP-0010", "city_code": city, "assigned_at": "2026-11-25T10:00:00+07:00"},
            )
            assert assigned.status_code == 200, assigned.text
        return request_of(seeded_db, ticket_code)

    return _open


@pytest.fixture
def events_of(seeded_db):
    """`(event_type, data, status)` di outbox, urut dibuat."""

    def _events(event_type: str | None = None) -> list[tuple[str, dict, str]]:
        seeded_db.expire_all()
        rows = seeded_db.query(OutboxEvent).order_by(text("rowid")).all()
        return [(r.event_type, json.loads(r.payload_json), r.status) for r in rows if event_type in (None, r.event_type)]

    return _events

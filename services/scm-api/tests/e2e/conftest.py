"""Fixture SCM-D-09: alur demo lintas slice dengan implementasi port yang sebenarnya.

`StockRequestPort` (Slice A), `ProcurementPort` (Slice B) dan `AssetPort` (Slice C) memakai implementasi
terdaftar, tidak diganti. Yang dipalsukan hanya sistem di luar SCM: Finance (`httpx.MockTransport`).
"""
import json

import httpx
import pytest
from sqlalchemy import text

from app.core.jobs import run_job_once
from app.core.models import OutboxEvent
from app.procurement import finance_client

from e2e_support import request_of, ticket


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

"""Endpoint di contracts/openapi/hrm.yaml dan event yang dikonsumsi HRM."""
import json
from pathlib import Path

CONTRACTS = Path(__file__).resolve().parents[3] / "contracts"


def example(event_type: str) -> dict:
    return json.loads((CONTRACTS / "examples" / "events" / f"{event_type}.json").read_text(encoding="utf-8"))["data"]


def test_login_returns_contract_user(client):
    r = client.post("/api/v1/auth/login", json={"email": "rina@telconusa.id", "password": "telconusa123"})
    assert r.status_code == 200
    assert r.json()["token_type"] == "bearer"
    assert r.json()["user"] == {"code": "EMP-0042", "name": "Rina Kartika", "email": "rina@telconusa.id",
                                "role": "TECHNICIAN", "department": "DEP-OPS", "city_code": "BDG"}
    me = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer " + r.json()["access_token"]})
    assert me.json() == {"user": r.json()["user"]}


def test_login_wrong_password_uses_error_envelope(client):
    r = client.post("/api/v1/auth/login", json={"email": "rina@telconusa.id", "password": "salah"})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "INVALID_CREDENTIALS"
    assert r.json()["detail"] == r.json()["error"]["message"]  # dibaca halaman login semua web


def test_login_terminated_employee_rejected(client, db):
    from app.models import Employee
    db.query(Employee).filter_by(employee_code="EMP-0044").update({"status": "TERMINATED"})
    db.commit()
    r = client.post("/api/v1/auth/login", json={"email": "fajar@telconusa.id", "password": "telconusa123"})
    assert r.status_code == 403


def test_every_role_has_a_seed_account(client):
    from shared.auth import EMPLOYEE_ROLES
    from app.seed import EMPLOYEES
    assert {e[4] for e in EMPLOYEES} == set(EMPLOYEE_ROLES)


def test_available_requires_service_token(client, user_headers):
    assert client.get("/api/v1/employees/available").status_code == 401
    r = client.get("/api/v1/employees/available", headers=user_headers("CRM_MANAGER", "EMP-0010"))
    assert r.status_code == 403


def test_available_filters_city_and_hr_off_flag(client, service_headers):
    r = client.get("/api/v1/employees/available?role=TECHNICIAN&city_code=BDG", headers=service_headers())
    assert r.status_code == 200
    rows = r.json()
    assert [x["employee_code"] for x in rows] == ["EMP-0042"]  # Doni ditandai libur oleh HR
    assert set(rows[0]) == {"employee_code", "full_name", "city_code", "shift_name", "is_busy", "open_tickets", "kpi_score"}


def test_ticket_events_mark_technician_busy_then_free(client, service_headers, send_event):
    def rina():
        rows = client.get("/api/v1/employees/available?city_code=BDG", headers=service_headers()).json()
        return next(x for x in rows if x["employee_code"] == "EMP-0042")

    r, event_id = send_event("ticket.assigned", example("ticket.assigned"))
    assert r.json() == {"status": "processed", "event_id": event_id}
    assert rina()["is_busy"] is True and rina()["open_tickets"] == 1

    send_event("ticket.resolved", example("ticket.resolved"))
    assert rina()["is_busy"] is False and rina()["open_tickets"] == 0


def test_unsigned_event_rejected(send_event):
    r, _ = send_event("ticket.assigned", example("ticket.assigned"), signed=False)
    assert r.status_code == 401


def test_referral_used_adds_customer_to_roster(client, send_event, user_headers):
    data = example("referral.used")
    r, _ = send_event("referral.used", data, correlation_id=data["order_no"])
    assert r.json()["status"] == "processed"
    summary = client.get("/api/v1/dashboard/summary", headers=user_headers("HR_MANAGER", "EMP-0040")).json()
    budi = next(x for x in summary["referrals"] if x["code"] == "REF-EMP0017")
    assert budi["total_uses"] == 2
    assert data["customer_code"] in [c["customer_code"] for c in budi["customers"]]


def test_technician_rated_is_stored(client, send_event, db):
    from app.models import TechnicianRatingLog
    data = dict(example("technician.rated"), ticket_code="TKT-000777", rating_score=4)
    send_event("technician.rated", data, correlation_id="TKT-000777")
    assert db.query(TechnicianRatingLog).filter_by(ticket_code="TKT-000777").one().rating_score == 4


def test_get_employee_contract_shape(client, service_headers):
    r = client.get("/api/v1/employees/EMP-0042", headers=service_headers())
    assert r.json() == {"employee_code": "EMP-0042", "full_name": "Rina Kartika", "role": "TECHNICIAN",
                        "department_code": "DEP-OPS", "cost_center_code": "CC-OPS", "city_code": "BDG", "status": "ACTIVE"}
    assert client.get("/api/v1/employees/EMP-9999", headers=service_headers()).status_code == 404


def test_public_referral_only_name_and_status(client):
    r = client.get("/api/v1/referrals/ref-emp0017")
    assert r.json() == {"code": "REF-EMP0017", "employee_name": "Budi Santoso", "is_active": True}
    assert client.get("/api/v1/referrals/NOPE-1234").status_code == 404


def test_create_referral_rules(client, user_headers):
    hr = user_headers("HR_STAFF", "EMP-0041")
    r = client.post("/api/v1/referrals", json={"employee_code": "EMP-0018"}, headers=hr)
    assert r.status_code == 201 and r.json() == {"code": "REF-EMP0018", "employee_code": "EMP-0018"}
    assert client.post("/api/v1/referrals", json={"employee_code": "EMP-0018"}, headers=hr).status_code == 409
    assert client.post("/api/v1/referrals", json={"employee_code": "EMP-0042"}, headers=hr).status_code == 422
    payroll = user_headers("PAYROLL_STAFF", "EMP-0045")
    assert client.post("/api/v1/referrals", json={"employee_code": "EMP-0012"}, headers=payroll).status_code == 403

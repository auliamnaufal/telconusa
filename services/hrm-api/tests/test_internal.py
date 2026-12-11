"""Fitur internal HRM: akun karyawan, cuti, payroll, dan hak akses (tracks/hrm.md, Backlog)."""
from datetime import date

from app.models import OutboxEvent


def test_hr_creates_employee_with_next_code_and_can_login(client, user_headers):
    body = {"full_name": "Teknisi Baru", "email": "teknisi.baru@telconusa.id", "initial_password": "rahasia-123",
            "department_code": "DEP-OPS", "role": "TECHNICIAN", "city_code": "SBY", "base_salary": 5000000}
    r = client.post("/api/v1/employees", json=body, headers=user_headers("HR_STAFF", "EMP-0041"))
    assert r.status_code == 201 and r.json()["employee_code"] == "EMP-0046"
    assert r.json()["status"] == "ONBOARDING"
    login = client.post("/api/v1/auth/login", json={"email": "teknisi.baru@telconusa.id", "password": "rahasia-123"})
    assert login.status_code == 200
    again = client.post("/api/v1/employees", json=body, headers=user_headers("HR_STAFF", "EMP-0041"))
    assert again.status_code == 409


def test_payroll_staff_cannot_create_employee_or_check_in_for_others(client, user_headers):
    payroll = user_headers("PAYROLL_STAFF", "EMP-0045")
    assert client.post("/api/v1/employees", json={}, headers=payroll).status_code == 403
    r = client.post("/api/v1/attendance/check-in", json={"employee_code": "EMP-0042"}, headers=payroll)
    assert r.status_code == 403
    assert client.patch("/api/v1/employees/EMP-0042/availability", headers=payroll).status_code == 403


def test_approved_leave_today_hides_technician(client, user_headers, service_headers, monkeypatch):
    from app import main
    monkeypatch.setattr(main, "_today", lambda: date(2026, 12, 15))
    rina = user_headers("TECHNICIAN", "EMP-0042")
    lv = client.post("/api/v1/leaves", json={"start_date": "2026-12-14", "end_date": "2026-12-16", "reason": "Keluarga"},
                     headers=rina).json()
    assert client.post(f"/api/v1/leaves/{lv['id']}/approve", headers=rina).status_code == 403  # bukan atasan sendiri
    boss = user_headers("CRM_MANAGER", "EMP-0010")
    assert client.post(f"/api/v1/leaves/{lv['id']}/approve", headers=boss).json()["status"] == "APPROVED"
    assert client.post(f"/api/v1/leaves/{lv['id']}/reject", headers=boss).status_code == 409

    rows = client.get("/api/v1/employees/available?city_code=BDG", headers=service_headers()).json()
    assert "EMP-0042" not in [x["employee_code"] for x in rows]
    assert client.get("/api/v1/employees/EMP-0042", headers=service_headers()).json()["status"] == "ON_LEAVE"


def test_payroll_approval_once_via_outbox(client, user_headers, db):
    hr = user_headers("HR_MANAGER", "EMP-0040")
    r = client.post("/api/v1/payroll-runs/2026-12/approve-hr", headers=hr)
    assert r.status_code == 200 and r.json()["status"] == "HR_APPROVED"
    row = db.query(OutboxEvent).filter_by(event_id=r.json()["event_id"]).one()
    assert row.event_type == "payroll.approved" and row.status == "PENDING" and row.source == "hrm"
    again = client.post("/api/v1/payroll-runs/2026-12/approve-hr", headers=hr)
    assert again.status_code == 409 and again.json()["error"]["code"] == "INVALID_TRANSITION"
    assert db.query(OutboxEvent).count() == 1


def test_payroll_paid_closes_approved_period(client, send_event, user_headers):
    r, _ = send_event("payroll.paid", {"payroll_period": "2026-11"}, correlation_id="PAY-2026-11")
    assert r.json()["status"] == "processed"
    summary = client.get("/api/v1/dashboard/summary", headers=user_headers("HR_MANAGER", "EMP-0040")).json()
    assert next(p for p in summary["payroll_runs"] if p["payroll_period"] == "2026-11")["status"] == "PAID"


def test_self_service_has_no_estimated_slip(client, user_headers):
    budi = user_headers("MARKETING", "EMP-0017")
    assert client.get("/api/v1/employees/EMP-0017/self-service", headers=budi).json()["slips"] == []
    assert client.get("/api/v1/employees/EMP-0042/self-service", headers=budi).status_code == 403
    rina = client.get("/api/v1/employees/EMP-0042/self-service", headers=user_headers("TECHNICIAN", "EMP-0042")).json()
    assert rina["slips"][0]["period"] == "2026-12" and rina["slips"][0]["net_salary"] == 6432209


def test_requisition_code_continues_counter(client, user_headers, monkeypatch):
    from app import main
    monkeypatch.setattr(main, "_today", lambda: date(2026, 12, 11))
    r = client.post("/api/v1/requisitions", json={"department_code": "DEP-OPS", "position_title": "Teknisi"},
                    headers=user_headers("CRM_MANAGER", "EMP-0010"))
    assert r.status_code == 201 and r.json()["req_code"] == "REQ-2026-002"
    assert client.post("/api/v1/requisitions", json={"department_code": "DEP-OPS", "position_title": "x"},
                       headers=user_headers("TECHNICIAN", "EMP-0042")).status_code == 403

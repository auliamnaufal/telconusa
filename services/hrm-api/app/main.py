import asyncio
from contextlib import asynccontextmanager
from datetime import date
from typing import Optional

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from shared.auth import EMPLOYEE_ROLES, create_access_token, hash_password, require_roles, verify_password
from shared.config import settings
from shared.ids import next_code
from shared.outbox import enqueue_event, run_relay
from shared.schemas import HealthResponse, now_wib_iso
from shared.service_auth import require_service

from app.database import SessionLocal, get_db
from app.errors import HrmError, install_error_handlers
from app.events import events_router
from app.models import (
    EMPLOYEE_STATUSES,
    LEAVE,
    PAYROLL,
    WORKING_STATUSES,
    Attendance,
    DeadLetterEvent,
    Department,
    Employee,
    IdCounter,
    JobRequisition,
    LeaveRequest,
    OutboxEvent,
    PayrollItem,
    PayrollRun,
    ReferralCode,
    ReferralUsage,
    TechnicianRatingLog,
    TicketAssignment,
)

SOURCE = "hrm"

# Hak HR. PAYROLL_STAFF hanya mengurus payroll, tidak absen atas nama orang lain atau mengubah ketersediaan.
HR_ROLES = ("DIRECTOR", "HR_MANAGER", "HR_STAFF")
HR_VIEW_ROLES = HR_ROLES + ("PAYROLL_STAFF",)
REFERRAL_ROLES = ("MARKETING", "SALES_EXEC", "SALES_MANAGER")
REQUISITION_ROLES = (
    "DIRECTOR", "HR_MANAGER", "CRM_MANAGER", "SALES_MANAGER", "SCM_MANAGER", "FINANCE_MANAGER",
)
LOGIN_STATUSES = ("ONBOARDING", "PROBATION", "ACTIVE", "ON_LEAVE")


@asynccontextmanager
async def relay_lifespan(_: FastAPI):
    task = asyncio.create_task(run_relay(SessionLocal, OutboxEvent, DeadLetterEvent))
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title="TelcoNusa HRM API",
    version="2.1.0",
    description="Divisi HRM: akun karyawan untuk semua modul, ketersediaan teknisi, kode referral, rating teknisi, payroll.",
    lifespan=relay_lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
install_error_handlers(app)
app.include_router(events_router)


class LoginRequest(BaseModel):
    email: str
    password: str


class CreateReferralRequest(BaseModel):
    employee_code: str
    custom_code: Optional[str] = Field(default=None, pattern=r"^[A-Za-z0-9-]{4,30}$")


class CreateEmployeeRequest(BaseModel):
    full_name: str = Field(min_length=3, max_length=120)
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    initial_password: str = Field(min_length=8)
    department_code: str
    role: str
    city_code: str = "JKT"
    shift_name: str = "OFFICE"
    base_salary: int = Field(ge=0)
    allowance: int = Field(default=0, ge=0)
    ptkp_status: str = "TK/0"
    manager_code: Optional[str] = None


class EmployeeStatusRequest(BaseModel):
    status: str


class CheckInRequest(BaseModel):
    employee_code: Optional[str] = None
    gps_location: str = "Kantor Pusat Jakarta"


class LeaveCreateRequest(BaseModel):
    employee_code: Optional[str] = None
    leave_type: str = "ANNUAL"
    start_date: date
    end_date: date
    reason: str


class RequisitionCreateRequest(BaseModel):
    department_code: str
    position_title: str
    headcount: int = Field(default=1, ge=1)


# ---------- Bantuan ----------

def _today() -> date:
    return date.fromisoformat(now_wib_iso()[:10])


def _on_leave_codes(db: Session, day: date) -> set[str]:
    rows = (
        db.query(LeaveRequest.employee_code)
        .filter(LeaveRequest.status == "APPROVED", LeaveRequest.start_date <= day, LeaveRequest.end_date >= day)
        .all()
    )
    return {r[0] for r in rows}


def _open_tickets(db: Session) -> dict[str, int]:
    rows = (
        db.query(TicketAssignment.technician_employee_id, func.count())
        .filter(TicketAssignment.status == "ASSIGNED")
        .group_by(TicketAssignment.technician_employee_id)
        .all()
    )
    return {code: n for code, n in rows}


def _contract_status(emp: Employee, on_leave: set[str]) -> str:
    if emp.status == "ACTIVE" and emp.employee_code in on_leave:
        return "ON_LEAVE"
    return emp.status


def _user(emp: Employee) -> dict:
    return {
        "code": emp.employee_code,
        "name": emp.full_name,
        "email": emp.email,
        "role": emp.role,
        "department": emp.department_code,
        "city_code": emp.city_code,
    }


def _employee_or_404(db: Session, employee_code: str) -> Employee:
    emp = db.query(Employee).filter_by(employee_code=employee_code).first()
    if not emp:
        raise HrmError(404, "EMPLOYEE_NOT_FOUND", f"Karyawan {employee_code} tidak ditemukan")
    return emp


# ---------- Kontrak (contracts/openapi/hrm.yaml) ----------

@app.get("/health", response_model=HealthResponse)
def health():
    return HealthResponse(service="hrm-api", transport=settings.EVENT_TRANSPORT, timestamp=now_wib_iso())


@app.post("/api/v1/auth/login")
def employee_login(body: LoginRequest, db: Session = Depends(get_db)):
    emp = db.query(Employee).filter(func.lower(Employee.email) == body.email.strip().lower()).first()
    if not emp or not verify_password(body.password, emp.password_hash):
        raise HrmError(401, "INVALID_CREDENTIALS", "Email atau password karyawan salah")
    if emp.status not in LOGIN_STATUSES:
        raise HrmError(403, "EMPLOYEE_INACTIVE", f"Akun {emp.employee_code} berstatus {emp.status}")
    user = _user(emp)
    token = create_access_token({
        "sub": emp.employee_code,
        "role": emp.role,
        "name": emp.full_name,
        "email": emp.email,
        "department": emp.department_code,
        "city_code": emp.city_code,
    })
    return {"access_token": token, "token_type": "bearer", "user": user}


@app.get("/api/v1/auth/me")
def get_me(user: dict = Depends(require_roles(*EMPLOYEE_ROLES)), db: Session = Depends(get_db)):
    return {"user": _user(_employee_or_404(db, user["sub"]))}


@app.get("/api/v1/employees/available")
def available_employees(
    role: str = "TECHNICIAN",
    city_code: Optional[str] = None,
    _: dict = Depends(require_service("employees:read")),
    db: Session = Depends(get_db),
):
    """Siap ditugaskan: bekerja (aktif atau masa percobaan), tidak cuti hari ini, tidak ditandai libur oleh HR.
    `is_busy` dan `open_tickets` dihitung dari event ticket.assigned dan ticket.resolved."""
    q = db.query(Employee).filter(
        Employee.role == role.upper(),
        Employee.status.in_(WORKING_STATUSES),
        Employee.is_available.is_(True),
    )
    if city_code:
        q = q.filter(Employee.city_code == city_code.upper())
    on_leave = _on_leave_codes(db, _today())
    tickets = _open_tickets(db)
    rows = [
        {
            "employee_code": e.employee_code,
            "full_name": e.full_name,
            "city_code": e.city_code,
            "shift_name": e.shift_name,
            "is_busy": tickets.get(e.employee_code, 0) > 0,
            "open_tickets": tickets.get(e.employee_code, 0),
            "kpi_score": float(e.kpi_score),
        }
        for e in q.all()
        if e.employee_code not in on_leave
    ]
    return sorted(rows, key=lambda r: (r["is_busy"], r["open_tickets"], -r["kpi_score"], r["employee_code"]))


@app.get("/api/v1/employees/{employee_code}")
def get_employee(
    employee_code: str,
    _: dict = Depends(require_service("employees:read")),
    db: Session = Depends(get_db),
):
    emp = _employee_or_404(db, employee_code)
    dept = db.get(Department, emp.department_code)
    return {
        "employee_code": emp.employee_code,
        "full_name": emp.full_name,
        "role": emp.role,
        "department_code": emp.department_code,
        "cost_center_code": dept.cost_center_code if dept else "",
        "city_code": emp.city_code,
        "status": _contract_status(emp, _on_leave_codes(db, _today())),
    }


@app.get("/api/v1/referrals/{code}")
def get_referral(code: str, db: Session = Depends(get_db)):
    """Publik: hanya nama staf dan status aktif."""
    ref = db.get(ReferralCode, code.strip().upper())
    if not ref:
        raise HrmError(404, "REFERRAL_NOT_FOUND", f"Kode referral {code} tidak ditemukan")
    emp = db.query(Employee).filter_by(employee_code=ref.employee_code).first()
    active = bool(ref.is_active and emp and emp.status in WORKING_STATUSES + ("ONBOARDING",))
    return {"code": ref.code, "employee_name": emp.full_name if emp else ref.employee_code, "is_active": active}


@app.post("/api/v1/referrals", status_code=201)
def create_referral(
    body: CreateReferralRequest,
    user: dict = Depends(require_roles(*HR_ROLES)),
    db: Session = Depends(get_db),
):
    emp = _employee_or_404(db, body.employee_code.strip().upper())
    if emp.role not in REFERRAL_ROLES:
        raise HrmError(422, "NOT_MARKETING_STAFF", f"{emp.employee_code} ({emp.role}) bukan staf marketing atau sales")
    code = (body.custom_code or f"REF-{emp.employee_code.replace('-', '')}").upper()
    if db.get(ReferralCode, code):
        raise HrmError(409, "REFERRAL_EXISTS", f"Kode referral {code} sudah terdaftar")
    if db.query(ReferralCode).filter_by(employee_code=emp.employee_code).first():
        raise HrmError(409, "REFERRAL_EXISTS", f"{emp.employee_code} sudah punya kode referral")
    db.add(ReferralCode(code=code, employee_code=emp.employee_code))
    db.commit()
    return {"code": code, "employee_code": emp.employee_code}


# ---------- Internal HRM (dipakai apps/hrm-web) ----------

@app.post("/api/v1/employees", status_code=201)
def create_employee(
    body: CreateEmployeeRequest,
    user: dict = Depends(require_roles(*HR_ROLES)),
    db: Session = Depends(get_db),
):
    """HR membuat karyawan sekaligus akun loginnya (status awal ONBOARDING)."""
    if body.role not in EMPLOYEE_ROLES:
        raise HrmError(422, "VALIDATION_ERROR", f"Role {body.role} tidak dikenal")
    if not db.get(Department, body.department_code):
        raise HrmError(422, "VALIDATION_ERROR", f"Departemen {body.department_code} tidak dikenal")
    if body.manager_code and not db.query(Employee).filter_by(employee_code=body.manager_code).first():
        raise HrmError(422, "VALIDATION_ERROR", f"Atasan {body.manager_code} tidak dikenal")
    if db.query(Employee).filter(func.lower(Employee.email) == body.email.lower()).first():
        raise HrmError(409, "EMAIL_EXISTS", f"Email {body.email} sudah dipakai")
    code = next_code(db, IdCounter, "employee", "EMP-{n:04d}")
    emp = Employee(
        employee_code=code,
        full_name=body.full_name,
        email=body.email.lower(),
        password_hash=hash_password(body.initial_password),
        department_code=body.department_code,
        role=body.role,
        city_code=body.city_code.upper(),
        shift_name=body.shift_name,
        base_salary=body.base_salary,
        allowance=body.allowance,
        ptkp_status=body.ptkp_status,
        manager_code=body.manager_code,
        status="ONBOARDING",
    )
    db.add(emp)
    db.commit()
    return {"employee_code": code, "status": emp.status, "user": _user(emp)}


@app.patch("/api/v1/employees/{employee_code}/status")
def change_employee_status(
    employee_code: str,
    body: EmployeeStatusRequest,
    user: dict = Depends(require_roles("DIRECTOR", "HR_MANAGER")),
    db: Session = Depends(get_db),
):
    if body.status not in EMPLOYEE_STATUSES or body.status == "ON_LEAVE":
        raise HrmError(422, "VALIDATION_ERROR", "ON_LEAVE dihitung dari cuti yang disetujui, bukan diisi manual")
    emp = _employee_or_404(db, employee_code)
    if emp.status in ("RESIGNED", "TERMINATED"):
        raise HrmError(409, "INVALID_TRANSITION", f"{emp.employee_code} sudah {emp.status}")
    emp.status = body.status
    db.commit()
    return {"employee_code": emp.employee_code, "status": emp.status}


@app.patch("/api/v1/employees/{employee_code}/availability")
def toggle_availability(
    employee_code: str,
    user: dict = Depends(require_roles(*HR_ROLES)),
    db: Session = Depends(get_db),
):
    """Tanda libur atau izin mendadak dari HR. Sibuk tidaknya teknisi tetap dari tiket."""
    emp = _employee_or_404(db, employee_code)
    emp.is_available = not emp.is_available
    db.commit()
    return {"employee_code": emp.employee_code, "is_available": emp.is_available}


@app.post("/api/v1/requisitions", status_code=201)
def create_requisition(
    body: RequisitionCreateRequest,
    user: dict = Depends(require_roles(*REQUISITION_ROLES)),
    db: Session = Depends(get_db),
):
    year = _today().year
    req = JobRequisition(
        req_code=next_code(db, IdCounter, f"requisition-{year}", f"REQ-{year}-{{n:03d}}"),
        department_code=body.department_code,
        position_title=body.position_title,
        headcount=body.headcount,
        status="OPEN",
    )
    db.add(req)
    db.commit()
    return {"req_code": req.req_code, "status": req.status}


def _target_employee(user: dict, employee_code: Optional[str]) -> str:
    if employee_code and employee_code != user.get("sub"):
        if user.get("role") not in HR_ROLES:
            raise HrmError(403, "FORBIDDEN", "Hanya HR yang boleh mengisi atas nama karyawan lain")
        return employee_code
    return user.get("sub")


@app.post("/api/v1/attendance/check-in", status_code=201)
def check_in(
    body: CheckInRequest,
    user: dict = Depends(require_roles(*EMPLOYEE_ROLES)),
    db: Session = Depends(get_db),
):
    target = _target_employee(user, body.employee_code)
    _employee_or_404(db, target)
    att = Attendance(
        employee_code=target,
        attendance_date=_today(),
        check_in_time=now_wib_iso()[11:16],
        status="PRESENT",
        gps_location=body.gps_location,
    )
    db.add(att)
    db.commit()
    return {"employee_code": target, "status": "PRESENT", "check_in_time": att.check_in_time, "gps_location": att.gps_location}


@app.post("/api/v1/leaves", status_code=201)
def request_leave(
    body: LeaveCreateRequest,
    user: dict = Depends(require_roles(*EMPLOYEE_ROLES)),
    db: Session = Depends(get_db),
):
    if body.end_date < body.start_date:
        raise HrmError(422, "VALIDATION_ERROR", "Tanggal selesai cuti sebelum tanggal mulai")
    target = _target_employee(user, body.employee_code)
    _employee_or_404(db, target)
    lv = LeaveRequest(
        employee_code=target,
        leave_type=body.leave_type,
        start_date=body.start_date,
        end_date=body.end_date,
        reason=body.reason,
    )
    db.add(lv)
    db.commit()
    return {"id": lv.id, "employee_code": target, "status": lv.status}


def _decide_leave(leave_id: str, new_status: str, user: dict, db: Session) -> dict:
    lv = db.get(LeaveRequest, leave_id)
    if not lv:
        raise HrmError(404, "LEAVE_NOT_FOUND", "Pengajuan cuti tidak ditemukan")
    emp = _employee_or_404(db, lv.employee_code)
    if lv.employee_code == user.get("sub"):
        raise HrmError(403, "FORBIDDEN", "Cuti sendiri tidak bisa diputuskan sendiri")
    if user.get("role") not in ("DIRECTOR", "HR_MANAGER") and emp.manager_code != user.get("sub"):
        raise HrmError(403, "FORBIDDEN", "Hanya atasan langsung, Manajer HR, atau Direktur yang memutuskan cuti")
    LEAVE.assert_transition(lv.status, new_status)
    lv.status = new_status
    lv.decided_by = user.get("sub")
    db.commit()
    return {"id": lv.id, "employee_code": lv.employee_code, "status": lv.status}


@app.post("/api/v1/leaves/{leave_id}/approve")
def approve_leave(leave_id: str, user: dict = Depends(require_roles(*EMPLOYEE_ROLES)), db: Session = Depends(get_db)):
    return _decide_leave(leave_id, "APPROVED", user, db)


@app.post("/api/v1/leaves/{leave_id}/reject")
def reject_leave(leave_id: str, user: dict = Depends(require_roles(*EMPLOYEE_ROLES)), db: Session = Depends(get_db)):
    return _decide_leave(leave_id, "REJECTED", user, db)


@app.post("/api/v1/payroll-runs/{period}/approve-hr")
def approve_payroll_hr(
    period: str,
    user: dict = Depends(require_roles("HR_MANAGER", "DIRECTOR")),
    db: Session = Depends(get_db),
):
    pr = db.query(PayrollRun).filter_by(payroll_period=period).first()
    if not pr:
        raise HrmError(404, "PAYROLL_NOT_FOUND", "Periode payroll tidak ditemukan")
    PAYROLL.assert_transition(pr.status, "HR_APPROVED")
    pr.status = "HR_APPROVED"
    payload = {
        "payroll_period": pr.payroll_period,
        "total_gross": pr.total_gross,
        "total_bpjs_company": pr.total_bpjs_company,
        "total_pph21": pr.total_pph21,
        "total_net": pr.total_net,
        "total_company_cost": pr.total_company_cost,
    }
    # Diterbitkan lewat outbox dalam transaksi yang sama; relay mengirim ke Finance.
    event_id = enqueue_event(db, OutboxEvent, "payroll.approved", f"PAY-{period}", payload, SOURCE)
    db.commit()
    return {"payroll_period": period, "status": pr.status, "event_published": "payroll.approved", "event_id": event_id}


@app.get("/api/v1/employees/{employee_code}/self-service")
def employee_self_service(
    employee_code: str,
    user: dict = Depends(require_roles(*EMPLOYEE_ROLES)),
    db: Session = Depends(get_db),
):
    # Karyawan hanya melihat data pribadinya sendiri, kecuali HR dan staf payroll.
    if user.get("sub") != employee_code and user.get("role") not in HR_VIEW_ROLES:
        raise HrmError(403, "FORBIDDEN", f"Tidak berhak mengakses slip gaji dan data pribadi milik {employee_code}")
    emp = _employee_or_404(db, employee_code)

    atts = db.query(Attendance).filter_by(employee_code=emp.employee_code).order_by(Attendance.attendance_date.desc()).limit(10).all()
    leaves = db.query(LeaveRequest).filter_by(employee_code=emp.employee_code).all()
    slips = (
        db.query(PayrollItem, PayrollRun.payroll_period)
        .join(PayrollRun, PayrollRun.id == PayrollItem.payroll_run_id)
        .filter(PayrollItem.employee_code == emp.employee_code)
        .order_by(PayrollRun.payroll_period.desc())
        .all()
    )
    return {
        "profile": {
            "employee_code": emp.employee_code,
            "full_name": emp.full_name,
            "email": emp.email,
            "role": emp.role,
            "department_code": emp.department_code,
            "city_code": emp.city_code,
            "shift_name": emp.shift_name,
            "ptkp_status": emp.ptkp_status,
            "base_salary": emp.base_salary,
            "allowance": emp.allowance,
            "kpi_score": float(emp.kpi_score),
            "status": _contract_status(emp, _on_leave_codes(db, _today())),
        },
        "attendances": [
            {"date": a.attendance_date.isoformat(), "check_in": a.check_in_time, "status": a.status, "gps": a.gps_location}
            for a in atts
        ],
        "leaves": [
            {"id": l.id, "leave_type": l.leave_type, "start_date": l.start_date.isoformat(), "end_date": l.end_date.isoformat(), "reason": l.reason, "status": l.status}
            for l in leaves
        ],
        # Hanya slip dari payroll yang sudah dihitung; tanpa slip perkiraan.
        "slips": [
            {
                "period": period,
                "base_salary": s.base_salary,
                "allowance": s.allowance,
                "transport_meal": s.transport_meal,
                "overtime_pay": s.overtime_pay,
                "incentive_amount": s.incentive_amount,
                "gross_salary": s.gross_salary,
                "bpjs_employee": s.bpjs_employee,
                "pph21_amount": s.pph21_amount,
                "net_salary": s.net_salary,
            }
            for s, period in slips
        ],
    }


@app.get("/api/v1/dashboard/summary")
def hrm_dashboard_summary(
    user: dict = Depends(require_roles(*HR_VIEW_ROLES)),
    db: Session = Depends(get_db),
):
    employees = db.query(Employee).all()
    emp_map = {e.employee_code: e for e in employees}
    on_leave = _on_leave_codes(db, _today())
    tickets = _open_tickets(db)
    referrals = db.query(ReferralCode).all()
    ref_usages = db.query(ReferralUsage).all()
    ratings = db.query(TechnicianRatingLog).order_by(TechnicianRatingLog.created_at.desc()).limit(15).all()
    payrolls = db.query(PayrollRun).order_by(PayrollRun.payroll_period.desc()).limit(6).all()
    payroll_items = db.query(PayrollItem).all()
    reqs = db.query(JobRequisition).all()
    leaves = db.query(LeaveRequest).all()

    def ready(e: Employee) -> bool:
        return e.status in WORKING_STATUSES and e.is_available and e.employee_code not in on_leave

    return {
        "kpis": {
            "total_employees": len(employees),
            "available_technicians": sum(1 for e in employees if e.role == "TECHNICIAN" and ready(e) and not tickets.get(e.employee_code)),
            "active_referral_codes": sum(1 for r in referrals if r.is_active),
            "open_requisitions": sum(1 for r in reqs if r.status == "OPEN"),
            "latest_payroll_cost": payrolls[0].total_company_cost if payrolls else 0,
        },
        "employees": [
            {
                "employee_code": e.employee_code,
                "full_name": e.full_name,
                "email": e.email,
                "role": e.role,
                "department_code": e.department_code,
                "city_code": e.city_code,
                "shift_name": e.shift_name,
                "status": _contract_status(e, on_leave),
                "is_available": ready(e),
                "is_busy": tickets.get(e.employee_code, 0) > 0,
                "open_tickets": tickets.get(e.employee_code, 0),
                "kpi_score": float(e.kpi_score),
                "base_salary": e.base_salary,
                "allowance": e.allowance,
            }
            for e in employees
        ],
        "referrals": [
            {
                "code": r.code,
                "employee_code": r.employee_code,
                "employee_name": emp_map[r.employee_code].full_name if r.employee_code in emp_map else r.employee_code,
                "total_uses": r.total_uses,
                "total_kpi_points": r.total_kpi_points,
                "total_incentive": sum(u.incentive_amount or 0 for u in ref_usages if u.referral_code == r.code),
                "customers": [
                    {"order_no": u.order_no, "customer_code": u.customer_code, "subscription_code": u.subscription_code, "sku": u.sku}
                    for u in ref_usages
                    if u.referral_code == r.code
                ],
            }
            for r in referrals
        ],
        "technician_ratings": [
            {
                "ticket_code": rt.ticket_code,
                "technician_employee_id": rt.technician_employee_id,
                "technician_name": emp_map[rt.technician_employee_id].full_name if rt.technician_employee_id in emp_map else rt.technician_employee_id,
                "rating_score": rt.rating_score,
                "rating_comment": rt.rating_comment,
            }
            for rt in ratings
        ],
        "requisitions": [
            {"req_code": r.req_code, "department_code": r.department_code, "position_title": r.position_title, "headcount": r.headcount, "status": r.status}
            for r in reqs
        ],
        "leaves": [
            {"id": l.id, "employee_code": l.employee_code, "leave_type": l.leave_type, "start_date": l.start_date.isoformat(), "end_date": l.end_date.isoformat(), "reason": l.reason, "status": l.status}
            for l in leaves
        ],
        "payroll_runs": [
            {
                "payroll_period": p.payroll_period,
                "total_gross": p.total_gross,
                "total_bpjs_company": p.total_bpjs_company,
                "total_pph21": p.total_pph21,
                "total_net": p.total_net,
                "total_company_cost": p.total_company_cost,
                "status": p.status,
            }
            for p in payrolls
        ],
        "payroll_items": [
            {
                "employee_code": pi.employee_code,
                "employee_name": emp_map[pi.employee_code].full_name if pi.employee_code in emp_map else pi.employee_code,
                "base_salary": pi.base_salary,
                "allowance": pi.allowance,
                "transport_meal": pi.transport_meal,
                "overtime_pay": pi.overtime_pay,
                "incentive_amount": pi.incentive_amount,
                "gross_salary": pi.gross_salary,
                "bpjs_employee": pi.bpjs_employee,
                "bpjs_company": pi.bpjs_company,
                "pph21_amount": pi.pph21_amount,
                "net_salary": pi.net_salary,
            }
            for pi in payroll_items
        ],
    }

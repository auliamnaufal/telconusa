"""Event masuk HRM (contracts/events). Penerima bersama menolak event tanpa tanda tangan dan mengabaikan duplikat."""
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

from shared.config import settings
from shared.event_receiver import create_events_router

from app.database import get_db
from app.models import (
    PAYROLL,
    Employee,
    PayrollRun,
    ProcessedEvent,
    ReferralCode,
    ReferralUsage,
    TechnicianRatingLog,
    TicketAssignment,
)


def _technician(db: Session, employee_code: str | None) -> Employee:
    emp = db.query(Employee).filter_by(employee_code=employee_code).first() if employee_code else None
    if emp is None:
        raise HTTPException(status_code=422, detail=f"Teknisi {employee_code} tidak dikenal HRM")
    return emp


def on_ticket_assigned(db: Session, event: dict[str, Any]) -> None:
    data = event["data"]
    _technician(db, data.get("technician_employee_id"))
    row = db.get(TicketAssignment, data["ticket_code"])
    if row is None:
        row = TicketAssignment(ticket_code=data["ticket_code"])
        db.add(row)
    # Penugasan ulang memindahkan tiket ke teknisi baru; teknisi lama otomatis bebas.
    row.technician_employee_id = data["technician_employee_id"]
    row.status = "ASSIGNED"
    row.subscription_code = data.get("subscription_code")
    row.city_code = data.get("city_code")
    row.assigned_by = data.get("assigned_by")
    row.assigned_at = data.get("assigned_at")
    row.resolved_at = None


def on_ticket_resolved(db: Session, event: dict[str, Any]) -> None:
    data = event["data"]
    _technician(db, data.get("technician_employee_id"))
    row = db.get(TicketAssignment, data["ticket_code"])
    if row is None:
        # ticket.assigned belum sampai atau hilang; tetap dicatat selesai agar teknisi tidak terkunci sibuk.
        row = TicketAssignment(ticket_code=data["ticket_code"], technician_employee_id=data["technician_employee_id"])
        db.add(row)
    row.status = "RESOLVED"
    row.ticket_type = data.get("type")
    row.subscription_code = data.get("subscription_code") or row.subscription_code
    row.resolved_at = data.get("resolved_at")


def on_referral_used(db: Session, event: dict[str, Any]) -> None:
    data = event["data"]
    ref = db.get(ReferralCode, (data.get("referral_code") or "").upper())
    if ref is None:
        raise HTTPException(status_code=422, detail=f"Kode referral {data.get('referral_code')} tidak dikenal HRM")
    if db.query(ReferralUsage).filter_by(order_no=data["order_no"]).first():
        return
    db.add(ReferralUsage(
        referral_code=ref.code,
        order_no=data["order_no"],
        subscription_code=data.get("subscription_code"),
        customer_code=data.get("customer_code"),
        sku=data.get("sku"),
        points_awarded=settings.REFERRAL_KPI_POINTS,
    ))
    ref.total_uses += 1
    ref.total_kpi_points += settings.REFERRAL_KPI_POINTS


def on_technician_rated(db: Session, event: dict[str, Any]) -> None:
    data = event["data"]
    _technician(db, data.get("technician_employee_id"))
    score = data.get("rating_score")
    if not isinstance(score, int) or not 1 <= score <= 5:
        raise HTTPException(status_code=422, detail="rating_score harus bilangan bulat 1 sampai 5")
    row = db.query(TechnicianRatingLog).filter_by(ticket_code=data["ticket_code"]).first()
    if row is None:
        row = TechnicianRatingLog(ticket_code=data["ticket_code"], technician_employee_id=data["technician_employee_id"])
        db.add(row)
    row.rating_score = score
    row.rating_comment = data.get("rating_comment")
    row.rated_at = data.get("rated_at")


def on_payroll_paid(db: Session, event: dict[str, Any]) -> None:
    """LEGACY payroll.paid dari Finance; hanya menutup periode yang sudah disetujui HR."""
    pr = db.query(PayrollRun).filter_by(payroll_period=event["data"].get("payroll_period")).first()
    if pr is None:
        raise HTTPException(status_code=422, detail="Periode payroll tidak dikenal HRM")
    if pr.status == "PAID":
        return
    PAYROLL.assert_transition(pr.status, "PAID")
    pr.status = "PAID"


HANDLERS = {
    "ticket.assigned": on_ticket_assigned,
    "ticket.resolved": on_ticket_resolved,
    "referral.used": on_referral_used,
    "technician.rated": on_technician_rated,
    "payroll.paid": on_payroll_paid,
}

events_router = create_events_router(get_db, ProcessedEvent, HANDLERS)

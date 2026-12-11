from datetime import date

from sqlalchemy.orm import Session

from shared.auth import hash_password

from app.database import SessionLocal
from app.models import (
    Attendance,
    Department,
    Employee,
    IdCounter,
    JobRequisition,
    PayrollItem,
    PayrollRun,
    ReferralCode,
    ReferralUsage,
    TechnicianRatingLog,
)

DEPARTMENTS = [
    ("DEP-DIR", "Direksi", "CC-DIR"),
    ("DEP-SALES", "Penjualan & Marketing", "CC-SALES"),
    ("DEP-OPS", "Operasional & Teknisi", "CC-OPS"),
    ("DEP-SCM", "Rantai Pasok (SCM)", "CC-SCM"),
    ("DEP-FIN", "Keuangan (Finance)", "CC-FIN"),
    ("DEP-HR", "SDM (HRM)", "CC-HR"),
]

# Satu akun untuk setiap role di shared.auth.EMPLOYEE_ROLES supaya semua web bisa didemokan.
# (code, nama, email, departemen, role, kota, shift, gaji pokok, tunjangan, PTKP, atasan, tersedia, KPI)
EMPLOYEES = [
    ("EMP-0001", "Hendra Wijaya", "direktur@telconusa.id", "DEP-DIR", "DIRECTOR", "JKT", "OFFICE", 25000000, 5000000, "K/2", None, True, 96.0),
    ("EMP-0010", "Dewi Lestari", "crm.manager@telconusa.id", "DEP-SALES", "CRM_MANAGER", "JKT", "OFFICE", 12000000, 2500000, "K/1", "EMP-0001", True, 91.5),
    ("EMP-0011", "Sinta Maharani", "cs.agent@telconusa.id", "DEP-OPS", "CS_AGENT", "JKT", "MORNING", 4900000, 600000, "TK/0", "EMP-0010", True, 87.0),
    ("EMP-0012", "Yoga Prasetyo", "sales.manager@telconusa.id", "DEP-SALES", "SALES_MANAGER", "JKT", "OFFICE", 11000000, 2000000, "K/1", "EMP-0010", True, 90.0),
    ("EMP-0017", "Budi Santoso", "budi@telconusa.id", "DEP-SALES", "MARKETING", "BDG", "OFFICE", 5500000, 1000000, "TK/0", "EMP-0010", True, 92.0),
    ("EMP-0018", "Intan Permata", "sales@telconusa.id", "DEP-SALES", "SALES_EXEC", "BDG", "OFFICE", 5500000, 1000000, "TK/0", "EMP-0012", True, 88.0),
    ("EMP-0020", "Raka Pratama", "scm.manager@telconusa.id", "DEP-SCM", "SCM_MANAGER", "JKT", "OFFICE", 12000000, 2000000, "K/1", "EMP-0001", True, 89.0),
    ("EMP-0021", "Bagas Wicaksono", "procurement@telconusa.id", "DEP-SCM", "PROCUREMENT_STAFF", "JKT", "OFFICE", 6500000, 1000000, "TK/0", "EMP-0020", True, 86.0),
    ("EMP-0022", "Wulan Sari", "gudang@telconusa.id", "DEP-SCM", "WAREHOUSE_STAFF", "BDG", "MORNING", 5500000, 800000, "TK/0", "EMP-0020", True, 85.5),
    ("EMP-0030", "Mirza Muhyidin", "finance.manager@telconusa.id", "DEP-FIN", "FINANCE_MANAGER", "JKT", "OFFICE", 13000000, 2500000, "TK/0", "EMP-0001", True, 94.0),
    ("EMP-0031", "Lukman Hakim", "accountant@telconusa.id", "DEP-FIN", "ACCOUNTANT", "JKT", "OFFICE", 8000000, 1200000, "K/1", "EMP-0030", True, 88.0),
    ("EMP-0032", "Putri Amelia", "ar@telconusa.id", "DEP-FIN", "AR_STAFF", "JKT", "OFFICE", 6000000, 800000, "TK/0", "EMP-0030", True, 86.5),
    ("EMP-0033", "Andi Firmansyah", "ap@telconusa.id", "DEP-FIN", "AP_STAFF", "JKT", "OFFICE", 6000000, 800000, "TK/0", "EMP-0030", True, 86.0),
    ("EMP-0040", "Nadia Kusuma", "hr.manager@telconusa.id", "DEP-HR", "HR_MANAGER", "JKT", "OFFICE", 12000000, 2000000, "K/0", "EMP-0001", True, 90.0),
    ("EMP-0041", "Lina Rahma", "hr.staff@telconusa.id", "DEP-HR", "HR_STAFF", "JKT", "OFFICE", 6500000, 900000, "TK/0", "EMP-0040", True, 87.5),
    ("EMP-0045", "Dimas Pratama", "payroll@telconusa.id", "DEP-HR", "PAYROLL_STAFF", "JKT", "OFFICE", 7000000, 1000000, "K/0", "EMP-0040", True, 88.0),
    ("EMP-0042", "Rina Kartika", "rina@telconusa.id", "DEP-OPS", "TECHNICIAN", "BDG", "MORNING", 5000000, 1000000, "TK/0", "EMP-0010", True, 95.0),
    ("EMP-0043", "Doni Saputra", "doni@telconusa.id", "DEP-OPS", "TECHNICIAN", "BDG", "MORNING", 5000000, 1000000, "TK/0", "EMP-0010", False, 82.0),
    ("EMP-0044", "Fajar Nugroho", "fajar@telconusa.id", "DEP-OPS", "TECHNICIAN", "SBY", "MORNING", 5000000, 1000000, "K/0", "EMP-0010", True, 88.5),
]


def _set_counter(db: Session, key: str, value: int) -> None:
    row = db.get(IdCounter, key)
    if row is None:
        db.add(IdCounter(key=key, value=value))
    elif row.value < value:
        row.value = value


def _payroll_run(db: Session, period: str, status: str) -> None:
    """Contoh payroll Rina (Tabel 2.29 proposal Finance: total biaya Rp7.374.515)."""
    if db.query(PayrollRun).filter_by(payroll_period=period).first():
        return
    pr = PayrollRun(
        payroll_period=period,
        total_gross=6760115,
        total_bpjs_company=614400,
        total_pph21=87906,
        total_net=6432209,
        total_company_cost=7374515,
        status=status,
    )
    db.add(pr)
    db.flush()
    db.add(PayrollItem(
        payroll_run_id=pr.id,
        employee_code="EMP-0042",
        base_salary=5000000,
        allowance=1000000,
        transport_meal=500000,
        overtime_pay=260115,
        incentive_amount=0,
        gross_salary=6760115,
        bpjs_employee=240000,
        bpjs_company=614400,
        pph21_amount=87906,
        net_salary=6432209,
    ))


def seed_all(db: Session) -> None:
    """Isi data demo; aman dijalankan berulang. Commit di tangan pemanggil."""
    for code, name, cc in DEPARTMENTS:
        if not db.get(Department, code):
            db.add(Department(code=code, name=name, cost_center_code=cc))
    db.flush()

    pw = hash_password("telconusa123", salt="telconusa_seed_salt")
    for code, name, email, dept, role, city, shift, base, allow, ptkp, mgr, avail, kpi in EMPLOYEES:
        if not db.query(Employee).filter_by(employee_code=code).first():
            db.add(Employee(
                employee_code=code, full_name=name, email=email, password_hash=pw,
                department_code=dept, role=role, city_code=city, shift_name=shift,
                base_salary=base, allowance=allow, ptkp_status=ptkp, manager_code=mgr,
                is_available=avail, kpi_score=kpi,
            ))
    db.flush()
    # Karyawan baru dari HR (POST /api/v1/employees) melanjutkan nomor terbesar.
    _set_counter(db, "employee", max(int(e[0][4:]) for e in EMPLOYEES))

    # Kode referral staf marketing Budi dan satu pelanggan di rosternya (notulen B.6-7).
    if not db.get(ReferralCode, "REF-EMP0017"):
        db.add(ReferralCode(code="REF-EMP0017", employee_code="EMP-0017", total_uses=1, total_kpi_points=10))
        db.flush()
        db.add(ReferralUsage(
            referral_code="REF-EMP0017",
            order_no="ORD-2026-000123",
            subscription_code="SUB-000001",
            customer_code="CUS-000123",
            sku="HOME-50",
            points_awarded=10,
        ))

    # Rating teknisi Rina dari CRM (notulen B.5).
    if not db.query(TechnicianRatingLog).filter_by(ticket_code="TKT-000001").first():
        db.add(TechnicianRatingLog(
            ticket_code="TKT-000001",
            technician_employee_id="EMP-0042",
            rating_score=5,
            rating_comment="Teknisi Rina ramah, rapi, dan kecepatan langsung 52 Mbps",
            rated_at="2026-11-25T10:00:00+07:00",
        ))

    if not db.query(Attendance).filter_by(employee_code="EMP-0042", attendance_date=date(2026, 11, 25)).first():
        db.add(Attendance(employee_code="EMP-0042", attendance_date=date(2026, 11, 25), check_in_time="06:55", status="PRESENT", gps_location="-6.8842,107.6138 (Bandung)"))
        db.add(Attendance(employee_code="EMP-0017", attendance_date=date(2026, 11, 25), check_in_time="07:58", status="PRESENT", gps_location="Kantor Cabang Bandung"))

    # Pengajuan tenaga kerja (notulen B.2).
    if not db.query(JobRequisition).filter_by(req_code="REQ-2026-001").first():
        db.add(JobRequisition(req_code="REQ-2026-001", department_code="DEP-OPS", position_title="Teknisi Fiber Optik (Area Surabaya)", headcount=2, status="OPEN"))
    _set_counter(db, "requisition-2026", 1)

    # November sudah disetujui HR; Desember menunggu persetujuan untuk demo payroll.approved ke Finance.
    _payroll_run(db, "2026-11", "HR_APPROVED")
    _payroll_run(db, "2026-12", "CALCULATED")


def seed_hrm() -> None:
    db: Session = SessionLocal()
    try:
        seed_all(db)
        db.commit()
        print("[hrm-api] Seed completed successfully.")
    finally:
        db.close()


if __name__ == "__main__":
    seed_hrm()

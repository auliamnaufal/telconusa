"""Kontrak HRM live: tiket teknisi, roster referral, outbox bersama, penomoran

Revision ID: 0002_kontrak_live
Revises: 0001_initial_hrm
Create Date: 2026-12-11
"""
from alembic import op
import sqlalchemy as sa

revision = "0002_kontrak_live"
down_revision = "0001_initial_hrm"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ticket_assignments",
        sa.Column("ticket_code", sa.String(24), primary_key=True),
        sa.Column("technician_employee_id", sa.String(20), sa.ForeignKey("employees.employee_code"), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="ASSIGNED"),
        sa.Column("ticket_type", sa.String(24), nullable=True),
        sa.Column("subscription_code", sa.String(24), nullable=True),
        sa.Column("city_code", sa.String(10), nullable=True),
        sa.Column("assigned_by", sa.String(20), nullable=True),
        sa.Column("assigned_at", sa.String(32), nullable=True),
        sa.Column("resolved_at", sa.String(32), nullable=True),
    )
    op.create_index("ix_ticket_assignments_technician_status", "ticket_assignments", ["technician_employee_id", "status"])

    # Rating sekarang per tiket CRM (contracts/events/technician.rated), bukan work order lama.
    op.alter_column("technician_rating_logs", "work_order_code", new_column_name="ticket_code",
                    existing_type=sa.String(20), type_=sa.String(24), existing_nullable=False)
    op.add_column("technician_rating_logs", sa.Column("rated_at", sa.String(32), nullable=True))

    # Roster referral: pelanggan di bawah staf marketing. Uang insentif belum disepakati, jadi boleh kosong.
    op.add_column("referral_usages", sa.Column("subscription_code", sa.String(24), nullable=True))
    op.add_column("referral_usages", sa.Column("customer_code", sa.String(24), nullable=True))
    op.add_column("referral_usages", sa.Column("sku", sa.String(32), nullable=True))
    op.alter_column("referral_usages", "monthly_price", existing_type=sa.BigInteger, nullable=True)
    op.alter_column("referral_usages", "incentive_amount", existing_type=sa.BigInteger, nullable=True)

    op.add_column("leave_requests", sa.Column("decided_by", sa.String(20), nullable=True))

    # Outbox lama hanya mencatat (status SENT sejak dibuat, tanpa relay). Diganti tabel shared.outbox.
    op.drop_table("outbox_events")
    op.create_table(
        "outbox_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("event_id", sa.String(40), nullable=False, unique=True),
        sa.Column("event_type", sa.String(60), nullable=False),
        sa.Column("correlation_id", sa.String(40), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("payload_json", sa.Text, nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="PENDING"),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("next_attempt_at", sa.DateTime, nullable=False),
        sa.Column("last_error", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
    )
    op.create_index("ix_outbox_events_status_next", "outbox_events", ["status", "next_attempt_at"])
    op.create_table(
        "dead_letter_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("event_id", sa.String(40), nullable=False),
        sa.Column("event_type", sa.String(60), nullable=False),
        sa.Column("correlation_id", sa.String(40), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("payload_json", sa.Text, nullable=False),
        sa.Column("attempts", sa.Integer, nullable=False),
        sa.Column("last_error", sa.Text, nullable=True),
        sa.Column("dead_at", sa.DateTime, nullable=False),
    )
    op.create_table(
        "id_counters",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("value", sa.BigInteger, nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_table("id_counters")
    op.drop_table("dead_letter_events")
    op.drop_index("ix_outbox_events_status_next", table_name="outbox_events")
    op.drop_table("outbox_events")
    op.create_table(
        "outbox_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("event_type", sa.String(60), nullable=False),
        sa.Column("correlation_id", sa.String(40), nullable=False),
        sa.Column("payload_json", sa.Text, nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="SENT"),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
    )
    op.drop_column("leave_requests", "decided_by")
    op.drop_column("referral_usages", "sku")
    op.drop_column("referral_usages", "customer_code")
    op.drop_column("referral_usages", "subscription_code")
    op.drop_column("technician_rating_logs", "rated_at")
    op.alter_column("technician_rating_logs", "ticket_code", new_column_name="work_order_code",
                    existing_type=sa.String(24), type_=sa.String(20), existing_nullable=False)
    op.drop_index("ix_ticket_assignments_technician_status", table_name="ticket_assignments")
    op.drop_table("ticket_assignments")

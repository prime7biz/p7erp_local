"""Month-end attendance override sheet (disaster recovery) — migration 341.

Separate from daily ``AttendanceEntry`` rows; payroll may use this when the feature flag
is ON and the sheet is effectively active (see ``override_service.is_effective_override``).
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

OVERRIDE_SHEET_STATUSES = (
    "DRAFT",
    "SUBMITTED",
    "CHECKED",
    "ACTIVE",
    "LOCKED",
    "CLOSED",
)

OVERRIDE_CLASS1_STATUSES = (
    "PENDING_CLASS1",
    "APPROVED",
    "REJECTED",
)


class AttendanceOverrideSheet(Base):
    __tablename__ = "hr_attendance_override_sheets"
    __table_args__ = (
        UniqueConstraint("tenant_id", "period_id", name="uq_hr_attendance_override_sheets_tenant_period"),
        CheckConstraint(
            "status IN ("
            + ", ".join(f"'{s}'" for s in OVERRIDE_SHEET_STATUSES)
            + ")",
            name="ck_hr_attendance_override_sheets_status",
        ),
        Index("ix_hr_attendance_override_sheets_tenant_status", "tenant_id", "status"),
        Index("ix_hr_attendance_override_sheets_tenant_class1", "tenant_id", "class1_approval_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    period_id: Mapped[int] = mapped_column(
        ForeignKey("hr_payroll_periods.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="DRAFT", index=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    return_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    working_days_count: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=Decimal("0"))

    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    entered_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    entered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    checked_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    recommended_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    recommended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deactivated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    deactivated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    class1_approval_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    class1_approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    class1_approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    class1_rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow
    )


class AttendanceOverrideLine(Base):
    __tablename__ = "hr_attendance_override_lines"
    __table_args__ = (
        UniqueConstraint("tenant_id", "sheet_id", "employee_id", name="uq_hr_attendance_override_lines_row"),
        Index("ix_hr_attendance_override_lines_tenant_sheet", "tenant_id", "sheet_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sheet_id: Mapped[int] = mapped_column(
        ForeignKey("hr_attendance_override_sheets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    employee_id: Mapped[int] = mapped_column(
        ForeignKey("hr_employees.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    working_days_in_window: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False, default=Decimal("0"), server_default="0"
    )
    absent_days: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False, default=Decimal("0"), server_default="0"
    )
    ot_hours: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), nullable=False, default=Decimal("0"), server_default="0"
    )
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )
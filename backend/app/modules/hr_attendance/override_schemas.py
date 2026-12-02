"""Pydantic schemas for month-end attendance override APIs."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field


class AttendanceOverrideCreateIn(BaseModel):
    period_id: int


class AttendanceOverrideReasonIn(BaseModel):
    reason: str = Field(..., min_length=3, max_length=1000)


class AttendanceOverrideLinePatchIn(BaseModel):
    absent_days: Decimal | None = None
    ot_hours: Decimal | None = None
    remarks: str | None = Field(None, max_length=2000)


class AttendanceOverrideLineBulkItem(BaseModel):
    employee_id: int
    absent_days: Decimal | None = None
    ot_hours: Decimal | None = None
    remarks: str | None = Field(None, max_length=2000)


class AttendanceOverrideLineBulkIn(BaseModel):
    lines: list[AttendanceOverrideLineBulkItem] = Field(..., min_length=1)


class AttendanceOverrideLineOut(BaseModel):
    id: int
    employee_id: int
    employee_code: str | None = None
    employee_name: str | None = None
    department_id: int | None = None
    working_days_in_window: str
    absent_days: str
    ot_hours: str
    remarks: str | None = None


class AttendanceOverrideSheetOut(BaseModel):
    id: int
    period_id: int
    period_code: str | None = None
    period_start: str | None = None
    period_end: str | None = None
    status: str
    reason: str | None = None
    return_reason: str | None = None
    working_days_count: str
    class1_approval_status: str | None = None
    entered_by: int | None = None
    entered_at: str | None = None
    checked_by: int | None = None
    checked_at: str | None = None
    recommended_by: int | None = None
    recommended_at: str | None = None
    activated_at: str | None = None
    deactivated_by: int | None = None
    deactivated_at: str | None = None
    locked_at: str | None = None
    class1_approved_by: int | None = None
    class1_approved_at: str | None = None
    class1_rejection_reason: str | None = None
    created_at: str | None = None
    updated_at: str | None = None
    effective_for_payroll: bool = False


class AttendanceOverrideDetailOut(AttendanceOverrideSheetOut):
    lines: list[AttendanceOverrideLineOut] = Field(default_factory=list)
    total: int = 0
    limit: int = 100
    offset: int = 0


class AttendanceOverrideListOut(BaseModel):
    items: list[AttendanceOverrideSheetOut] = Field(default_factory=list)
    total: int = 0
    limit: int = 100
    offset: int = 0


def decimal_str(v: Decimal | None) -> str:
    if v is None:
        return "0"
    return format(v, "f")


def sheet_to_dict(
    sheet: Any,
    *,
    period: Any | None = None,
    effective: bool = False,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": sheet.id,
        "period_id": sheet.period_id,
        "status": sheet.status,
        "reason": sheet.reason,
        "return_reason": sheet.return_reason,
        "working_days_count": decimal_str(sheet.working_days_count),
        "class1_approval_status": sheet.class1_approval_status,
        "entered_by": sheet.entered_by,
        "entered_at": sheet.entered_at.isoformat() if sheet.entered_at else None,
        "checked_by": sheet.checked_by,
        "checked_at": sheet.checked_at.isoformat() if sheet.checked_at else None,
        "recommended_by": sheet.recommended_by,
        "recommended_at": sheet.recommended_at.isoformat() if sheet.recommended_at else None,
        "activated_at": sheet.activated_at.isoformat() if sheet.activated_at else None,
        "deactivated_by": sheet.deactivated_by,
        "deactivated_at": sheet.deactivated_at.isoformat() if sheet.deactivated_at else None,
        "locked_at": sheet.locked_at.isoformat() if sheet.locked_at else None,
        "class1_approved_by": sheet.class1_approved_by,
        "class1_approved_at": sheet.class1_approved_at.isoformat() if sheet.class1_approved_at else None,
        "class1_rejection_reason": sheet.class1_rejection_reason,
        "created_at": sheet.created_at.isoformat() if sheet.created_at else None,
        "updated_at": sheet.updated_at.isoformat() if sheet.updated_at else None,
        "effective_for_payroll": effective,
    }
    if period is not None:
        out["period_code"] = period.period_code
        out["period_start"] = period.start_date.isoformat()
        out["period_end"] = period.end_date.isoformat()
    return out
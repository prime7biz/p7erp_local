"""Month-end attendance override APIs (disaster recovery)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.auth import get_current_user
from app.common.pagination import HR_LIST_DEFAULT_LIMIT, HR_LIST_MAX_LIMIT
from app.common.tenant import require_tenant
from app.common.tenant_feature_keys import is_hr_month_end_attendance_override_v1_enabled
from app.database import get_db
from app.models import Tenant, User
from app.modules.hr_attendance import override_service as svc
from app.modules.hr_attendance.override_schemas import (
    AttendanceOverrideCreateIn,
    AttendanceOverrideDetailOut,
    AttendanceOverrideLineBulkIn,
    AttendanceOverrideLinePatchIn,
    AttendanceOverrideListOut,
    AttendanceOverrideReasonIn,
    AttendanceOverrideSheetOut,
)

router = APIRouter(prefix="/hr/attendance/overrides", tags=["hr-attendance-override"])


def _ensure_tenant(user: User, tenant: Tenant) -> None:
    if user.tenant_id != tenant.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant mismatch")


def _require_flag(tenant: Tenant) -> None:
    if not is_hr_month_end_attendance_override_v1_enabled(tenant.feature_flags):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Month-end attendance override is not enabled")


@router.get("", response_model=AttendanceOverrideListOut)
async def list_overrides(
    period_id: int | None = Query(default=None),
    limit: int = Query(default=HR_LIST_DEFAULT_LIMIT, ge=1, le=HR_LIST_MAX_LIMIT),
    offset: int = Query(default=0, ge=0),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_tenant(user, tenant)
    _require_flag(tenant)
    await svc.assert_override_read_access(db, user, tenant, tenant.feature_flags)
    items, total = await svc.list_sheets(db, tenant, period_id=period_id, limit=limit, offset=offset)
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@router.get("/{sheet_id}", response_model=AttendanceOverrideDetailOut)
async def get_override(
    sheet_id: int,
    q: str | None = Query(default=None, max_length=200),
    department_id: int | None = Query(default=None),
    limit: int = Query(default=HR_LIST_DEFAULT_LIMIT, ge=1, le=HR_LIST_MAX_LIMIT),
    offset: int = Query(default=0, ge=0),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_tenant(user, tenant)
    _require_flag(tenant)
    await svc.assert_override_read_access(db, user, tenant, tenant.feature_flags)
    return await svc.get_sheet_detail(
        db, tenant, sheet_id, q=q, department_id=department_id, limit=limit, offset=offset
    )


@router.post("", response_model=AttendanceOverrideSheetOut)
async def create_override(
    body: AttendanceOverrideCreateIn,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_tenant(user, tenant)
    _require_flag(tenant)
    sheet, period, _created = await svc.create_or_get_sheet(db, tenant, user, body.period_id)
    eff = svc.is_effective_override_for_payroll(tenant.feature_flags, sheet)
    from app.modules.hr_attendance.override_schemas import sheet_to_dict

    return sheet_to_dict(sheet, period=period, effective=eff)


@router.patch("/{sheet_id}/lines/{employee_id}")
async def patch_override_line(
    sheet_id: int,
    employee_id: int,
    body: AttendanceOverrideLinePatchIn,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_tenant(user, tenant)
    _require_flag(tenant)
    return await svc.patch_line(
        db,
        tenant,
        user,
        sheet_id,
        employee_id,
        absent_days=body.absent_days,
        ot_hours=body.ot_hours,
        remarks=body.remarks,
    )


@router.patch("/{sheet_id}/lines/bulk")
async def patch_override_lines_bulk(
    sheet_id: int,
    body: AttendanceOverrideLineBulkIn,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_tenant(user, tenant)
    _require_flag(tenant)
    items = [
        {
            "employee_id": row.employee_id,
            "absent_days": row.absent_days,
            "ot_hours": row.ot_hours,
            "remarks": row.remarks,
        }
        for row in body.lines
    ]
    return await svc.patch_lines_bulk(db, tenant, user, sheet_id, items)


@router.post("/{sheet_id}/refresh-employees")
async def refresh_override_employees(
    sheet_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_tenant(user, tenant)
    _require_flag(tenant)
    return await svc.refresh_employees(db, tenant, user, sheet_id)


@router.post("/{sheet_id}/submit")
async def submit_override(
    sheet_id: int,
    body: AttendanceOverrideReasonIn,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_tenant(user, tenant)
    _require_flag(tenant)
    return await svc.submit_sheet(db, tenant, user, sheet_id, body.reason)


@router.post("/{sheet_id}/check")
async def check_override(
    sheet_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_tenant(user, tenant)
    _require_flag(tenant)
    return await svc.check_sheet(db, tenant, user, sheet_id)


@router.post("/{sheet_id}/recommend")
async def recommend_override(
    sheet_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_tenant(user, tenant)
    _require_flag(tenant)
    return await svc.recommend_sheet(db, tenant, user, sheet_id)


@router.post("/{sheet_id}/return")
async def return_override(
    sheet_id: int,
    body: AttendanceOverrideReasonIn,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_tenant(user, tenant)
    _require_flag(tenant)
    return await svc.return_sheet(db, tenant, user, sheet_id, body.reason)


@router.post("/{sheet_id}/class1-approve")
async def class1_approve_override(
    sheet_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_tenant(user, tenant)
    _require_flag(tenant)
    return await svc.class1_approve_sheet(db, tenant, user, sheet_id)


@router.post("/{sheet_id}/class1-reject")
async def class1_reject_override(
    sheet_id: int,
    body: AttendanceOverrideReasonIn,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_tenant(user, tenant)
    _require_flag(tenant)
    return await svc.class1_reject_sheet(db, tenant, user, sheet_id, body.reason)


@router.post("/{sheet_id}/activate")
async def legacy_activate_override(
    sheet_id: int,
    body: AttendanceOverrideReasonIn,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_tenant(user, tenant)
    _require_flag(tenant)
    return await svc.legacy_activate_sheet(db, tenant, user, sheet_id, body.reason)


@router.post("/{sheet_id}/deactivate")
async def deactivate_override(
    sheet_id: int,
    body: AttendanceOverrideReasonIn,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_tenant(user, tenant)
    _require_flag(tenant)
    return await svc.deactivate_sheet(db, tenant, user, sheet_id, body.reason)
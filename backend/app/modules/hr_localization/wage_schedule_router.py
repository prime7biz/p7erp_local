"""New effective-dated wage schedule version and bulk move of employees (hr.payroll.manage).

POST /hr/localization/bd-rmg/rules/new-version               create a DRAFT copy of the latest approved schedule with HR's figures
PUT  /hr/localization/bd-rmg/rules/{id}/draft                edit the figures of a DRAFT version
GET  /hr/localization/bd-rmg/rules/{id}/apply-preview        read-only: who moves to which grade, at what pay
POST /hr/localization/bd-rmg/rules/{id}/apply                move employees (all-or-nothing, idempotent)

Approval stays on the existing POST /rules/{id}/approve (manager/admin).
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.auth import get_current_user
from app.common.permissions import PERMISSION_HR_PAYROLL_MANAGE, assert_hr_manager_or_permission
from app.common.tenant import require_tenant
from app.database import get_db, safe_async_session_rollback
from app.models import Tenant, User
from app.modules.hr.change_approval_guard import assert_direct_edit_allowed
from app.modules.hr_localization import wage_schedule_apply_service as apply_svc
from app.modules.hr_localization import wage_schedule_service as svc
from app.modules.hr_localization.rules_router import PREVIEW_EMPLOYEE_CAP
from app.modules.hr_localization.rules_service import lock_tenant, rule_set_or_404, rule_set_out

router = APIRouter(prefix="/hr/localization/bd-rmg", tags=["hr-localization"])


def _ensure_tenant(user: User, tenant: Tenant) -> None:
    if user.tenant_id != tenant.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant mismatch")


async def _payroll_manage(db: AsyncSession, user: User, tenant_id: int) -> None:
    await assert_hr_manager_or_permission(db, user, tenant_id, permission_key=PERMISSION_HR_PAYROLL_MANAGE)


class WageRateRowIn(BaseModel):
    rate_code: str = Field(min_length=1, max_length=16)
    basic: str = Field(min_length=1, max_length=20)
    house_rent: str = Field(min_length=1, max_length=20)
    medical: str = Field(min_length=1, max_length=20)
    transport: str = Field(min_length=1, max_length=20)
    food: str = Field(min_length=1, max_length=20)
    gross: str = Field(min_length=1, max_length=20)


class WageScheduleVersionIn(BaseModel):
    effective_from: date
    circular_reference: str = Field(min_length=3, max_length=200)
    rates: list[WageRateRowIn] = Field(min_length=1, max_length=60)


class WageScheduleDraftIn(BaseModel):
    circular_reference: str = Field(min_length=3, max_length=200)
    rates: list[WageRateRowIn] = Field(min_length=1, max_length=60)


class WageApplyItem(BaseModel):
    employee_id: int
    action: Literal["APPLY", "SKIP"]
    wage_rate_id: int | None = None


class WageApplyIn(BaseModel):
    request_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    items: list[WageApplyItem] = Field(min_length=1, max_length=PREVIEW_EMPLOYEE_CAP)


@router.post("/rules/new-version", status_code=status.HTTP_201_CREATED)
async def create_new_version(
    body: WageScheduleVersionIn,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_tenant(user, tenant)
    await _payroll_manage(db, user, tenant.id)
    try:
        await lock_tenant(db, tenant.id)
        rs = await svc.create_version(
            db,
            tenant=tenant,
            user=user,
            effective_from=body.effective_from,
            circular_reference=body.circular_reference.strip(),
            rows=body.rates,
        )
        await db.commit()
    except HTTPException:
        await safe_async_session_rollback(db)
        raise
    except Exception:
        await safe_async_session_rollback(db)
        raise
    await db.refresh(rs)
    return rule_set_out(rs)


@router.put("/rules/{rule_set_id}/draft")
async def update_draft(
    rule_set_id: int,
    body: WageScheduleDraftIn,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_tenant(user, tenant)
    await _payroll_manage(db, user, tenant.id)
    try:
        await lock_tenant(db, tenant.id)
        rs = await rule_set_or_404(db, tenant.id, rule_set_id, lock=True)
        rs = await svc.update_draft(
            db, tenant=tenant, user=user, rs=rs, circular_reference=body.circular_reference.strip(), rows=body.rates
        )
        await db.commit()
    except HTTPException:
        await safe_async_session_rollback(db)
        raise
    except Exception:
        await safe_async_session_rollback(db)
        raise
    await db.refresh(rs)
    return rule_set_out(rs)


@router.get("/rules/{rule_set_id}/apply-preview")
async def apply_preview(
    rule_set_id: int,
    limit: int = Query(default=PREVIEW_EMPLOYEE_CAP, ge=1, le=PREVIEW_EMPLOYEE_CAP),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_tenant(user, tenant)
    await _payroll_manage(db, user, tenant.id)
    rs = await rule_set_or_404(db, tenant.id, rule_set_id)
    if rs.status != "APPROVED":
        raise HTTPException(status_code=409, detail="Approve the wage schedule before moving employees to it")
    return await apply_svc.build_apply_preview(db, tenant, rs, limit)


@router.post("/rules/{rule_set_id}/apply")
async def apply_schedule(
    rule_set_id: int,
    body: WageApplyIn,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_tenant(user, tenant)
    await _payroll_manage(db, user, tenant.id)
    assert_direct_edit_allowed(tenant)
    await lock_tenant(db, tenant.id)
    rs = await rule_set_or_404(db, tenant.id, rule_set_id, lock=True)
    items = [(i.employee_id, i.action, i.wage_rate_id) for i in body.items]
    return await apply_svc.apply_items(
        db, tenant=tenant, user=user, target=rs, request_id=body.request_id, items=items
    )

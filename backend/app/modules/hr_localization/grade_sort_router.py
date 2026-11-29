"""Step 0 wage-grade sorter for existing workers (hr.payroll.manage).

GET  /hr/localization/bd-rmg/grade-sort/preview   read-only suggestions per active employee
POST /hr/localization/bd-rmg/grade-sort/apply     writes HR's confirmed choices (all-or-nothing, idempotent)
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.auth import get_current_user
from app.common.business_date import today_local
from app.common.permissions import PERMISSION_HR_PAYROLL_MANAGE, assert_hr_manager_or_permission
from app.common.tenant import require_tenant
from app.database import get_db
from app.models import Tenant, User
from app.modules.hr.change_approval_guard import assert_direct_edit_allowed
from app.modules.hr_localization import grade_sort_service as svc
from app.modules.hr_localization.rules_router import PREVIEW_EMPLOYEE_CAP

router = APIRouter(prefix="/hr/localization/bd-rmg", tags=["hr-localization"])


def _ensure_tenant(user: User, tenant: Tenant) -> None:
    if user.tenant_id != tenant.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant mismatch")


async def _payroll_manage(db: AsyncSession, user: User, tenant_id: int) -> None:
    await assert_hr_manager_or_permission(db, user, tenant_id, permission_key=PERMISSION_HR_PAYROLL_MANAGE)


class GradeSortItem(BaseModel):
    employee_id: int
    action: Literal["GRADE", "MANAGEMENT_EXEMPT", "SKIP"]
    wage_rate_id: int | None = None


class GradeSortApply(BaseModel):
    request_id: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    items: list[GradeSortItem] = Field(min_length=1, max_length=PREVIEW_EMPLOYEE_CAP)


@router.get("/grade-sort/preview")
async def grade_sort_preview(
    as_of: date | None = Query(default=None),
    limit: int = Query(default=PREVIEW_EMPLOYEE_CAP, ge=1, le=PREVIEW_EMPLOYEE_CAP),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_tenant(user, tenant)
    await _payroll_manage(db, user, tenant.id)
    return await svc.build_preview(db, tenant.id, as_of or today_local(tenant), limit)


@router.post("/grade-sort/apply")
async def grade_sort_apply(
    body: GradeSortApply,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_tenant(user, tenant)
    await _payroll_manage(db, user, tenant.id)
    assert_direct_edit_allowed(tenant)
    items = [(i.employee_id, i.action, i.wage_rate_id) for i in body.items]
    return await svc.apply_items(db, tenant=tenant, user_id=user.id, request_id=body.request_id, items=items)

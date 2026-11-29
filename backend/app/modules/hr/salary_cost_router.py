"""GET /hr/dashboard/salary-cost: read-only salary bill and month-to-date accrual.

Fail closed: only admin / manager or users with hr.payroll.manage get figures. Everyone else gets
``{"allowed": false}`` with no money in the response, and the dashboard hides the banner.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.auth import get_current_user
from app.common.business_date import today_local
from app.common.permissions import PERMISSION_HR_PAYROLL_MANAGE, assert_hr_manager_or_permission
from app.common.tenant import require_tenant
from app.database import get_db
from app.models import Tenant, User
from app.modules.hr.salary_cost_service import build_salary_cost

router = APIRouter(prefix="/hr", tags=["hr"])


@router.get("/dashboard/salary-cost")
async def get_salary_cost(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if user.tenant_id != tenant.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant mismatch")
    try:
        await assert_hr_manager_or_permission(db, user, tenant.id, permission_key=PERMISSION_HR_PAYROLL_MANAGE)
    except HTTPException as exc:
        if exc.status_code == status.HTTP_403_FORBIDDEN:
            return {"allowed": False}
        raise
    return await build_salary_cost(db, tenant, today_local(tenant))

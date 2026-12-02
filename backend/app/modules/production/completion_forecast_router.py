"""P1-4 completion and shipment delay forecast API (GET only, read-only, tenant scoped, no money).

Every endpoint:
1. needs the permission `production.planning.read` (router-level dependency)
2. needs the signed-in user to belong to the resolved tenant (403 "Tenant mismatch")
3. returns 404 "Not found" unless `completion_forecast_v1` is exactly true
4. returns 404 "Order not found" for an order that is missing OR belongs to another tenant (no existence leak)
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.auth import get_current_user
from app.common.business_date import today_local
from app.common.permissions import require_internal_permission
from app.common.tenant import require_tenant
from app.common.tenant_feature_keys import is_completion_forecast_v1_enabled
from app.database import get_db
from app.models import Tenant, User
from app.modules.production import completion_forecast_math as fm
from app.modules.production.completion_forecast_service import forecast_order, list_line_plan_forecasts

router = APIRouter(
    prefix="/production/forecast",
    tags=["production-completion-forecast"],
    dependencies=[Depends(require_internal_permission("production.planning.read"))],
)


def _ensure_tenant_user(user: User, tenant: Tenant) -> None:
    if user.tenant_id != tenant.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant mismatch")


def _require_enabled(tenant: Tenant) -> None:
    if not is_completion_forecast_v1_enabled(tenant.feature_flags):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")


@router.get("/line-plans")
async def completion_forecast_line_plans(
    line_status: Literal["in_progress", "planned"] = Query("in_progress", alias="status"),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_tenant_user(user, tenant)
    _require_enabled(tenant)
    return await list_line_plan_forecasts(db, tenant.id, as_of=today_local(tenant), line_status=line_status)


@router.get("/orders/{order_id}")
async def completion_forecast_order(
    order_id: int = Path(ge=1, le=2_147_483_647),
    buffer_days: int = Query(
        fm.DEFAULT_SHIPMENT_BUFFER_DAYS,
        ge=0,
        le=fm.MAX_SHIPMENT_BUFFER_DAYS,
        description="Calendar days before the delivery date that the shipment must be ready",
    ),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _ensure_tenant_user(user, tenant)
    _require_enabled(tenant)
    result = await forecast_order(db, tenant, order_id, as_of=today_local(tenant), buffer_days=buffer_days)
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    return result

"""P1-5 start readiness GET (flag `start_readiness_alerts_enabled`, default OFF; read-only).

Shows quantities, so it is mounted with inventory.access AND production.planning.read in main.py.
Flag off: `enabled=false` and no data. Other tenants' ids never reach the query (tenant-scoped service).
"""

from __future__ import annotations

from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.auth import get_current_user
from app.common.business_date import tenant_today
from app.common.tenant import require_tenant
from app.common.tenant_feature_keys import is_start_readiness_alerts_enabled
from app.database import get_db
from app.models import Tenant, User
from app.modules.inventory.start_readiness_service import (
    DEFAULT_WINDOW_DAYS,
    MAX_WINDOW_DAYS,
    MODEL_VERSION,
    assess_start_readiness,
    readiness_payload,
)
from app.modules.merch.deps import ensure_tenant

router = APIRouter(prefix="/inventory", tags=["inventory"])


class ShortItemOut(BaseModel):
    item_id: int
    item_code: str
    item_name: str
    required: str
    available: str
    shortfall: str
    po_before_start: bool
    po_refs_before_start: list[str] = Field(default_factory=list)
    earliest_po_after_start: str | None = None


class LinePlanOut(BaseModel):
    config_id: int
    line_code: str
    line_name: str
    order_id: int
    order_code: str
    start_date: str
    days_to_start: int
    status: str
    reason: str | None = None
    short_items: list[ShortItemOut] = Field(default_factory=list)


class StartReadinessOut(BaseModel):
    enabled: bool
    model_version: str = MODEL_VERSION
    generated_at: datetime | None = None
    today: date | None = None
    window_days: int = DEFAULT_WINDOW_DAYS
    line_plans: list[LinePlanOut] = Field(default_factory=list)


@router.get("/start-readiness", response_model=StartReadinessOut)
async def start_readiness(
    days: int = Query(DEFAULT_WINDOW_DAYS, ge=1, le=MAX_WINDOW_DAYS),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    ensure_tenant(user, tenant)
    if not is_start_readiness_alerts_enabled(tenant.feature_flags):
        return StartReadinessOut(enabled=False, window_days=days)
    today = await tenant_today(db, tenant.id)
    items = await assess_start_readiness(db, tenant.id, window_days=days, today=today)
    return StartReadinessOut(
        enabled=True,
        generated_at=datetime.now(timezone.utc).replace(tzinfo=None),
        today=today,
        window_days=days,
        line_plans=[LinePlanOut(**row) for row in readiness_payload(items)],
    )

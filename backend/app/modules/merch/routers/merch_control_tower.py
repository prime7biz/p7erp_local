"""Merchandising control tower — aggregated summary for merchandiser dashboard."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.auth import get_current_user
from app.common.tenant import require_tenant
from app.database import get_db
from app.models import Tenant, User
from app.modules.merch.commercial_drift_explain_service import build_commercial_drift_explain
from app.modules.merch.deps import ensure_tenant
from app.modules.merch.merch_control_tower_schemas import (
    CommercialDriftExplainOut,
    MerchControlTowerSummaryOut,
)
from app.modules.merch.merch_control_tower_service import build_merch_control_tower_summary

router = APIRouter(prefix="/merch", tags=["merchandising-control-tower"])


@router.get("/control-tower/summary", response_model=MerchControlTowerSummaryOut)
async def merch_control_tower_summary(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    ensure_tenant(user, tenant)
    return await build_merch_control_tower_summary(db, tenant_id=tenant.id)


@router.get("/control-tower/commercial-drift", response_model=CommercialDriftExplainOut)
async def merch_control_tower_commercial_drift(
    worded: bool = Query(
        False,
        description="When true, try optional AI plain-language wording (count facts only; falls back to rules).",
    ),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Read-only order-vs-quotation commercial drift list + explain (Wave 1A). Never mutates orders."""
    ensure_tenant(user, tenant)
    payload = await build_commercial_drift_explain(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        worded=worded,
    )
    return CommercialDriftExplainOut.model_validate(payload)

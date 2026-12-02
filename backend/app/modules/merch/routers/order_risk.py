"""P1-3 order-risk score and TNA heatmap (read-only GETs; flag order_risk_score_enabled, default OFF)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.auth import get_current_user
from app.common.authority.module_access import assert_module_grant_for_permissions
from app.common.permissions import get_user_role_for_tenant, internal_permission_granted
from app.common.tenant import require_tenant
from app.common.tenant_feature_keys import (
    RBAC_MODE_ENFORCE,
    get_tenant_rbac_mode,
    is_order_risk_score_enabled,
)
from app.database import get_db
from app.models import Tenant, User
from app.modules.merch.deps import ensure_tenant
from app.modules.mfg_intelligence.flags import predictive_on
from app.modules.merch.order_risk_service import (
    DEFAULT_HEATMAP_WEEKS,
    DEFAULT_LIMIT,
    MAX_HEATMAP_WEEKS,
    MAX_LIMIT,
    MODEL_VERSION,
    OrderRiskDetailOut,
    OrderRiskListOut,
    TnaHeatmapOut,
    build_order_risk_detail,
    build_order_risk_list,
    build_tna_heatmap,
)

router = APIRouter(prefix="/merch", tags=["merchandising-order-risk"])


def _disabled_list() -> OrderRiskListOut:
    return OrderRiskListOut(enabled=False, model_version=MODEL_VERSION, items=[])


async def _use_forecast(db: AsyncSession, tenant: Tenant, user: User) -> bool:
    """Phase 4 forecast reaches the score only when the Phase 4 gate is on AND the user may see the
    Phase 4 delivery forecast (`production.planning.read`, same rule as the Phase 4 routes).

    Mirrors `_may_see_material_detail`: with RBAC mode off or shadow the check is not enforced,
    so the rule matches the Phase 4 routes. Fail closed otherwise.
    """
    if not predictive_on(tenant):
        return False
    # Fixed-class authority: the Phase 4 routes also require the production module grant when
    # user_authority_classes_v1 is ON (checked in every RBAC mode). A missing grant means no forecast.
    try:
        await assert_module_grant_for_permissions(
            db,
            user,
            ("production.planning.read",),
            feature_flags=tenant.feature_flags,
            match_any=True,
        )
    except HTTPException:
        return False
    if get_tenant_rbac_mode(tenant.feature_flags) != RBAC_MODE_ENFORCE:
        return True
    role = await get_user_role_for_tenant(db, user, tenant.id)
    return internal_permission_granted(role=role, permission_key="production.planning.read")


@router.get("/order-risk", response_model=OrderRiskListOut)
async def list_order_risk(
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    ensure_tenant(user, tenant)
    if not is_order_risk_score_enabled(tenant.feature_flags):
        return _disabled_list()
    return await build_order_risk_list(
        db, tenant_id=tenant.id, limit=limit, use_forecast=await _use_forecast(db, tenant, user)
    )


@router.get("/order-risk/{order_id}", response_model=OrderRiskDetailOut)
async def order_risk_detail(
    order_id: int = Path(ge=1),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    ensure_tenant(user, tenant)
    if not is_order_risk_score_enabled(tenant.feature_flags):
        return OrderRiskDetailOut(enabled=False, model_version=MODEL_VERSION, item=None, reason="DISABLED")
    result = await build_order_risk_detail(
        db, tenant_id=tenant.id, order_id=order_id, use_forecast=await _use_forecast(db, tenant, user)
    )
    if result is None:
        # Same answer for "not found" and "another tenant's order": no existence leak.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")
    return result


@router.get("/tna-heatmap", response_model=TnaHeatmapOut)
async def tna_heatmap(
    weeks: int = Query(DEFAULT_HEATMAP_WEEKS, ge=1, le=MAX_HEATMAP_WEEKS),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    ensure_tenant(user, tenant)
    if not is_order_risk_score_enabled(tenant.feature_flags):
        return TnaHeatmapOut(enabled=False, model_version=MODEL_VERSION)
    return await build_tna_heatmap(db, tenant_id=tenant.id, weeks=weeks)

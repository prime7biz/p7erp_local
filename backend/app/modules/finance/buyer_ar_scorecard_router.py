"""P2-5: buyer AR overdue scorecard HTTP API (flag OFF by default)."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.auth import get_current_user
from app.common.pagination import MAX_PAGE_SIZE
from app.common.permissions import PERMISSION_MIS_REPORT_VIEW, assert_soft_permission_allowed
from app.common.tenant import require_tenant
from app.common.tenant_feature_keys import is_buyer_ar_scorecard_v1_enabled
from app.database import get_db
from app.models import Tenant, User
from app.modules.finance.buyer_ar_scorecard_service import build_buyer_ar_scorecard

router = APIRouter(tags=["finance-buyer-ar-scorecard"])


def _ensure_tenant(user: User, tenant: Tenant) -> None:
    if user.tenant_id != tenant.id:
        raise HTTPException(status_code=403, detail="Tenant mismatch")


@router.get("/finance/buyer-ar-scorecard")
async def buyer_ar_scorecard(
    as_of_date: date | None = Query(default=None),
    limit: int = Query(default=MAX_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Read-only buyer AR overdue ranking (not classic sales-turnover DSO)."""
    _ensure_tenant(user, tenant)
    if not is_buyer_ar_scorecard_v1_enabled(tenant.feature_flags):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Buyer AR scorecard disabled. Set tenant feature flag buyer_ar_scorecard_v1 to true.",
        )
    await assert_soft_permission_allowed(db, user, tenant.id, permission_key=PERMISSION_MIS_REPORT_VIEW)
    return await build_buyer_ar_scorecard(db, tenant, as_of=as_of_date, limit=limit)

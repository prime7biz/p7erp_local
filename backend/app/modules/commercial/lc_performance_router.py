"""GET /api/v1/commercial/lc-performance — LC value, shipped, realised, outstanding, BTB per master LC."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.auth import get_current_user
from app.common.pagination import MAX_PAGE_SIZE
from app.common.tenant import require_tenant
from app.database import get_db
from app.models import Tenant, User
from app.modules.commercial.lc_performance_service import lc_performance

router = APIRouter(prefix="/commercial", tags=["commercial"])


@router.get("/lc-performance")
async def get_lc_performance(
    limit: int = Query(default=200, ge=1, le=MAX_PAGE_SIZE),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if user.tenant_id != tenant.id:
        raise HTTPException(status_code=403, detail="Tenant mismatch")
    return await lc_performance(db, tenant.id, limit=limit)


@router.get("/master-contracts/{master_contract_id}/discrepancy-check")
async def get_master_contract_discrepancy_check(
    master_contract_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Read-only Decimal rules: MSC amount vs linked PI / order totals (no LLM)."""
    from app.modules.commercial.erp_lc_discrepancy_service import build_master_contract_discrepancy

    if user.tenant_id != tenant.id:
        raise HTTPException(status_code=403, detail="Tenant mismatch")
    if master_contract_id < 1:
        raise HTTPException(status_code=400, detail="Invalid master contract id")
    result = await build_master_contract_discrepancy(
        db, tenant_id=tenant.id, master_contract_id=master_contract_id
    )
    if not result.get("found"):
        raise HTTPException(status_code=404, detail="Master contract not found")
    return result

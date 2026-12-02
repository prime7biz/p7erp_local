"""Production floor suggested manpower APIs (Phase 3).

Mounted under ``/production/manpower`` without the blanket ``production.access`` gate so
HR users with ``hr.manpower.read`` can open the Floor hub tab. Either
``production.planning.read`` or ``hr.manpower.read`` (soft) is enough.
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.auth import get_current_user
from app.common.authz import get_user_role_scoped_to_tenant
from app.common.pagination import MAX_PAGE_SIZE
from app.common.permissions import (
    PERMISSION_HR_MANPOWER_READ,
    assert_soft_permission_allowed,
    soft_permission_denied,
)
from app.common.tenant import require_tenant
from app.common.tenant_feature_keys import (
    is_crew_gap_ot_v1_enabled,
    is_manpower_floor_suggested_v1_enabled,
)
from app.database import get_db, safe_async_session_rollback
from app.models import Tenant, User
from app.modules.production import crew_gap_ot_service, manpower_floor_service as svc

router = APIRouter(prefix="/production/manpower", tags=["production-manpower"])

_PLANNING_READ = "production.planning.read"


def _require_flag(tenant: Tenant) -> None:
    if not is_manpower_floor_suggested_v1_enabled(tenant.feature_flags):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Floor suggested manpower is not enabled",
        )


async def _require_manpower_or_planning_read(db: AsyncSession, user: User, tenant: Tenant) -> None:
    if user.tenant_id != tenant.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant mismatch")
    role = await get_user_role_scoped_to_tenant(db, user, tenant.id)
    # Soft OR: production.planning.read (missing key = allow) OR hr.manpower.read.
    if not soft_permission_denied(role=role, permission_key=_PLANNING_READ):
        return
    await assert_soft_permission_allowed(
        db, user, tenant.id, permission_key=PERMISSION_HR_MANPOWER_READ
    )


async def _require_floor_read(db: AsyncSession, user: User, tenant: Tenant) -> None:
    _require_flag(tenant)
    await _require_manpower_or_planning_read(db, user, tenant)


@router.get("/floor-suggested")
async def floor_suggested(
    factory_unit: str | None = Query(None),
    department_type: str | None = Query(None),
    limit: int = Query(100, ge=1, le=MAX_PAGE_SIZE),
    offset: int = Query(0, ge=0),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _require_floor_read(db, user, tenant)
    try:
        return await svc.build_floor_suggested(
            db,
            tenant.id,
            factory_unit=factory_unit,
            department_type=department_type,
            limit=limit,
            offset=offset,
        )
    except Exception:
        await safe_async_session_rollback(db)
        raise


@router.get("/machine-ratio")
async def machine_ratio(
    factory_unit: str | None = Query(None),
    limit: int = Query(100, ge=1, le=MAX_PAGE_SIZE),
    offset: int = Query(0, ge=0),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _require_floor_read(db, user, tenant)
    try:
        return await svc.build_machine_ratio(
            db,
            tenant.id,
            factory_unit=factory_unit,
            limit=limit,
            offset=offset,
        )
    except Exception:
        await safe_async_session_rollback(db)
        raise


@router.get("/crew-gap-ot")
async def crew_gap_ot(
    production_date: date | None = Query(default=None),
    limit: int = Query(default=MAX_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """P2-7: daily crew shortfall + advisory OT hours (hours only; flag crew_gap_ot_v1)."""
    if not is_crew_gap_ot_v1_enabled(tenant.feature_flags):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Crew gap / OT advisory is not enabled. Set tenant feature flag crew_gap_ot_v1 to true.",
        )
    await _require_manpower_or_planning_read(db, user, tenant)
    try:
        return await crew_gap_ot_service.build_crew_gap_ot_report(
            db, tenant, production_date=production_date, limit=limit
        )
    except Exception:
        await safe_async_session_rollback(db)
        raise

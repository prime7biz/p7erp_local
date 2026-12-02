"""Feature and Free-tier limit guards for freemium tenants."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db

from app.common.tenant import require_tenant
from app.config import get_settings
from app.models import Tenant
from app.modules.billing_catalog.constants import PLAN_CODE_BH_BUSINESS, PLAN_CODE_FREE
from app.modules.billing_catalog.service import is_commercial_freemium_enabled


def _flags(tenant: Tenant) -> dict[str, Any]:
    return tenant.feature_flags if isinstance(tenant.feature_flags, dict) else {}


def require_trade_enabled_for_tenant(tenant: Tenant) -> None:
    """Raise 403 PLAN_FEATURE_LOCKED when trade_enabled is explicitly False."""
    flags = _flags(tenant)
    if flags.get("trade_enabled") is False:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "PLAN_FEATURE_LOCKED",
                "feature": "trade_enabled",
                "suggested_plan_code": PLAN_CODE_BH_BUSINESS,
                "message": "Commercial and trade documents require a Business plan or higher.",
            },
        )


async def require_trade_enabled(
    request: Request,
    tenant: Annotated[Tenant, Depends(require_tenant)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Tenant:
    require_trade_enabled_for_tenant(tenant)
    # Past-due freeze: paid-feature WRITES are blocked, reads still work (data is never deleted).
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        from app.modules.billing_catalog.past_due_service import assert_not_frozen

        await assert_not_frozen(db, tenant, "trade_enabled")
    return tenant


def assert_free_ai_allowed(tenant: Tenant) -> None:
    """Block billable AI for Free freemium tenants when daily limit is 0 (default)."""
    if not is_commercial_freemium_enabled(tenant.feature_flags):
        return
    flags = _flags(tenant)
    # Free plan locks trade; treat as Free when trade is off and freemium on.
    if flags.get("trade_enabled") is not False:
        return
    settings = get_settings()
    if int(settings.freemium_free_daily_ai_limit or 0) <= 0:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "PLAN_LIMIT_EXCEEDED",
                "limit": "ai",
                "suggested_plan_code": PLAN_CODE_BH_BUSINESS,
                "message": "AI features are not included on the Free plan.",
            },
        )


def free_storage_cap_bytes(tenant: Tenant) -> int | None:
    """Return Free-tier storage cap in bytes, or None when not applicable."""
    if not is_commercial_freemium_enabled(tenant.feature_flags):
        return None
    flags = _flags(tenant)
    if flags.get("trade_enabled") is not False:
        return None
    settings = get_settings()
    mb = int(settings.freemium_free_max_storage_mb or 0)
    if mb <= 0:
        return None
    return mb * 1024 * 1024


def raise_storage_limit() -> None:
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={
            "code": "PLAN_LIMIT_EXCEEDED",
            "limit": "storage",
            "suggested_plan_code": PLAN_CODE_FREE,
            "message": "Free plan storage limit reached. Upgrade to add more storage.",
        },
    )

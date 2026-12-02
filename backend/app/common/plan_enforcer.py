"""Subscription plan enforcement (seats + subscription status)."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import PlatformPlan, PlatformPlanVersion, StaffInvitation, Tenant, TenantSubscription, User
from app.modules.billing_catalog.constants import PLAN_CODE_BH_BUSINESS
from app.modules.billing_catalog.service import is_commercial_freemium_enabled

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.utcnow()


async def _subscription_plan(
    db: AsyncSession, tenant_id: int
) -> tuple[TenantSubscription | None, PlatformPlan | None, PlatformPlanVersion | None]:
    sub = (
        await db.execute(select(TenantSubscription).where(TenantSubscription.tenant_id == tenant_id))
    ).scalar_one_or_none()
    if not sub:
        return None, None, None
    plan = await db.get(PlatformPlan, sub.plan_id)
    version: PlatformPlanVersion | None = None
    if sub.plan_version_id:
        version = await db.get(PlatformPlanVersion, sub.plan_version_id)
    return sub, plan, version


async def get_tenant_user_count(db: AsyncSession, tenant_id: int) -> int:
    """Active staff users only (external portal principals are excluded)."""
    return int(
        (
            await db.execute(
                select(func.count())
                .select_from(User)
                .where(User.tenant_id == tenant_id, User.is_active.is_(True))
            )
        ).scalar()
        or 0
    )


async def get_seat_usage(
    db: AsyncSession,
    tenant_id: int,
    *,
    exclude_invitation_id: int | None = None,
) -> dict[str, int]:
    active_users = await get_tenant_user_count(db, tenant_id)
    now = _utc_now()
    inv_q = select(func.count()).select_from(StaffInvitation).where(
        StaffInvitation.tenant_id == tenant_id,
        StaffInvitation.status == "pending",
        StaffInvitation.expires_at > now,
    )
    if exclude_invitation_id is not None:
        inv_q = inv_q.where(StaffInvitation.id != exclude_invitation_id)
    pending_invitations = int((await db.execute(inv_q)).scalar() or 0)
    return {
        "active_users": active_users,
        "pending_invitations": pending_invitations,
        "used_seats": active_users + pending_invitations,
    }


def is_seat_enforcement_active(tenant: Tenant | None) -> bool:
    settings = get_settings()
    if settings.plan_enforcement_enabled:
        return True
    if tenant is None:
        return False
    return is_commercial_freemium_enabled(tenant.feature_flags)


def _effective_max_users(
    sub: TenantSubscription | None,
    plan: PlatformPlan | None,
    version: PlatformPlanVersion | None,
) -> int:
    if sub is not None and sub.seat_limit_override is not None and int(sub.seat_limit_override) > 0:
        return int(sub.seat_limit_override)
    if version is not None and int(version.max_users or 0) > 0:
        return int(version.max_users)
    if plan is not None:
        return int(plan.max_users or 0)
    return 0


async def warn_if_over_user_limit(db: AsyncSession, tenant_id: int) -> None:
    """Log a warning if user count exceeds plan max_users (does not block)."""
    _sub, plan, version = await _subscription_plan(db, tenant_id)
    max_users = _effective_max_users(_sub, plan, version)
    if not max_users:
        return
    usage = await get_seat_usage(db, tenant_id)
    if usage["used_seats"] > max_users:
        logger.warning(
            "Tenant %s exceeds plan user limit (%s > %s)",
            tenant_id,
            usage["used_seats"],
            max_users,
        )


async def assert_can_add_user(
    db: AsyncSession,
    tenant_id: int,
    *,
    exclude_invitation_id: int | None = None,
) -> None:
    """Block new user / invite when enforcement is on and seat limit reached.

    Locks the Tenant row with FOR UPDATE so concurrent invite/create cannot race.
    """
    tenant = (
        await db.execute(select(Tenant).where(Tenant.id == tenant_id).with_for_update())
    ).scalar_one_or_none()
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found")

    # Past-due grace ended on a freemium tenant: no new seats (existing users and data stay).
    from app.modules.billing_catalog.past_due_service import assert_not_frozen

    await assert_not_frozen(db, tenant, "seats")

    if not is_seat_enforcement_active(tenant):
        await warn_if_over_user_limit(db, tenant_id)
        return

    sub, plan, version = await _subscription_plan(db, tenant_id)
    max_users = _effective_max_users(sub, plan, version)
    if not max_users:
        return

    usage = await get_seat_usage(db, tenant_id, exclude_invitation_id=exclude_invitation_id)
    if usage["used_seats"] >= max_users:
        detail: dict[str, Any] = {
            "code": "PLAN_SEAT_LIMIT",
            "message": f"Plan user limit reached ({max_users}). Upgrade to add more seats.",
            "used_seats": usage["used_seats"],
            "active_users": usage["active_users"],
            "pending_invitations": usage["pending_invitations"],
            "max_seats": max_users,
            "suggested_plan_code": PLAN_CODE_BH_BUSINESS,
        }
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


async def assert_subscription_active(db: AsyncSession, tenant_id: int) -> None:
    """Block API usage when subscription is suspended (enforcement mode only)."""
    settings = get_settings()
    if not settings.plan_enforcement_enabled:
        return
    sub, _plan, _version = await _subscription_plan(db, tenant_id)
    if not sub:
        return
    # A cancelled subscription stays usable until the end of the period that was already paid.
    paid_until = sub.current_period_end
    if sub.status == "cancelled" and paid_until is not None and paid_until > datetime.utcnow():
        return
    # Freemium M2 owns past_due via grace + features_frozen (seats / paid writes), not a hard API lockout.
    if sub.status == "past_due" and db is not None:
        tenant = await db.get(Tenant, tenant_id)
        if tenant is not None and is_commercial_freemium_enabled(tenant.feature_flags):
            return
    if sub.status in {"suspended", "cancelled", "past_due", "expired"}:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail="Subscription inactive. Please renew to continue.",
        )

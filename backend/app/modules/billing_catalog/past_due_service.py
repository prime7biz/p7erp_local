"""Freemium payment reminders and past_due grace -> feature freeze (Milestone 2).

Rules (freemium tenants only, i.e. ``commercial_freemium_v1`` is on):
- A pending manual payment older than ``freemium_payment_reminder_days`` gets ONE reminder email.
  A reminder never activates a plan.
- When a subscription becomes ``past_due`` we start a grace period. When the grace period ends,
  ``features_frozen`` turns on: no new seats and no paid-feature writes. Data is never deleted.
- A restored payment (status back to ``active``) clears the freeze and the grace fields.
Tenants without ``commercial_freemium_v1`` are never touched.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import safe_async_session_rollback
from app.models import BillingPayment, Tenant, TenantSubscription, User
from app.modules.audit.service import log_action
from app.modules.billing_catalog.service import is_commercial_freemium_enabled

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.utcnow()


async def _owner_email(db: AsyncSession, tenant_id: int) -> str | None:
    """Company owner = tenant super admin (falls back to the oldest active user)."""
    owner = (
        await db.execute(
            select(User)
            .where(User.tenant_id == tenant_id, User.is_active.is_(True), User.is_tenant_super_admin.is_(True))
            .order_by(User.id)
            .limit(1)
        )
    ).scalar_one_or_none()
    if owner is None:
        owner = (
            await db.execute(
                select(User).where(User.tenant_id == tenant_id, User.is_active.is_(True)).order_by(User.id).limit(1)
            )
        ).scalar_one_or_none()
    return (owner.email or None) if owner else None


async def _send_notice(to_email: str, subject: str, message: str) -> bool:
    """Send an email; return False (never raise) when it fails."""
    try:
        from app.common.email_service import send_billing_notice_email

        await send_billing_notice_email(to_email=to_email, subject=subject, message=message)
        return True
    except Exception:  # noqa: BLE001 - email must never break billing logic
        logger.warning("billing notice email failed", exc_info=True)
        return False


def clear_past_due_state(sub: TenantSubscription) -> None:
    """Payment restored: lift the freeze and forget the grace window."""
    sub.past_due_since = None
    sub.past_due_grace_ends_at = None
    sub.features_frozen = False
    sub.past_due_notified_at = None


async def sync_past_due_state(db: AsyncSession, sub: TenantSubscription) -> None:
    """Call after a subscription status change. Starts grace on past_due; clears it on active."""
    tenant = await db.get(Tenant, sub.tenant_id)
    if tenant is None or not is_commercial_freemium_enabled(tenant.feature_flags):
        return
    now = _utc_now()
    if sub.status == "past_due":
        if sub.past_due_since is None:
            sub.past_due_since = now
            sub.past_due_grace_ends_at = now + timedelta(days=int(get_settings().freemium_past_due_grace_days))
            sub.features_frozen = False
            await log_action(
                db,
                tenant_id=tenant.id,
                action="PAST_DUE_GRACE_STARTED",
                resource="subscription",
                details=f"grace_ends_at={sub.past_due_grace_ends_at.isoformat()}",
            )
        await _notify_past_due_once(db, tenant.id, sub)
    elif sub.status == "active" and (sub.past_due_since or sub.features_frozen):
        clear_past_due_state(sub)
        await log_action(db, tenant_id=tenant.id, action="PAST_DUE_CLEARED", resource="subscription")
    await db.flush()


async def _notify_past_due_once(db: AsyncSession, tenant_id: int, sub: TenantSubscription) -> None:
    if sub.past_due_notified_at is not None:
        return
    email = await _owner_email(db, tenant_id)
    if not email:
        return
    ends = sub.past_due_grace_ends_at.date().isoformat() if sub.past_due_grace_ends_at else "soon"
    ok = await _send_notice(
        email,
        "Payment failed - action needed",
        f"We could not collect your Prime7 ERP subscription payment. Please update it before {ends} "
        "to keep adding users and using paid features. Your data is never deleted.",
    )
    if ok:
        sub.past_due_notified_at = _utc_now()


async def freeze_expired_grace(db: AsyncSession) -> dict[str, int]:
    """Freeze freemium subscriptions whose grace period ended; retry missed notices."""
    from app.workers.tenant_rows import active_tenant_rows
    from app.common.rls import bind_session_bypass, bind_session_tenant

    frozen = 0
    errors = 0
    await bind_session_bypass(db)
    rows = [(tid, flags) for tid, flags in await active_tenant_rows(db) if is_commercial_freemium_enabled(flags)]
    for tenant_id, _flags in rows:
        try:
            await bind_session_tenant(db, tenant_id)
            sub = (
                await db.execute(
                    select(TenantSubscription)
                    .where(TenantSubscription.tenant_id == tenant_id, TenantSubscription.status == "past_due")
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if sub is None:
                continue
            await _notify_past_due_once(db, tenant_id, sub)
            if (
                not sub.features_frozen
                and sub.past_due_grace_ends_at is not None
                and sub.past_due_grace_ends_at <= _utc_now()
            ):
                sub.features_frozen = True
                frozen += 1
                await log_action(db, tenant_id=tenant_id, action="PAST_DUE_FEATURES_FROZEN", resource="subscription")
            await db.commit()
        except Exception:  # noqa: BLE001 - fail closed: log, skip tenant
            errors += 1
            logger.exception("past_due freeze failed tenant_id=%s", tenant_id)
            await safe_async_session_rollback(db)
    return {"frozen": frozen, "errors": errors}


async def send_payment_reminders(db: AsyncSession) -> dict[str, int]:
    """Email the owner once per old pending payment. Never changes plan or payment status."""
    from app.workers.tenant_rows import active_tenant_rows
    from app.common.rls import bind_session_bypass, bind_session_tenant

    settings = get_settings()
    cutoff = _utc_now() - timedelta(days=int(settings.freemium_payment_reminder_days))
    sent = 0
    errors = 0
    await bind_session_bypass(db)
    rows = [(tid, flags) for tid, flags in await active_tenant_rows(db) if is_commercial_freemium_enabled(flags)]
    for tenant_id, _flags in rows:
        try:
            await bind_session_tenant(db, tenant_id)
            pays = (
                await db.execute(
                    select(BillingPayment)
                    .where(
                        BillingPayment.tenant_id == tenant_id,
                        BillingPayment.status == "pending",
                        BillingPayment.reminder_sent_at.is_(None),
                        BillingPayment.created_at <= cutoff,
                    )
                    .with_for_update()
                )
            ).scalars().all()
            if not pays:
                continue
            email = await _owner_email(db, tenant_id)
            if not email:
                continue
            for pay in pays:
                ok = await _send_notice(
                    email,
                    "Your payment is still pending verification",
                    f"Your payment (reference {pay.reference or pay.id}) is still waiting for verification. "
                    "Your plan stays unchanged until our team confirms it.",
                )
                if not ok:
                    continue
                pay.reminder_sent_at = _utc_now()
                sent += 1
                await log_action(
                    db,
                    tenant_id=tenant_id,
                    action="PAYMENT_REMINDER_SENT",
                    resource="billing_payment",
                    details=f"payment:{pay.id}",
                )
            await db.commit()
        except Exception:  # noqa: BLE001
            errors += 1
            logger.exception("payment reminder failed tenant_id=%s", tenant_id)
            await safe_async_session_rollback(db)
    return {"sent": sent, "errors": errors}


# ---- Guards used by seat checks and paid-feature routes ----

async def is_features_frozen(db: AsyncSession, tenant: Tenant) -> bool:
    """True only for freemium tenants whose past_due grace has ended."""
    if not is_commercial_freemium_enabled(tenant.feature_flags):
        return False
    frozen = (
        await db.execute(
            select(TenantSubscription.features_frozen).where(TenantSubscription.tenant_id == tenant.id)
        )
    ).scalar_one_or_none()
    return bool(frozen)


def frozen_error(feature: str) -> HTTPException:
    detail: dict[str, Any] = {
        "code": "PLAN_FEATURES_FROZEN",
        "feature": feature,
        "message": "Your payment is past due. Update payment to add users or change paid features. Your data is safe.",
    }
    return HTTPException(status_code=status.HTTP_402_PAYMENT_REQUIRED, detail=detail)


async def assert_not_frozen(db: AsyncSession, tenant: Tenant, feature: str) -> None:
    if await is_features_frozen(db, tenant):
        raise frozen_error(feature)

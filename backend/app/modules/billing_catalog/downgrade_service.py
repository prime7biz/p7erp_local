"""Atomic freemium downgrade preview + apply (retain selected seats; keep business data)."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    ExternalPrincipal,
    PlatformPlan,
    PlatformPlanVersion,
    StaffInvitation,
    Tenant,
    TenantSubscription,
    User,
)
from app.modules.audit.service import log_action_best_effort
from app.modules.auth.session_service import ENDED_SIGNED_OUT_BY_ADMIN, close_open_sessions
from app.modules.billing_catalog.constants import PLAN_MANAGED_FEATURE_FLAG_KEYS
from app.modules.billing_catalog.service import (
    apply_plan_entitlements,
    get_plan_by_code,
    get_published_version,
    resolve_effective_plan_limits,
)


async def build_downgrade_preview(
    db: AsyncSession,
    *,
    tenant: Tenant,
    target_plan_code: str,
) -> dict[str, Any]:
    target_plan = await get_plan_by_code(db, target_plan_code)
    if target_plan is None:
        raise HTTPException(status_code=404, detail="Target plan not found")
    target_version = await get_published_version(db, target_plan)
    if target_version is None:
        raise HTTPException(status_code=400, detail="Target plan has no published version")

    current = await resolve_effective_plan_limits(db, tenant.id)
    current_features = dict(current.get("features_included") or {})
    target_features = dict(target_version.features_included or target_plan.features_included or {})

    flags_turning_off: list[str] = []
    flags_turning_on: list[str] = []
    for key in PLAN_MANAGED_FEATURE_FLAG_KEYS:
        cur = bool(current_features.get(key)) if key in current_features else None
        nxt = bool(target_features.get(key)) if key in target_features else None
        if cur is True and nxt is False:
            flags_turning_off.append(key)
        if cur is False and nxt is True:
            flags_turning_on.append(key)

    active_users = (
        await db.execute(
            select(User.id, User.email, User.first_name, User.last_name, User.is_tenant_super_admin)
            .where(User.tenant_id == tenant.id, User.is_active.is_(True))
            .order_by(User.id.asc())
        )
    ).all()
    pending_invites = int(
        (
            await db.execute(
                select(func.count())
                .select_from(StaffInvitation)
                .where(StaffInvitation.tenant_id == tenant.id, StaffInvitation.status == "pending")
            )
        ).scalar()
        or 0
    )
    portal_principals = int(
        (
            await db.execute(
                select(func.count())
                .select_from(ExternalPrincipal)
                .where(ExternalPrincipal.tenant_id == tenant.id, ExternalPrincipal.is_active.is_(True))
            )
        ).scalar()
        or 0
    )

    target_max = int(target_version.max_users or target_plan.max_users or 0)
    active_count = len(active_users)
    seats_over_limit = max(0, active_count - target_max) if target_max > 0 else 0

    return {
        "target_plan_code": target_plan.code,
        "target_plan_name": target_version.display_name or target_plan.name,
        "target_max_users": target_max,
        "active_user_count": active_count,
        "seats_over_limit": seats_over_limit,
        "pending_invitations": pending_invites,
        "active_portal_principals": portal_principals,
        "flags_turning_off": flags_turning_off,
        "flags_turning_on": flags_turning_on,
        "active_users": [
            {
                "id": row.id,
                "email": row.email,
                "name": " ".join(p for p in [row.first_name, row.last_name] if p).strip() or None,
                "is_tenant_super_admin": bool(row.is_tenant_super_admin),
            }
            for row in active_users
        ],
        "must_retain_user_ids": [row.id for row in active_users if bool(row.is_tenant_super_admin)],
    }


async def apply_downgrade(
    db: AsyncSession,
    *,
    tenant: Tenant,
    acting_user: User,
    target_plan_code: str,
    retain_user_ids: list[int],
) -> dict[str, Any]:
    locked_tenant = (
        await db.execute(select(Tenant).where(Tenant.id == tenant.id).with_for_update())
    ).scalar_one()

    target_plan = await get_plan_by_code(db, target_plan_code)
    if target_plan is None:
        raise HTTPException(status_code=404, detail="Target plan not found")
    target_version = await get_published_version(db, target_plan)
    if target_version is None:
        raise HTTPException(status_code=400, detail="Target plan has no published version")

    target_max = int(target_version.max_users or target_plan.max_users or 0)
    if target_max <= 0:
        raise HTTPException(status_code=400, detail="Target plan has no seat limit")

    active_users = (
        await db.execute(
            select(User)
            .where(
                User.tenant_id == locked_tenant.id,
                User.is_active.is_(True),
            )
            .with_for_update()
        )
    ).scalars().all()
    by_id = {u.id: u for u in active_users}

    required = {acting_user.id}
    for u in active_users:
        if bool(getattr(u, "is_tenant_super_admin", False)):
            required.add(u.id)

    retain_set = {int(x) for x in retain_user_ids}
    retain_set |= required

    if not retain_set.issubset(set(by_id.keys())):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="retain_user_ids must be active users of this tenant",
        )
    if len(retain_set) > target_max:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Can retain at most {target_max} users on the target plan",
        )
    if not required.issubset(retain_set):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Must retain the acting owner and all tenant super admins",
        )

    deactivate_ids = [uid for uid in by_id if uid not in retain_set]
    for uid in deactivate_ids:
        u = by_id[uid]
        u.is_active = False
        u.auth_session_version = int(u.auth_session_version or 0) + 1
        await close_open_sessions(
            db,
            tenant_id=locked_tenant.id,
            user_id=u.id,
            reason=ENDED_SIGNED_OUT_BY_ADMIN,
        )

    # Cancel excess pending invites (all pending when seats are tight).
    pending = (
        await db.execute(
            select(StaffInvitation)
            .where(
                StaffInvitation.tenant_id == locked_tenant.id,
                StaffInvitation.status == "pending",
            )
            .with_for_update()
        )
    ).scalars().all()
    seats_left_for_invites = max(0, target_max - len(retain_set))
    cancelled = 0
    for inv in pending:
        if seats_left_for_invites <= 0:
            inv.status = "cancelled"
            cancelled += 1
        else:
            seats_left_for_invites -= 1

    # Bump portal session versions without deleting principals or business rows.
    await db.execute(
        update(ExternalPrincipal)
        .where(ExternalPrincipal.tenant_id == locked_tenant.id)
        .values(session_version=ExternalPrincipal.session_version + 1)
    )

    sub = (
        await db.execute(
            select(TenantSubscription)
            .where(TenantSubscription.tenant_id == locked_tenant.id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if sub is None:
        sub = TenantSubscription(
            tenant_id=locked_tenant.id,
            plan_id=target_plan.id,
            plan_version_id=target_version.id,
            provider="manual",
            status="active",
            billing_cycle="monthly",
            auto_renew=False,
        )
        db.add(sub)
    else:
        sub.plan_id = target_plan.id
        sub.plan_version_id = target_version.id
        sub.status = "active"

    apply_plan_entitlements(locked_tenant, target_plan, target_version)
    await db.flush()

    await log_action_best_effort(
        db,
        tenant_id=locked_tenant.id,
        user_id=acting_user.id,
        action="SUBSCRIPTION_DOWNGRADED",
        resource="tenant_subscription",
        details=f"plan={target_plan.code};deactivated={len(deactivate_ids)};cancelled_invites={cancelled}",
    )
    return {
        "ok": True,
        "plan_code": target_plan.code,
        "retained_user_ids": sorted(retain_set),
        "deactivated_user_ids": deactivate_ids,
        "cancelled_invitations": cancelled,
    }

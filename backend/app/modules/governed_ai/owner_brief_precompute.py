"""Deterministic owner-brief precompute (Wave 2). Cache only — send still needs human confirm."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Role, Tenant, User
from app.modules.dashboard.ai_summary_cache import get_cached_ai_summary, set_cached_ai_summary

OWNER_BRIEF_CACHE_TTL = 60 * 60 * 20  # ~20h — morning window


def owner_brief_cache_key(tenant_id: int, as_of: date) -> str:
    return f"governed_ai:owner_brief:{tenant_id}:{as_of.isoformat()}"


async def _pick_admin_user(db: AsyncSession, tenant_id: int) -> User | None:
    row = (
        await db.execute(
            select(User)
            .join(Role, Role.id == User.role_id)
            .where(
                User.tenant_id == tenant_id,
                User.is_active.is_(True),
                Role.name.in_(("admin", "manager", "super_admin", "superadmin", "owner")),
            )
            .order_by(User.id.asc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return row


async def precompute_owner_brief(
    db: AsyncSession,
    tenant: Tenant,
    *,
    as_of: date,
) -> dict[str, Any]:
    """Build rules-only owner brief for one tenant and cache it. Never sends notifications."""
    from app.modules.governed_ai.router import _brief_payload

    user = await _pick_admin_user(db, tenant.id)
    if user is None:
        return {"tenant_id": tenant.id, "skipped": True, "reason": "no_admin_user"}

    payload = await _brief_payload(db, tenant, user)
    cached = {
        "as_of": as_of.isoformat(),
        "metrics": payload.get("metrics") or {},
        "exception_counts": payload.get("exception_counts") or {},
        "highlights": payload.get("highlights") or [],
        "rules_text": payload.get("rules_text") or "Nothing to report.",
        "source": "rules",
        "precomputed": True,
    }
    await set_cached_ai_summary(owner_brief_cache_key(tenant.id, as_of), cached, OWNER_BRIEF_CACHE_TTL)
    return {"tenant_id": tenant.id, "skipped": False, "cached": True}


async def read_precomputed_owner_brief(tenant_id: int, as_of: date) -> dict[str, Any] | None:
    return await get_cached_ai_summary(owner_brief_cache_key(tenant_id, as_of))

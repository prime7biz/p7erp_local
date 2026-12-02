"""Shared helpers for Milestone 2 freemium tests (all rows live in the rolled-back test session)."""

from __future__ import annotations

import uuid
from typing import Any

from app.common.auth import hash_password
from app.models import Role, Tenant, TenantSubscription, User
from app.modules.billing_catalog.constants import PLAN_CODE_FREE
from app.modules.billing_catalog.service import (
    apply_plan_entitlements,
    ensure_freemium_plans,
    get_plan_by_code,
    get_published_version,
)


async def make_tenant(db, *, freemium: bool = True, role_permissions: dict | None = None, plan_code: str = PLAN_CODE_FREE) -> dict[str, Any]:
    """Tenant + owner (admin role) [+ Free subscription when freemium]. Caller never commits for real."""
    suffix = uuid.uuid4().hex[:8]
    tenant = Tenant(
        name=f"M2 {suffix}",
        tenant_type="buying_house",
        company_code=f"M2{suffix.upper()}"[:18],
        is_active=True,
        country_code="BD",
        feature_flags={},
    )
    db.add(tenant)
    await db.flush()
    sub = None
    if freemium:
        await ensure_freemium_plans(db)
        plan = await get_plan_by_code(db, plan_code)
        version = await get_published_version(db, plan)
        apply_plan_entitlements(tenant, plan, version)
        sub = TenantSubscription(
            tenant_id=tenant.id,
            plan_id=plan.id,
            plan_version_id=version.id,
            provider="freemium_self_serve",
            status="active",
            billing_cycle="monthly",
            billing_country_code="BD",
            billing_currency="BDT",
        )
        db.add(sub)
    role = Role(tenant_id=tenant.id, name="admin", display_name="Admin", permissions=role_permissions or {}, is_system=True)
    db.add(role)
    await db.flush()
    owner = User(
        tenant_id=tenant.id,
        role_id=role.id,
        email=f"owner-{suffix}@example.com",
        username=f"owner_{suffix}",
        password_hash=await hash_password("TestPass123!"),
        is_active=True,
        is_tenant_super_admin=True,
    )
    db.add(owner)
    await db.flush()
    return {"tenant": tenant, "sub": sub, "owner": owner, "role": role, "suffix": suffix}


def auth_headers(ctx: dict[str, Any]) -> dict[str, str]:
    from app.common.auth import create_access_token

    owner = ctx["owner"]
    token = create_access_token(owner.id, tenant_id=ctx["tenant"].id, session_version=owner.auth_session_version)
    return {"Authorization": f"Bearer {token}", "X-Tenant-Id": str(ctx["tenant"].id)}

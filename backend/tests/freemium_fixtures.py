"""Shared helpers for freemium Milestone 1 tests."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from app.common.auth import create_access_token, hash_password
from app.database import AsyncSessionLocal
from app.models import PlatformPlan, Role, Tenant, TenantSubscription, User
from app.modules.billing_catalog.constants import PLAN_CODE_FREE
from app.modules.billing_catalog.service import (
    apply_plan_entitlements,
    ensure_freemium_plans,
    get_plan_by_code,
    get_published_version,
)


async def soft_delete_tenant(tenant_id: int) -> None:
    async with AsyncSessionLocal() as db:
        t = await db.get(Tenant, tenant_id)
        if t is not None:
            t.deleted_at = datetime.utcnow()
            await db.commit()


async def create_freemium_tenant(
    *,
    plan_code: str = PLAN_CODE_FREE,
    tenant_type: str = "buying_house",
    extra_users: int = 0,
) -> dict[str, Any]:
    """Create an active freemium tenant with an admin user + JWT. Caller must soft-delete."""
    suffix = uuid.uuid4().hex[:8]
    async with AsyncSessionLocal() as db:
        await ensure_freemium_plans(db)
        plan = await get_plan_by_code(db, plan_code)
        assert plan is not None, f"plan {plan_code} missing"
        version = await get_published_version(db, plan)
        assert version is not None

        tenant = Tenant(
            name=f"Fr {suffix}",
            tenant_type=tenant_type,
            company_code=f"FR{suffix.upper()}"[:18],
            is_active=True,
            country_code="BD",
            feature_flags={},
        )
        db.add(tenant)
        await db.flush()
        apply_plan_entitlements(tenant, plan, version)
        db.add(
            TenantSubscription(
                tenant_id=tenant.id,
                plan_id=plan.id,
                plan_version_id=version.id,
                provider="freemium_self_serve",
                status="active",
                billing_cycle="monthly",
                billing_country_code="BD",
                billing_currency="BDT",
            )
        )
        role = Role(
            tenant_id=tenant.id,
            name="admin",
            display_name="Admin",
            permissions={},
            is_system=True,
        )
        db.add(role)
        await db.flush()
        admin = User(
            tenant_id=tenant.id,
            role_id=role.id,
            email=f"admin-{suffix}@example.com",
            password_hash=await hash_password("TestPass123!"),
            is_active=True,
            is_tenant_super_admin=True,
        )
        db.add(admin)
        extras: list[User] = []
        for i in range(extra_users):
            u = User(
                tenant_id=tenant.id,
                role_id=role.id,
                email=f"u{i}-{suffix}@example.com",
                password_hash=await hash_password("TestPass123!"),
                is_active=True,
                is_tenant_super_admin=False,
            )
            db.add(u)
            extras.append(u)
        await db.commit()
        await db.refresh(admin)
        for u in extras:
            await db.refresh(u)
        token = create_access_token(
            admin.id, tenant_id=tenant.id, session_version=admin.auth_session_version
        )
        return {
            "tenant_id": tenant.id,
            "tenant": tenant,
            "admin": admin,
            "extras": extras,
            "token": token,
            "headers": {
                "Authorization": f"Bearer {token}",
                "X-Tenant-Id": str(tenant.id),
            },
            "plan": plan,
            "version": version,
            "suffix": suffix,
        }

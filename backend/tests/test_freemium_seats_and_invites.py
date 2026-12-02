"""Milestone 1 Phase 5: Free seat caps via assert_can_add_user (FOR UPDATE path)."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.common.plan_enforcer import assert_can_add_user
from app.database import AsyncSessionLocal
from tests.freemium_fixtures import create_freemium_tenant, soft_delete_tenant


@pytest.mark.asyncio
async def test_free_plan_blocks_fourth_seat():
    ctx = await create_freemium_tenant(extra_users=2)  # admin + 2 = 3 seats used
    tenant_id = int(ctx["tenant_id"])
    try:
        async with AsyncSessionLocal() as db:
            with pytest.raises(HTTPException) as ei:
                await assert_can_add_user(db, tenant_id)
            assert ei.value.status_code == 403
            detail = ei.value.detail
            assert isinstance(detail, dict)
            assert detail.get("code") == "PLAN_SEAT_LIMIT"
            assert detail.get("max_seats") == 3
    finally:
        await soft_delete_tenant(tenant_id)


@pytest.mark.asyncio
async def test_free_plan_allows_seat_when_under_cap():
    ctx = await create_freemium_tenant(extra_users=0)  # 1 active user
    tenant_id = int(ctx["tenant_id"])
    try:
        async with AsyncSessionLocal() as db:
            await assert_can_add_user(db, tenant_id)  # should not raise
    finally:
        await soft_delete_tenant(tenant_id)


@pytest.mark.asyncio
async def test_legacy_tenant_without_freemium_not_seat_blocked():
    """Without commercial_freemium_v1 and without global PLAN_ENFORCEMENT, seats are advisory."""
    from datetime import datetime
    import uuid

    from app.common.auth import hash_password
    from app.models import Role, Tenant, User

    suffix = uuid.uuid4().hex[:8]
    tenant_id: int | None = None
    try:
        async with AsyncSessionLocal() as db:
            tenant = Tenant(
                name=f"Legacy {suffix}",
                tenant_type="buying_house",
                company_code=f"LG{suffix.upper()}"[:18],
                is_active=True,
                feature_flags={},  # no commercial_freemium_v1
            )
            db.add(tenant)
            await db.flush()
            role = Role(tenant_id=tenant.id, name="admin", display_name="Admin", permissions={})
            db.add(role)
            await db.flush()
            for i in range(5):
                db.add(
                    User(
                        tenant_id=tenant.id,
                        role_id=role.id,
                        email=f"l{i}-{suffix}@example.com",
                        password_hash=await hash_password("x"),
                        is_active=True,
                    )
                )
            await db.commit()
            tenant_id = tenant.id

            # With freemium off: if plan_enforcement_enabled is False, assert passes.
            # If global enforcement is on without a subscription, max_users=0 → also passes.
            await assert_can_add_user(db, tenant.id)
    finally:
        if tenant_id is not None:
            await soft_delete_tenant(tenant_id)

"""Milestone 1 Phase 5: Free plan feature locks + seat-upgrade without settings.access."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.modules.billing_catalog.guards import require_trade_enabled_for_tenant
from fastapi import HTTPException
from tests.freemium_fixtures import create_freemium_tenant, soft_delete_tenant


@pytest.mark.asyncio
async def test_free_tenant_trade_guard_blocks():
    ctx = await create_freemium_tenant()
    tenant_id = int(ctx["tenant_id"])
    try:
        # Reloaded ORM flags after create
        from app.database import AsyncSessionLocal
        from app.models import Tenant

        async with AsyncSessionLocal() as db:
            tenant = await db.get(Tenant, tenant_id)
            assert tenant is not None
            assert tenant.feature_flags.get("trade_enabled") is False
            with pytest.raises(HTTPException) as ei:
                require_trade_enabled_for_tenant(tenant)
            assert ei.value.status_code == 403
            assert ei.value.detail["code"] == "PLAN_FEATURE_LOCKED"

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/api/v1/commercial/export-cases", headers=ctx["headers"])
            assert resp.status_code == 403, resp.text
            body = resp.json()
            detail = body.get("detail")
            if isinstance(detail, dict):
                assert detail.get("code") == "PLAN_FEATURE_LOCKED"
    finally:
        await soft_delete_tenant(tenant_id)


@pytest.mark.asyncio
async def test_legacy_tenant_trade_not_blocked_by_freemium_guard():
    from datetime import datetime
    import uuid

    from app.common.auth import create_access_token, hash_password
    from app.database import AsyncSessionLocal
    from app.models import Role, Tenant, User

    suffix = uuid.uuid4().hex[:8]
    tenant_id: int | None = None
    try:
        async with AsyncSessionLocal() as db:
            tenant = Tenant(
                name=f"LegTrade {suffix}",
                tenant_type="both",
                company_code=f"LT{suffix.upper()}"[:18],
                is_active=True,
                feature_flags={},  # trade_enabled not False
            )
            db.add(tenant)
            await db.flush()
            role = Role(tenant_id=tenant.id, name="admin", display_name="Admin", permissions={})
            db.add(role)
            await db.flush()
            user = User(
                tenant_id=tenant.id,
                role_id=role.id,
                email=f"lt-{suffix}@example.com",
                password_hash=await hash_password("TestPass123!"),
                is_active=True,
                is_tenant_super_admin=True,
            )
            db.add(user)
            await db.commit()
            await db.refresh(user)
            tenant_id = tenant.id
            require_trade_enabled_for_tenant(tenant)  # must not raise
            token = create_access_token(user.id, tenant_id=tenant.id, session_version=user.auth_session_version)

        # May 200 or empty list — must not be PLAN_FEATURE_LOCKED
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get(
                "/api/v1/commercial/export-cases",
                headers={"Authorization": f"Bearer {token}", "X-Tenant-Id": str(tenant_id)},
            )
            assert resp.status_code != 403 or (
                isinstance(resp.json().get("detail"), dict)
                and resp.json()["detail"].get("code") != "PLAN_FEATURE_LOCKED"
            )
    finally:
        if tenant_id is not None:
            await soft_delete_tenant(tenant_id)


@pytest.mark.asyncio
async def test_seat_upgrade_request_without_settings_access():
    ctx = await create_freemium_tenant()
    tenant_id = int(ctx["tenant_id"])
    try:
        # Create a non-admin staff user and call seat-upgrade-request
        from app.common.auth import create_access_token, hash_password
        from app.database import AsyncSessionLocal
        from app.models import Role, User

        async with AsyncSessionLocal() as db:
            role = Role(
                tenant_id=tenant_id,
                name="staff",
                display_name="Staff",
                permissions={},
            )
            db.add(role)
            await db.flush()
            staff = User(
                tenant_id=tenant_id,
                role_id=role.id,
                email=f"staff-{ctx['suffix']}@example.com",
                password_hash=await hash_password("TestPass123!"),
                is_active=True,
                is_tenant_super_admin=False,
            )
            db.add(staff)
            await db.commit()
            await db.refresh(staff)
            token = create_access_token(
                staff.id, tenant_id=tenant_id, session_version=staff.auth_session_version
            )

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/billing/seat-upgrade-request",
                headers={"Authorization": f"Bearer {token}", "X-Tenant-Id": str(tenant_id)},
                json={},
            )
            assert resp.status_code == 201, resp.text
            assert resp.json().get("ok") is True
    finally:
        await soft_delete_tenant(tenant_id)


@pytest.mark.asyncio
async def test_downgrade_blocked_without_freemium_flag():
    """Legacy admin cannot self-opt into freemium via downgrade."""
    from datetime import datetime
    import uuid

    from app.common.auth import create_access_token, hash_password
    from app.database import AsyncSessionLocal
    from app.main import app
    from app.models import Role, Tenant, User
    from httpx import ASGITransport, AsyncClient

    suffix = uuid.uuid4().hex[:8]
    tenant_id: int | None = None
    try:
        async with AsyncSessionLocal() as db:
            tenant = Tenant(
                name=f"NoFree {suffix}",
                tenant_type="buying_house",
                company_code=f"NF{suffix.upper()}"[:18],
                is_active=True,
                feature_flags={},
            )
            db.add(tenant)
            await db.flush()
            role = Role(tenant_id=tenant.id, name="admin", display_name="Admin", permissions={})
            db.add(role)
            await db.flush()
            user = User(
                tenant_id=tenant.id,
                role_id=role.id,
                email=f"nf-{suffix}@example.com",
                password_hash=await hash_password("TestPass123!"),
                is_active=True,
                is_tenant_super_admin=True,
            )
            db.add(user)
            await db.commit()
            await db.refresh(user)
            tenant_id = tenant.id
            token = create_access_token(user.id, tenant_id=tenant.id, session_version=user.auth_session_version)

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/settings/billing/downgrade",
                headers={"Authorization": f"Bearer {token}", "X-Tenant-Id": str(tenant_id)},
                json={"plan_code": "p7_free", "retain_user_ids": []},
            )
            assert resp.status_code == 403, resp.text
    finally:
        if tenant_id is not None:
            await soft_delete_tenant(tenant_id)

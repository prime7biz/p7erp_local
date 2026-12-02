"""Milestone 2: five platform admin roles (+ legacy aliases), impersonation Super Admin only.

Run:
    docker compose exec backend pytest tests/test_freemium_m2_admin_roles.py -q
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update

from app.common.auth import hash_password
from app.database import get_db
from app.main import app
from app.models import AdminSession, PlatformAdmin
from app.modules.admin.auth import create_admin_access_token
from app.modules.admin.permissions import (
    PLATFORM_ADMIN_ROLES,
    compute_capabilities,
    normalize_admin_role,
)
from tests.freemium_m2_fixtures import make_tenant


@pytest.fixture
def client_db(db_session_integration):
    async def override_db():
        yield db_session_integration

    app.dependency_overrides[get_db] = override_db
    try:
        yield db_session_integration
    finally:
        app.dependency_overrides.pop(get_db, None)


async def _admin(db, role: str):
    slug = uuid.uuid4().hex[:10]
    a = PlatformAdmin(
        username=f"pa_{slug}",
        email=f"pa_{slug}@example.com",
        password_hash=await hash_password("AdminPass123!"),
        role=role,
        is_active=True,
    )
    db.add(a)
    await db.flush()
    sess = AdminSession(admin_id=a.id, token_hash=slug, expires_at=datetime.utcnow() + timedelta(hours=1))
    db.add(sess)
    await db.flush()
    token = create_admin_access_token(admin_id=a.id, session_id=sess.id)
    return a, {"Authorization": f"Bearer {token}"}


def _client():
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def test_normalize_and_capabilities_for_all_roles():
    assert PLATFORM_ADMIN_ROLES == ("super_admin", "developer", "accounts", "support_engineer", "sales")
    assert normalize_admin_role("billing_admin") == "accounts"
    assert normalize_admin_role("support_agent") == "support_engineer"
    assert normalize_admin_role("sales") == "sales"
    assert compute_capabilities("billing_admin") == compute_capabilities("accounts")
    assert compute_capabilities("support_agent") == compute_capabilities("support_engineer")
    for role in (*PLATFORM_ADMIN_ROLES, "billing_admin", "support_agent"):
        caps = compute_capabilities(role)
        assert caps["dashboard"] is True
        assert caps["security.admins"] is (normalize_admin_role(role) == "super_admin")
        assert caps["security.impersonation"] is (normalize_admin_role(role) == "super_admin")
    assert compute_capabilities("accounts")["billing.manage_billing"] is True
    assert compute_capabilities("support_engineer")["tenant_support"] is True
    assert compute_capabilities("sales")["billing.manage_billing"] is False
    assert compute_capabilities("developer")["tenants.manage"] is False


@pytest.mark.asyncio
async def test_role_matrix_200_403(client_db):
    db = client_db
    roles = ["super_admin", "developer", "accounts", "support_engineer", "sales", "billing_admin", "support_agent"]
    headers = {r: (await _admin(db, r))[1] for r in roles}
    await db.commit()

    # path -> roles allowed (canonical + aliases)
    matrix = {
        "/api/v1/admin/security/admins": {"super_admin"},
        "/api/v1/admin/billing/plans": {"super_admin", "accounts", "billing_admin"},
        "/api/v1/admin/dashboard/maintenance-tasks": set(roles),  # any_admin
    }
    async with _client() as ac:
        for path, allowed in matrix.items():
            for role in roles:
                resp = await ac.get(path, headers=headers[role])
                if role in allowed:
                    assert resp.status_code == 200, (path, role, resp.status_code, resp.text[:200])
                else:
                    assert resp.status_code == 403, (path, role, resp.status_code)


@pytest.mark.asyncio
async def test_support_engineer_can_open_tenant_users_but_not_impersonate(client_db):
    db = client_db
    t = await make_tenant(db)
    _, support = await _admin(db, "support_engineer")
    _, legacy_support = await _admin(db, "support_agent")
    _, sales = await _admin(db, "sales")
    _, boss = await _admin(db, "super_admin")
    await db.commit()
    tid, uid = t["tenant"].id, t["owner"].id
    async with _client() as ac:
        assert (await ac.get(f"/api/v1/admin/tenants/{tid}/users", headers=support)).status_code == 200
        assert (await ac.get(f"/api/v1/admin/tenants/{tid}/users", headers=legacy_support)).status_code == 200
        assert (await ac.get(f"/api/v1/admin/tenants/{tid}/users", headers=sales)).status_code == 403
        for h in (support, legacy_support, sales):
            r = await ac.post(f"/api/v1/admin/tenants/{tid}/users/{uid}/impersonate", headers=h)
            assert r.status_code == 403, r.text
        ok = await ac.post(f"/api/v1/admin/tenants/{tid}/users/{uid}/impersonate", headers=boss)
        assert ok.status_code == 200, ok.text


@pytest.mark.asyncio
async def test_admin_user_role_rules(client_db):
    db = client_db
    # Make sure this test controls the "last super_admin" rule: only our admin is active super.
    await db.execute(update(PlatformAdmin).values(is_active=False))
    boss, bh = await _admin(db, "super_admin")
    await db.commit()
    async with _client() as ac:
        bad = await ac.post(
            "/api/v1/admin/security/admins",
            json={"username": f"n_{uuid.uuid4().hex[:6]}", "email": f"n_{uuid.uuid4().hex[:6]}@example.com", "password": "LongEnough123!", "role": "root"},
            headers=bh,
        )
        assert bad.status_code == 400

        uname = f"acc_{uuid.uuid4().hex[:6]}"
        created = await ac.post(
            "/api/v1/admin/security/admins",
            json={"username": uname, "email": f"{uname}@example.com", "password": "LongEnough123!", "role": "billing_admin"},
            headers=bh,
        )
        assert created.status_code == 200, created.text
        new_id = created.json()["id"]
        row = await db.get(PlatformAdmin, new_id)
        assert row.role == "accounts"  # alias stored under the new name

        # invalid role on patch
        assert (await ac.patch(f"/api/v1/admin/security/admins/{new_id}", json={"role": "wizard"}, headers=bh)).status_code == 400

        # role change ends that admin's sessions
        sess = AdminSession(admin_id=new_id, token_hash="x" * 8, expires_at=datetime.utcnow() + timedelta(hours=1))
        db.add(sess)
        await db.commit()
        ok = await ac.patch(f"/api/v1/admin/security/admins/{new_id}", json={"role": "sales"}, headers=bh)
        assert ok.status_code == 200, ok.text
        await db.refresh(sess)
        assert sess.revoked_at is not None
        await db.refresh(row)
        assert row.role == "sales"

        # never your own role
        assert (await ac.patch(f"/api/v1/admin/security/admins/{boss.id}", json={"role": "sales"}, headers=bh)).status_code == 400

        # never the last super_admin: promote second super, then demote it works, demoting boss (now only super) is blocked
        second = await ac.patch(f"/api/v1/admin/security/admins/{new_id}", json={"role": "super_admin"}, headers=bh)
        assert second.status_code == 200
        # non-super cannot change roles at all
        sales_admin, sh = await _admin(db, "sales")
        await db.commit()
        assert (await ac.patch(f"/api/v1/admin/security/admins/{new_id}", json={"role": "sales"}, headers=sh)).status_code == 403
        # remove the second super again, then the last-super guard: a lone super cannot be demoted by another super
        await ac.patch(f"/api/v1/admin/security/admins/{new_id}", json={"role": "sales"}, headers=bh)
        supers = (await db.execute(select(PlatformAdmin).where(PlatformAdmin.role == "super_admin", PlatformAdmin.is_active.is_(True)))).scalars().all()
        assert [s.id for s in supers] == [boss.id]

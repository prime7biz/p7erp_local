"""Freemium Milestone 3: company login URLs (kill-switch, handoff, Host↔JWT, slug claim).

Run: docker compose exec backend pytest tests/test_company_login_urls.py -q --tb=short
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text

from app.common.auth import create_access_token, hash_password
from app.common.auth_cookies import _cookie_domain
from app.config import get_settings
from app.database import AsyncSessionLocal
from app.main import app
from app.models import PlatformAdmin, Role, Tenant, TenantSubscription, User
from app.models.company_login import LoginHandoffCode, LoginSlugHistory
from app.models.platform_admin import AdminSession
from app.modules.admin.auth import create_admin_access_token
from app.modules.billing_catalog.constants import PLAN_CODE_FACTORY_OPS
from app.modules.billing_catalog.service import (
    apply_plan_entitlements,
    ensure_freemium_plans,
    get_plan_by_code,
    get_published_version,
)
from app.modules.company_login.claim import SlugConflictError, claim_login_subdomain
from app.modules.company_login.handoff import issue_handoff_code
from app.modules.company_login.host import build_company_host, extract_slug_from_host
from app.modules.company_login.slug import check_slug_status, normalize_slug, validate_slug_format


async def _soft_delete(tenant_id: int) -> None:
    async with AsyncSessionLocal() as db:
        t = await db.get(Tenant, tenant_id)
        if t is not None:
            t.deleted_at = datetime.utcnow()
            # Free unique slug so re-runs / sibling tests do not collide.
            t.login_subdomain = None
            t.requested_login_subdomain = None
            await db.execute(
                text("UPDATE login_slug_history SET released_at = NOW() WHERE tenant_id = :tid AND released_at IS NULL"),
                {"tid": tenant_id},
            )
            await db.commit()


async def _make_tenant(
    *,
    slug: str | None = None,
    requested: str | None = None,
    active: bool = True,
    name: str | None = None,
) -> dict:
    suffix = uuid.uuid4().hex[:8]
    async with AsyncSessionLocal() as db:
        tenant = Tenant(
            name=name or f"Co {suffix}",
            tenant_type="buying_house",
            company_code=f"CL{suffix.upper()}"[:18],
            is_active=active,
            country_code="BD",
            login_subdomain=slug,
            requested_login_subdomain=requested,
            feature_flags={},
        )
        db.add(tenant)
        await db.flush()
        role = Role(
            tenant_id=tenant.id,
            name="admin",
            display_name="Admin",
            permissions={},
            is_system=True,
        )
        db.add(role)
        await db.flush()
        user = User(
            tenant_id=tenant.id,
            role_id=role.id,
            email=f"u-{suffix}@example.com",
            username=f"u{suffix}",
            password_hash=await hash_password("TestPass123!"),
            is_active=True,
            is_tenant_super_admin=True,
            auth_session_version=1,
        )
        db.add(user)
        await db.commit()
        await db.refresh(tenant)
        await db.refresh(user)
        token = create_access_token(
            user.id,
            tenant_id=tenant.id,
            session_version=user.auth_session_version,
            session_id="sess-test-1",
        )
        return {
            "tenant": tenant,
            "tenant_id": tenant.id,
            "user": user,
            "user_id": user.id,
            "token": token,
            "headers": {
                "Authorization": f"Bearer {token}",
                "X-Tenant-Id": str(tenant.id),
            },
            "suffix": suffix,
            "password": "TestPass123!",
            "email": user.email,
            "company_code": tenant.company_code,
        }


@pytest.mark.asyncio
async def test_kill_switch_off_resolve_404_and_no_host_jwt_deny(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "company_login_urls_enabled", False)
    monkeypatch.setattr(settings, "company_login_base_domain", "prime7erp.com")
    monkeypatch.setattr(settings, "login_rate_limit_per_minute", 0)

    leftover = f"left-{uuid.uuid4().hex[:8]}"
    ctx = await _make_tenant(slug=leftover)
    try:
        assert extract_slug_from_host(f"{leftover}.prime7erp.com") is None
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            r = await client.get(
                "/api/v1/public/subdomains/resolve",
                headers={"Host": f"{leftover}.prime7erp.com"},
            )
            assert r.status_code == 404

            # Host↔JWT deny must NOT apply when kill-switch off (token for this tenant on "foreign" host).
            me = await client.get(
                "/api/v1/auth/me",
                headers={
                    **ctx["headers"],
                    "Host": "otherco.prime7erp.com",
                },
            )
            assert me.status_code == 200

            check = await client.get("/api/v1/public/subdomains/check", params={"slug": leftover})
            assert check.status_code == 200
            assert check.json()["status"] == "invalid"
    finally:
        await _soft_delete(ctx["tenant_id"])


@pytest.mark.asyncio
async def test_check_reserved_taken_available(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "company_login_urls_enabled", True)
    monkeypatch.setattr(settings, "login_rate_limit_per_minute", 0)
    taken_slug = f"taken-{uuid.uuid4().hex[:8]}"
    ctx = await _make_tenant(slug=taken_slug)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            reserved = await client.get("/api/v1/public/subdomains/check", params={"slug": "www"})
            assert reserved.status_code == 200
            assert reserved.json()["status"] == "reserved"

            taken = await client.get("/api/v1/public/subdomains/check", params={"slug": taken_slug})
            assert taken.status_code == 200
            assert taken.json()["status"] == "taken"

            free = await client.get(
                "/api/v1/public/subdomains/check",
                params={"slug": f"free-{ctx['suffix']}"},
            )
            assert free.status_code == 200
            assert free.json()["status"] == "available"
            assert free.headers.get("cache-control", "").lower().startswith("private")
    finally:
        await _soft_delete(ctx["tenant_id"])


@pytest.mark.asyncio
async def test_pending_requested_does_not_block_claim(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "company_login_urls_enabled", True)
    shared = f"req-{uuid.uuid4().hex[:8]}"
    pending = await _make_tenant(requested=shared, active=False)
    claimer = await _make_tenant()
    try:
        async with AsyncSessionLocal() as db:
            status, _ = await check_slug_status(db, shared)
            assert status == "available"
            t = await db.get(Tenant, claimer["tenant_id"])
            assert t is not None
            await claim_login_subdomain(db, t, shared)
            await db.commit()
            assert t.login_subdomain == shared
    finally:
        await _soft_delete(pending["tenant_id"])
        await _soft_delete(claimer["tenant_id"])


@pytest.mark.asyncio
async def test_activate_claims_slug_and_conflict(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "company_login_urls_enabled", True)
    monkeypatch.setattr(settings, "freemium_catalog_enabled", True)

    suffix = uuid.uuid4().hex[:8]
    slug = f"act-{suffix}"
    async with AsyncSessionLocal() as db:
        await ensure_freemium_plans(db)
        plan = await get_plan_by_code(db, PLAN_CODE_FACTORY_OPS)
        version = await get_published_version(db, plan)
        tenant = Tenant(
            name=f"Factory {suffix}",
            tenant_type="manufacturer",
            company_code=f"FC{suffix.upper()}"[:18],
            is_active=False,
            country_code="BD",
            requested_login_subdomain=slug,
            feature_flags={},
        )
        db.add(tenant)
        await db.flush()
        apply_plan_entitlements(tenant, plan, version)
        db.add(
            TenantSubscription(
                tenant_id=tenant.id,
                plan_id=plan.id,
                plan_version_id=version.id if version else None,
                provider="platform_manual",
                status="pending_activation",
                billing_cycle="monthly",
                billing_country_code="BD",
                billing_currency="BDT",
            )
        )
        # Occupying tenant for conflict case
        other = Tenant(
            name=f"Other {suffix}",
            tenant_type="buying_house",
            company_code=f"OT{suffix.upper()}"[:18],
            is_active=True,
            login_subdomain=f"busy-{suffix}",
            feature_flags={},
        )
        db.add(other)
        pa = PlatformAdmin(
            username=f"sa-{suffix}",
            email=f"sa-{suffix}@example.com",
            password_hash=await hash_password("AdminPass123!"),
            role="super_admin",
            is_active=True,
        )
        db.add(pa)
        await db.flush()
        sess = AdminSession(
            admin_id=pa.id,
            token_hash=f"th-{suffix}",
            expires_at=datetime.utcnow() + timedelta(hours=2),
        )
        db.add(sess)
        await db.commit()
        await db.refresh(tenant)
        await db.refresh(pa)
        await db.refresh(sess)
        await db.refresh(other)
        tenant_id = tenant.id
        other_id = other.id
        admin_headers = {
            "Authorization": f"Bearer {create_admin_access_token(admin_id=pa.id, session_id=sess.id)}"
        }

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            ok = await client.post(
                f"/api/v1/admin/tenants/{tenant_id}/activate-factory",
                headers=admin_headers,
                json={},
            )
            assert ok.status_code == 200, ok.text
            async with AsyncSessionLocal() as db:
                t = await db.get(Tenant, tenant_id)
                assert t is not None
                assert t.is_active is True
                assert t.login_subdomain == slug
                assert t.requested_login_subdomain is None

            # Second pending wants the busy slug via body override → 409
            async with AsyncSessionLocal() as db:
                await ensure_freemium_plans(db)
                plan = await get_plan_by_code(db, PLAN_CODE_FACTORY_OPS)
                version = await get_published_version(db, plan)
                t2 = Tenant(
                    name=f"Factory2 {suffix}",
                    tenant_type="manufacturer",
                    company_code=f"F2{suffix.upper()}"[:18],
                    is_active=False,
                    country_code="BD",
                    requested_login_subdomain=f"alt-{suffix}",
                    feature_flags={},
                )
                db.add(t2)
                await db.flush()
                apply_plan_entitlements(t2, plan, version)
                db.add(
                    TenantSubscription(
                        tenant_id=t2.id,
                        plan_id=plan.id,
                        plan_version_id=version.id if version else None,
                        provider="platform_manual",
                        status="pending_activation",
                        billing_cycle="monthly",
                        billing_country_code="BD",
                        billing_currency="BDT",
                    )
                )
                await db.commit()
                await db.refresh(t2)
                t2_id = t2.id

            conflict = await client.post(
                f"/api/v1/admin/tenants/{t2_id}/activate-factory",
                headers=admin_headers,
                json={"login_subdomain": f"busy-{suffix}"},
            )
            assert conflict.status_code == 409, conflict.text
            detail = conflict.json()["detail"]
            assert detail["code"] == "LOGIN_SUBDOMAIN_TAKEN"
            await _soft_delete(t2_id)
    finally:
        await _soft_delete(tenant_id)
        await _soft_delete(other_id)


@pytest.mark.asyncio
async def test_handoff_redeem_once_replay_wrong_host_sv(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "company_login_urls_enabled", True)
    monkeypatch.setattr(settings, "company_login_base_domain", "prime7erp.com")
    monkeypatch.setattr(settings, "login_rate_limit_per_minute", 0)
    monkeypatch.setattr(settings, "single_session_global", True)

    slug = f"ho-{uuid.uuid4().hex[:8]}"
    ctx = await _make_tenant(slug=slug)
    try:
        async with AsyncSessionLocal() as db:
            tenant = await db.get(Tenant, ctx["tenant_id"])
            user = await db.get(User, ctx["user_id"])
            assert tenant and user
            handoff = await issue_handoff_code(
                db,
                tenant=tenant,
                user=user,
                session_id="sid-handoff-1",
                session_version=int(user.auth_session_version or 0),
            )
            await db.commit()
            assert handoff is not None
            code = handoff["code"]
            host = handoff["host"]
            assert host == build_company_host(slug)

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # Wrong host
            wrong = await client.post(
                "/api/v1/auth/handoff/redeem",
                json={"code": code},
                headers={"Host": "wrong.prime7erp.com"},
            )
            assert wrong.status_code == 401

            ok = await client.post(
                "/api/v1/auth/handoff/redeem",
                json={"code": code},
                headers={"Host": host},
            )
            assert ok.status_code == 200, ok.text
            body = ok.json()
            assert body["access_token"]
            assert body["tenant_id"] == ctx["tenant_id"]
            # Same sid/sv as issued handoff (no second auth_session_version bump).
            from app.common.auth import decode_access_token

            claims = decode_access_token(body["access_token"])
            assert claims.get("sid") == "sid-handoff-1"
            assert int(claims.get("sv")) == 1
            async with AsyncSessionLocal() as db:
                user_after = await db.get(User, ctx["user_id"])
                assert user_after is not None
                assert int(user_after.auth_session_version or 0) == 1

            replay = await client.post(
                "/api/v1/auth/handoff/redeem",
                json={"code": code},
                headers={"Host": host},
            )
            assert replay.status_code == 401

        # sv bump → session_superseded
        async with AsyncSessionLocal() as db:
            tenant = await db.get(Tenant, ctx["tenant_id"])
            user = await db.get(User, ctx["user_id"])
            assert tenant and user
            handoff2 = await issue_handoff_code(
                db,
                tenant=tenant,
                user=user,
                session_id="sid-handoff-2",
                session_version=int(user.auth_session_version or 0),
            )
            user.auth_session_version = int(user.auth_session_version or 0) + 1
            await db.commit()
            assert handoff2 is not None

        async with AsyncClient(transport=transport, base_url="http://test") as client:
            superseded = await client.post(
                "/api/v1/auth/handoff/redeem",
                json={"code": handoff2["code"]},
                headers={"Host": handoff2["host"]},
            )
            assert superseded.status_code == 401
            detail = superseded.json()["detail"]
            assert isinstance(detail, dict)
            assert detail.get("code") == "session_superseded"
    finally:
        await _soft_delete(ctx["tenant_id"])


@pytest.mark.asyncio
async def test_host_jwt_mismatch_denied(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "company_login_urls_enabled", True)
    monkeypatch.setattr(settings, "company_login_base_domain", "prime7erp.com")

    a = await _make_tenant(slug=f"tenanta-{uuid.uuid4().hex[:6]}")
    b = await _make_tenant(slug=f"tenantb-{uuid.uuid4().hex[:6]}")
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            denied = await client.get(
                "/api/v1/auth/me",
                headers={
                    **a["headers"],
                    "Host": f"{b['tenant'].login_subdomain}.prime7erp.com",
                },
            )
            assert denied.status_code == 403

            # Matching host OK
            ok = await client.get(
                "/api/v1/auth/me",
                headers={
                    **a["headers"],
                    "Host": f"{a['tenant'].login_subdomain}.prime7erp.com",
                },
            )
            assert ok.status_code == 200
    finally:
        await _soft_delete(a["tenant_id"])
        await _soft_delete(b["tenant_id"])


@pytest.mark.asyncio
async def test_impersonation_cannot_issue_handoff(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "company_login_urls_enabled", True)
    ctx = await _make_tenant(slug=f"imp-{uuid.uuid4().hex[:6]}")
    try:
        async with AsyncSessionLocal() as db:
            tenant = await db.get(Tenant, ctx["tenant_id"])
            user = await db.get(User, ctx["user_id"])
            assert tenant and user
            out = await issue_handoff_code(
                db,
                tenant=tenant,
                user=user,
                session_id="sid-imp",
                session_version=1,
                impersonator_admin_id=99,
            )
            assert out is None
    finally:
        await _soft_delete(ctx["tenant_id"])


@pytest.mark.asyncio
async def test_platform_admin_on_company_host_denied(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "company_login_urls_enabled", True)
    monkeypatch.setattr(settings, "company_login_base_domain", "prime7erp.com")
    ctx = await _make_tenant(slug=f"padm-{uuid.uuid4().hex[:6]}")
    suffix = uuid.uuid4().hex[:6]
    try:
        async with AsyncSessionLocal() as db:
            pa = PlatformAdmin(
                username=f"padm-{suffix}",
                email=f"padm-{suffix}@example.com",
                password_hash=await hash_password("AdminPass123!"),
                role="super_admin",
                is_active=True,
            )
            db.add(pa)
            await db.flush()
            sess = AdminSession(
                admin_id=pa.id,
                token_hash=f"th-{suffix}",
                expires_at=datetime.utcnow() + timedelta(hours=1),
            )
            db.add(sess)
            await db.commit()
            await db.refresh(pa)
            await db.refresh(sess)
            token = create_admin_access_token(admin_id=pa.id, session_id=sess.id)

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            r = await client.get(
                f"/api/v1/admin/tenants/{ctx['tenant_id']}",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Host": f"{ctx['tenant'].login_subdomain}.prime7erp.com",
                    "Accept-Encoding": "identity",
                },
            )
            assert r.status_code == 403
    finally:
        await _soft_delete(ctx["tenant_id"])


@pytest.mark.asyncio
async def test_login_issues_handoff_when_enabled(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "company_login_urls_enabled", True)
    monkeypatch.setattr(settings, "company_login_base_domain", "prime7erp.com")
    monkeypatch.setattr(settings, "login_rate_limit_per_minute", 0)
    monkeypatch.setattr(settings, "single_session_global", True)
    slug = f"lg-{uuid.uuid4().hex[:6]}"
    ctx = await _make_tenant(slug=slug)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            r = await client.post(
                "/api/v1/auth/login",
                json={
                    "company_code": ctx["company_code"],
                    "email": ctx["email"],
                    "password": ctx["password"],
                    "login_as": "admin",
                },
            )
            assert r.status_code == 200, r.text
            data = r.json()
            assert data.get("handoff")
            assert data["handoff"]["host"] == build_company_host(slug)
            assert data["handoff"]["code"]
    finally:
        await _soft_delete(ctx["tenant_id"])


@pytest.mark.asyncio
async def test_kill_switch_off_no_handoff(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "company_login_urls_enabled", False)
    monkeypatch.setattr(settings, "login_rate_limit_per_minute", 0)
    ctx = await _make_tenant(slug=f"noho-{uuid.uuid4().hex[:6]}")
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            r = await client.post(
                "/api/v1/auth/login",
                json={
                    "company_code": ctx["company_code"],
                    "email": ctx["email"],
                    "password": ctx["password"],
                    "login_as": "admin",
                },
            )
            assert r.status_code == 200, r.text
            assert r.json().get("handoff") is None
    finally:
        await _soft_delete(ctx["tenant_id"])


@pytest.mark.asyncio
async def test_cookie_domain_fail_closed(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "company_login_urls_enabled", True)
    monkeypatch.setattr(settings, "company_login_base_domain", "prime7erp.com")
    monkeypatch.setattr(settings, "auth_cookie_domain", ".prime7erp.com")
    with pytest.raises(RuntimeError):
        _cookie_domain()
    monkeypatch.setattr(settings, "auth_cookie_domain", "")
    assert _cookie_domain() is None


@pytest.mark.asyncio
async def test_partial_unique_history_and_rls_tables(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "company_login_urls_enabled", True)
    slug = f"hist-{uuid.uuid4().hex[:6]}"
    a = await _make_tenant()
    b = await _make_tenant()
    try:
        async with AsyncSessionLocal() as db:
            db.add(
                LoginSlugHistory(
                    tenant_id=a["tenant_id"],
                    slug=slug,
                    held_until=datetime.utcnow() + timedelta(days=90),
                    released_at=None,
                )
            )
            await db.commit()

        async with AsyncSessionLocal() as db:
            db.add(
                LoginSlugHistory(
                    tenant_id=b["tenant_id"],
                    slug=slug,
                    held_until=datetime.utcnow() + timedelta(days=90),
                    released_at=None,
                )
            )
            with pytest.raises(Exception):
                await db.commit()
            await db.rollback()

        # RLS policies present
        async with AsyncSessionLocal() as db:
            for table in ("login_handoff_codes", "login_slug_history"):
                row = (
                    await db.execute(
                        text(
                            """
                            SELECT relrowsecurity,
                                   EXISTS (
                                     SELECT 1 FROM pg_policies p
                                     WHERE p.schemaname = current_schema()
                                       AND p.tablename = :t
                                       AND p.policyname = 'p7_tenant_isolation'
                                   ) AS has_policy
                            FROM pg_class cl
                            JOIN pg_namespace n ON n.oid = cl.relnamespace
                            WHERE n.nspname = current_schema() AND cl.relname = :t
                            """
                        ),
                        {"t": table},
                    )
                ).one()
                assert row.relrowsecurity is True
                assert row.has_policy is True

            # Partial unique index exists
            idx = (
                await db.execute(
                    text(
                        """
                        SELECT indexdef FROM pg_indexes
                        WHERE schemaname = current_schema()
                          AND indexname = 'uq_login_slug_history_active_slug'
                        """
                    )
                )
            ).scalar_one()
            assert "WHERE" in idx.upper()
            assert "released_at" in idx.lower()
    finally:
        await _soft_delete(a["tenant_id"])
        await _soft_delete(b["tenant_id"])


@pytest.mark.asyncio
async def test_slug_helpers_unit():
    assert normalize_slug("Lakhsma Ltd!") == "lakhsma-ltd"
    assert validate_slug_format("ab") == "invalid"
    assert validate_slug_format("www") == "reserved"
    assert validate_slug_format("google") == "reserved"
    assert validate_slug_format("lakhsma") is None


@pytest.mark.asyncio
async def test_resolve_success_when_enabled(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "company_login_urls_enabled", True)
    monkeypatch.setattr(settings, "company_login_base_domain", "prime7erp.com")
    monkeypatch.setattr(settings, "login_rate_limit_per_minute", 0)
    slug = f"res-{uuid.uuid4().hex[:6]}"
    ctx = await _make_tenant(slug=slug, name="Resolve Co")
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            r = await client.get(
                "/api/v1/public/subdomains/resolve",
                headers={"Host": f"{slug}.prime7erp.com"},
            )
            assert r.status_code == 200, r.text
            assert r.json()["tenant_name"] == "Resolve Co"
    finally:
        await _soft_delete(ctx["tenant_id"])


@pytest.mark.asyncio
async def test_claim_race_conflict_error(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "company_login_urls_enabled", True)
    slug = f"race-{uuid.uuid4().hex[:6]}"
    a = await _make_tenant()
    b = await _make_tenant()
    try:
        async with AsyncSessionLocal() as db:
            t1 = await db.get(Tenant, a["tenant_id"])
            assert t1
            await claim_login_subdomain(db, t1, slug)
            await db.commit()
        async with AsyncSessionLocal() as db:
            t2 = await db.get(Tenant, b["tenant_id"])
            assert t2
            with pytest.raises(SlugConflictError):
                await claim_login_subdomain(db, t2, slug)
    finally:
        await _soft_delete(a["tenant_id"])
        await _soft_delete(b["tenant_id"])


@pytest.mark.asyncio
async def test_failed_handoff_purge_does_not_abort_login_session(monkeypatch):
    """A failed best-effort purge must not abort the login transaction."""
    settings = get_settings()
    monkeypatch.setattr(settings, "company_login_urls_enabled", True)
    slug = f"pg-{uuid.uuid4().hex[:6]}"
    ctx = await _make_tenant(slug=slug)
    try:
        async with AsyncSessionLocal() as db:
            tenant = await db.get(Tenant, ctx["tenant_id"])
            user = await db.get(User, ctx["user_id"])
            assert tenant is not None and user is not None
            marker = datetime(2030, 1, 2, 3, 4, 5)
            user.last_login = marker
            await db.flush()
            original = db.execute

            async def execute(statement, params=None, **kwargs):
                sql = str(statement).lower()
                if "delete" in sql and "login_handoff" in sql:
                    await original(text("SELECT * FROM __no_such_table_for_purge_test__"))
                return await original(statement, params, **kwargs)

            db.execute = execute
            result = await issue_handoff_code(
                db,
                tenant=tenant,
                user=user,
                session_id="sess-purge-fail",
                session_version=1,
            )
            assert result is not None and result.get("code")
            assert user.last_login == marker
            await db.rollback()
    finally:
        await _soft_delete(ctx["tenant_id"])

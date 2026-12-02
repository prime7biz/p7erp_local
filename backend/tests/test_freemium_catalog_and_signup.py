"""Milestone 1 freemium: catalog seed, Free BH signup, pending factory, trade gate."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.config import get_settings
from app.database import AsyncSessionLocal
from app.main import app
from app.models import PlatformPlan, Tenant, TenantSubscription
from app.modules.billing_catalog.constants import PLAN_CODE_FACTORY_OPS, PLAN_CODE_FREE
from app.modules.billing_catalog.reference_normalize import normalize_payment_reference
from app.modules.billing_catalog.service import ensure_freemium_plans


@pytest.mark.asyncio
async def test_normalize_payment_reference_strips_inner_space_and_zwsp():
    assert normalize_payment_reference("TXN 123") == "txn123"
    assert normalize_payment_reference("TXN\u200b123") == "txn123"
    assert normalize_payment_reference("  TXN123  ") == "txn123"
    assert normalize_payment_reference("   ") is None


@pytest.mark.asyncio
async def test_ensure_freemium_plans_idempotent():
    async with AsyncSessionLocal() as db:
        first = await ensure_freemium_plans(db)
        await db.commit()
        codes = {p.code for p in first}
        assert PLAN_CODE_FREE in codes
        assert PLAN_CODE_FACTORY_OPS in codes
        second = await ensure_freemium_plans(db)
        await db.commit()
        assert {p.code for p in second} == codes
        free = (await db.execute(select(PlatformPlan).where(PlatformPlan.code == PLAN_CODE_FREE))).scalar_one()
        assert free.published_version_id is not None
        assert free.max_users == 3


@pytest.mark.asyncio
async def test_public_plans_no_store_and_seed_when_enabled(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "freemium_catalog_enabled", True)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/api/v1/public/plans")
    assert resp.status_code == 200
    assert resp.headers.get("cache-control", "").lower().startswith("private")
    body = resp.json()
    assert "catalog_version" in body
    assert "plans" in body
    codes = {p["code"] for p in body["plans"]}
    assert PLAN_CODE_FREE in codes
    # Never leak Lemon variant IDs.
    raw = resp.text.lower()
    assert "lemonsqueezy" not in raw
    assert "variant" not in raw


@pytest.mark.asyncio
async def test_free_buying_house_signup_when_freemium_on(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "freemium_catalog_enabled", True)
    monkeypatch.setattr(settings, "public_tenant_signup_enabled", True)
    monkeypatch.setattr(settings, "tenant_signup_rate_limit_per_hour", 0)
    tenant_id: int | None = None
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/tenants",
                json={
                    "name": "Free BH Test Co",
                    "tenant_type": "buying_house",
                    "country_code": "BD",
                },
            )
        assert resp.status_code == 201, resp.text
        data = resp.json()
        tenant_id = int(data["id"])
        assert data["is_active"] is True
        assert data["bootstrap_token"]
        assert data.get("activation_status") is None

        async with AsyncSessionLocal() as db:
            tenant = await db.get(Tenant, tenant_id)
            assert tenant is not None
            assert tenant.feature_flags.get("commercial_freemium_v1") is True
            assert tenant.feature_flags.get("trade_enabled") is False
            sub = (
                await db.execute(select(TenantSubscription).where(TenantSubscription.tenant_id == tenant.id))
            ).scalar_one()
            assert sub.status == "active"
            plan = await db.get(PlatformPlan, sub.plan_id)
            assert plan is not None
            assert plan.code == PLAN_CODE_FREE
    finally:
        if tenant_id is not None:
            async with AsyncSessionLocal() as db:
                t = await db.get(Tenant, tenant_id)
                if t is not None:
                    t.deleted_at = __import__("datetime").datetime.utcnow()
                    await db.commit()


@pytest.mark.asyncio
async def test_factory_signup_pending_activation(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "freemium_catalog_enabled", True)
    monkeypatch.setattr(settings, "public_tenant_signup_enabled", True)
    monkeypatch.setattr(settings, "tenant_signup_rate_limit_per_hour", 0)
    tenant_id: int | None = None
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/v1/tenants",
                json={
                    "name": "Pending Factory Co",
                    "tenant_type": "manufacturer",
                    "country_code": "BD",
                    "factory_profile": "sweater",
                },
            )
        assert resp.status_code == 201, resp.text
        data = resp.json()
        tenant_id = int(data["id"])
        assert data["is_active"] is False
        assert data["activation_status"] == "pending_activation"
        assert data["bootstrap_token"]

        async with AsyncSessionLocal() as db:
            tenant = await db.get(Tenant, tenant_id)
            assert tenant is not None
            assert tenant.is_active is False
            sub = (
                await db.execute(select(TenantSubscription).where(TenantSubscription.tenant_id == tenant.id))
            ).scalar_one()
            assert sub.status == "pending_activation"

        # Login must fail until activated.
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            reg = await client.post(
                "/api/v1/auth/register",
                json={
                    "tenant_id": data["id"],
                    "email": "founder@example.com",
                    "password": "TestPass123!",
                    "first_name": "Founder",
                    "accepted_legal_terms": True,
                    "bootstrap_key": data["bootstrap_token"],
                },
            )
            assert reg.status_code == 201, reg.text
            login = await client.post(
                "/api/v1/auth/login",
                json={
                    "company_code": data["company_code"],
                    "username": "founder@example.com",
                    "password": "TestPass123!",
                },
            )
            assert login.status_code in {401, 403, 404}
    finally:
        if tenant_id is not None:
            async with AsyncSessionLocal() as db:
                t = await db.get(Tenant, tenant_id)
                if t is not None:
                    t.deleted_at = __import__("datetime").datetime.utcnow()
                    await db.commit()

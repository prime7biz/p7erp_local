"""Milestone 2: legal packs map country -> pack, only lawyer_approved packs apply to public signup.

Run:
    docker compose exec backend pytest tests/test_freemium_m2_legal_packs.py -q
"""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import update

from app.config import get_settings
from app.database import get_db
from app.main import app
from app.models import LegalPackApproval, Tenant
from app.modules.billing_catalog.legal_packs import country_to_pack_region, resolve_legal_pack


@pytest.fixture
def client_db(db_session_integration):
    async def override_db():
        yield db_session_integration

    app.dependency_overrides[get_db] = override_db
    try:
        yield db_session_integration
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_country_to_region_map():
    assert country_to_pack_region("BD") == "bangladesh"
    assert country_to_pack_region("in") == "india"
    assert country_to_pack_region("DE") == "eu"
    assert country_to_pack_region("NO") == "eu"  # EEA
    assert country_to_pack_region("US") == "usa"
    assert country_to_pack_region("JP") == "other"
    assert country_to_pack_region(None) == "other"
    assert country_to_pack_region("") == "other"


@pytest.mark.asyncio
async def test_draft_country_pack_falls_back_to_other(client_db):
    db = client_db
    await db.execute(update(LegalPackApproval).where(LegalPackApproval.pack_region == "bangladesh").values(status="draft", signup_blocked=False))
    bd = await resolve_legal_pack(db, "BD")
    assert bd.country_region == "bangladesh"
    assert bd.pack_region == "other"  # draft is never used
    assert bd.country_pack_approved is False
    assert bd.signup_blocked is False
    india = await resolve_legal_pack(db, "IN")
    assert india.pack_region == "other"
    unknown = await resolve_legal_pack(db, "ZZ")
    assert unknown.pack_region == "other"
    assert unknown.signup_blocked is False


@pytest.mark.asyncio
async def test_lawyer_approved_country_pack_is_used(client_db):
    db = client_db
    await db.execute(update(LegalPackApproval).where(LegalPackApproval.pack_region == "bangladesh").values(status="lawyer_approved", signup_blocked=False))
    bd = await resolve_legal_pack(db, "BD")
    assert bd.pack_region == "bangladesh"
    assert bd.country_pack_approved is True


@pytest.mark.asyncio
async def test_blocked_pack_blocks_public_signup(client_db, monkeypatch):
    db = client_db
    await db.execute(update(LegalPackApproval).where(LegalPackApproval.pack_region == "india").values(signup_blocked=True))
    await db.commit()
    settings = get_settings()
    monkeypatch.setattr(settings, "freemium_catalog_enabled", True)
    monkeypatch.setattr(settings, "public_tenant_signup_enabled", True)
    monkeypatch.setattr(settings, "tenant_signup_rate_limit_per_hour", 0)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        resp = await ac.post("/api/v1/tenants", json={"name": "Blocked India Co", "tenant_type": "buying_house", "country_code": "IN"})
        assert resp.status_code == 403, resp.text
        assert resp.json()["detail"]["code"] == "SIGNUP_BLOCKED"
        status_resp = await ac.get("/api/v1/public/legal-packs/status", params={"country_code": "IN"})
        assert status_resp.status_code == 200
        assert status_resp.json()["signup_blocked"] is True


@pytest.mark.asyncio
async def test_signup_stores_pack_and_terms_required(client_db, monkeypatch):
    db = client_db
    await db.execute(update(LegalPackApproval).where(LegalPackApproval.pack_region == "bangladesh").values(status="draft", signup_blocked=False))
    await db.commit()
    settings = get_settings()
    monkeypatch.setattr(settings, "freemium_catalog_enabled", True)
    monkeypatch.setattr(settings, "public_tenant_signup_enabled", True)
    monkeypatch.setattr(settings, "tenant_signup_rate_limit_per_hour", 0)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        resp = await ac.post("/api/v1/tenants", json={"name": "Pack Test BH", "tenant_type": "buying_house", "country_code": "BD"})
        assert resp.status_code == 201, resp.text
        data = resp.json()
        tenant = await db.get(Tenant, int(data["id"]))
        assert tenant.legal_pack_region == "other"  # BD pack is still draft
        assert tenant.legal_country_code == "BD"

        no_terms = await ac.post(
            "/api/v1/auth/register",
            json={
                "tenant_id": tenant.id,
                "email": "owner-m2pack@example.com",
                "password": "StrongPass123!",
                "bootstrap_key": data["bootstrap_token"],
                "accepted_legal_terms": False,
            },
        )
        assert no_terms.status_code == 400  # Terms required

        ok = await ac.post(
            "/api/v1/auth/register",
            json={
                "tenant_id": tenant.id,
                "email": "owner-m2pack@example.com",
                "password": "StrongPass123!",
                "bootstrap_key": data["bootstrap_token"],
                "accepted_legal_terms": True,
            },
        )
        assert ok.status_code == 201, ok.text
        await db.refresh(tenant)
        assert tenant.legal_acceptance_version
        assert tenant.legal_accepted_at is not None
        assert tenant.legal_pack_region == "other"

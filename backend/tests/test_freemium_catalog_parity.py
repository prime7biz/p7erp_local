"""Milestone 1 Phase 5: catalog snapshot ↔ frontend CATALOG_VERSION + public geo safety."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import get_settings
from app.main import app
from app.modules.billing_catalog.constants import (
    PLAN_CODE_BH_BUSINESS,
    PLAN_CODE_BH_PRO,
    PLAN_CODE_FACTORY_OPS,
    PLAN_CODE_FREE,
    load_published_catalog_snapshot,
    snapshot_catalog_version,
)


def test_snapshot_catalog_version_matches_frontend_constant():
    """Keep in sync with frontend/src/data/marketing/pricingPlans.ts CATALOG_VERSION."""
    snap_ver = snapshot_catalog_version()
    assert snap_ver == "freemium-v1-2026-12-03"
    # Prefer live frontend file when present (host / monorepo); Docker backend image may omit it.
    frontend = Path(__file__).resolve().parents[2] / "frontend" / "src" / "data" / "marketing" / "pricingPlans.ts"
    if frontend.is_file():
        text = frontend.read_text(encoding="utf-8")
        m = re.search(r'export const CATALOG_VERSION = "([^"]+)"', text)
        assert m, "CATALOG_VERSION missing in pricingPlans.ts"
        assert m.group(1) == snap_ver


def test_snapshot_has_four_freemium_plan_codes():
    snap = load_published_catalog_snapshot()
    codes = {p.get("code") for p in snap.get("plans") or []}
    assert {
        PLAN_CODE_FREE,
        PLAN_CODE_BH_BUSINESS,
        PLAN_CODE_BH_PRO,
        PLAN_CODE_FACTORY_OPS,
    }.issubset(codes)


@pytest.mark.asyncio
async def test_public_plans_rejects_direct_country_spoof_when_proxy_untrusted(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "freemium_catalog_enabled", True)
    monkeypatch.setattr(settings, "trusted_geo_proxy_cidrs", "")  # fail-closed
    monkeypatch.setattr(settings, "public_pricing_default_country", "BD")

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get(
            "/api/v1/public/plans",
            headers={
                "X-P7-Client-Country": "US",
                "CF-IPCountry": "US",
            },
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    # Untrusted header ignored → default BD / BDT
    assert body["country_code"] == "BD"
    assert body["display_currency"] == "BDT"
    assert resp.headers.get("cache-control", "").lower().startswith("private")
    raw = resp.text.lower()
    assert "lemonsqueezy" not in raw
    assert "variant" not in raw


@pytest.mark.asyncio
async def test_public_plans_no_draft_fields(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "freemium_catalog_enabled", True)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/api/v1/public/plans")
    assert resp.status_code == 200
    data = resp.json()
    for plan in data["plans"]:
        assert "lemonsqueezy" not in json.dumps(plan).lower()
        assert "status" not in plan
        assert "published_at" not in plan

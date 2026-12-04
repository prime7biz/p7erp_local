"""OpenRouter-aware readiness for weekly reports / planning (not Gemini-only)."""

from __future__ import annotations

import pytest

from app.config import get_settings
from app.modules.ai_tool.weekly_report_service import get_weekly_report_status, upsert_weekly_report
from app.modules.production.gemini_planning_service import get_ai_status
from tests.go_live_fixtures import create_admin_tenant_with_user


@pytest.mark.asyncio
async def test_weekly_status_true_when_openrouter_only(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, _, _ = await create_admin_tenant_with_user(db)
    s = get_settings()
    monkeypatch.setattr(s, "openrouter_enabled", True)
    monkeypatch.setattr(s, "openrouter_api_key", "sk-test")
    monkeypatch.setattr(s, "openrouter_model", "google/gemini-3.8-flash")
    monkeypatch.setattr(s, "openrouter_tenant_text_enabled", True)
    monkeypatch.setattr(s, "gemini_enabled", False)
    monkeypatch.setattr(s, "gemini_api_key", "")
    st = await get_weekly_report_status(db, tenant.id)
    assert st["gemini_configured"] is True


@pytest.mark.asyncio
async def test_weekly_generate_skips_when_no_provider(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, _, _ = await create_admin_tenant_with_user(db)
    s = get_settings()
    monkeypatch.setattr(s, "openrouter_enabled", False)
    monkeypatch.setattr(s, "openrouter_api_key", "")
    monkeypatch.setattr(s, "openrouter_tenant_text_enabled", False)
    monkeypatch.setattr(s, "gemini_enabled", False)
    monkeypatch.setattr(s, "gemini_api_key", "")
    row, status = await upsert_weekly_report(db, tenant.id, force=False)
    assert row is None
    assert status == "skipped_no_gemini"


def test_planning_ai_status_openrouter_only(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "openrouter_enabled", True)
    monkeypatch.setattr(s, "openrouter_api_key", "sk-test")
    monkeypatch.setattr(s, "openrouter_model", "google/gemini-3.8-flash")
    monkeypatch.setattr(s, "openrouter_tenant_text_enabled", True)
    monkeypatch.setattr(s, "gemini_enabled", False)
    monkeypatch.setattr(s, "gemini_api_key", "")
    st = get_ai_status(tenant_id=1, tenant_ai_config=None)
    assert st["enabled"] is True
    assert st["has_api_key"] is True
    assert st["reason"] == "ok"
    assert "gemini-3.8-flash" in (st["model"] or "")

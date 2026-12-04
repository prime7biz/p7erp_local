"""Enterprise AI Phase 1 — Instant Answer Box + Metric Registry + wrapped KPI tools.

Run:
docker compose exec backend pytest -q tests/test_ai_instant_answer.py
"""

from __future__ import annotations

import pytest

from app.modules.ai_tool.agent.catalog import AGENT_TOOLS
from app.modules.ai_tool.semantic.metric_registry import match_metric
from tests.go_live_fixtures import create_admin_tenant_with_user
from tests.test_ai_agent_mode import _ask, agent_env  # noqa: F401


def test_match_metric_picks_longest_alias():
    m = match_metric("What is our stock valuation today?")
    assert m is not None
    assert m.metric_id == "stock_valuation"
    m2 = match_metric("বাকি টাকা কত")
    assert m2 is not None
    assert m2.metric_id == "ar_ap_due"
    assert match_metric("why are orders late versus last month") is None
    assert match_metric("hi") is None


def test_catalog_includes_kpi_tools():
    for name in ("get_stock_valuation", "get_ar_ap_due", "get_salary_cost", "get_mfg_capacity"):
        assert name in AGENT_TOOLS
        assert AGENT_TOOLS[name].parameters.get("additionalProperties") is False


@pytest.mark.asyncio
async def test_instant_answer_open_orders_zero_tokens(db_session_integration, agent_env, monkeypatch):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {**(tenant.feature_flags or {}), "ai_instant_answer_v1": True}
    await db.flush()

    # Instant path must not call the agent model or legacy compose.
    called = {"agent": 0}

    async def _no_agent(*_a, **_k):
        called["agent"] += 1
        return None

    monkeypatch.setattr("app.modules.ai_tool.service.run_agent", _no_agent)
    resp = await _ask(db, tenant, user, "How many open orders do we have?")
    assert called["agent"] == 0
    assert resp.assistant_message.content_json["mode"] == "instant_metric"
    assert resp.assistant_message.content_json["metric"]["metric_id"] == "open_orders"
    assert isinstance(resp.assistant_message.content_json.get("ui_blocks"), list)
    assert resp.assistant_message.content_json["ui_blocks"]
    assert "open sales order" in (resp.assistant_message.content or "").lower() or "open" in (
        resp.assistant_message.content or ""
    ).lower()


@pytest.mark.asyncio
async def test_instant_answer_off_by_default(db_session_integration, agent_env, monkeypatch):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    # Flag absent / false → fall through (legacy path in agent_env returns LEGACY_TEXT).
    from tests.test_ai_agent_mode import LEGACY_TEXT

    monkeypatch.setattr(
        "app.modules.ai_tool.agent.loop.agent_mode_ready",
        lambda _t: False,
    )
    resp = await _ask(db, tenant, user, "How many open orders do we have?")
    assert resp.assistant_message.content == LEGACY_TEXT
    meta = resp.assistant_message.content_json or {}
    assert meta.get("mode") != "instant_metric"


@pytest.mark.asyncio
async def test_instant_salary_blocked_without_payroll_permission(db_session_integration, agent_env, monkeypatch):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {**(tenant.feature_flags or {}), "ai_instant_answer_v1": True}
    await db.flush()

    async def _deny_payroll(ctx, tool_name, gate):
        if tool_name == "get_salary_cost" or getattr(gate, "permission_key", "") == "ai.tools.payroll.read":
            return False, "No payroll AI permission."
        return True, None

    monkeypatch.setattr("app.modules.ai_tool.semantic.instant_box.check_gate", _deny_payroll)
    resp = await _ask(db, tenant, user, "What is the salary cost this month?")
    assert resp.assistant_message.content_json["mode"] == "instant_metric"
    assert resp.blocked is True or resp.assistant_message.content_json.get("blocked") is True
    assert "not available" in (resp.assistant_message.content or "").lower() or "permission" in (
        resp.assistant_message.content or ""
    ).lower()

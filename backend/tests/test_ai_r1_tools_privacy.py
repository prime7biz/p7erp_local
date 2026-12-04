"""Enterprise AI R1-3 / R1-4 / R1-6 focused tests.

Run:
docker compose exec backend pytest -q tests/test_ai_r1_tools_privacy.py
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.config import get_settings
from app.models import Budget
from app.modules.ai_tool.agent import erp_metric_tools as tools_mod
from app.modules.ai_tool.agent.catalog import (
    AGENT_TOOLS,
    GATE_FINANCE,
    GATE_INVENTORY,
    GATE_ORDERS,
    AgentContext,
)
from app.modules.ai_tool.agent.loop import _notify_tool_progress
from app.modules.ai_tool.llm_provider.openrouter_client import apply_privacy_preferences
from app.modules.ai_tool.schemas import AiToolInvocationResult
from app.modules.ai_tool.semantic.metric_registry import METRIC_REGISTRY
from app.modules.ai_tool.usage_class import (
    BILLABLE,
    NON_BILLABLE,
    classify_ai_usage,
    usage_feature_label,
)
from tests.go_live_fixtures import create_admin_tenant_with_user

R1_TOOLS = {
    "get_budget_vs_actual": GATE_FINANCE,
    "get_cash_runway": GATE_FINANCE,
    "get_finance_health_score": GATE_FINANCE,
    "get_stock_availability": GATE_INVENTORY,
    "get_order_tna_heatmap": GATE_ORDERS,
}


# ---- R1-3 catalog + registry -------------------------------------------------------------------------------------
def test_r1_tools_registered_with_existing_gates_and_metrics():
    metric_tools = {m.tool_name: m for m in METRIC_REGISTRY}
    for name, gate in R1_TOOLS.items():
        assert name in AGENT_TOOLS
        assert AGENT_TOOLS[name].gate is gate  # same permission gate as the related existing tools
        assert AGENT_TOOLS[name].parameters.get("additionalProperties") is False
        assert name in metric_tools


def _fake_ctx(db=None):
    tenant = SimpleNamespace(id=7, base_currency="BDT", feature_flags={})
    return SimpleNamespace(db=db, tenant=tenant, user=None)


@pytest.mark.asyncio
async def test_cash_runway_wrapper_uses_service_and_tenant_id(monkeypatch):
    seen = {}

    async def _fake(db, tenant_id):
        seen["tenant_id"] = tenant_id
        return {"current_cash": 1000, "net_monthly": -100, "runway_months": 10, "runway_label": "10 months", "narrative": "n"}

    monkeypatch.setattr("app.modules.finance.enhanced_cash_flow_service.cash_runway", _fake)
    out = await tools_mod.compute_cash_runway(_fake_ctx())
    assert seen["tenant_id"] == 7
    assert out["data"]["runway_months"] == 10
    assert out["data"]["current_cash"] == "1000.0000"  # money is a decimal string


@pytest.mark.asyncio
async def test_health_score_wrapper_uses_service_and_tenant_id(monkeypatch):
    seen = {}

    async def _fake(db, *, tenant_id):
        seen["tenant_id"] = tenant_id
        return {"score": 71.5, "sub_scores": [{"label": "A", "value": 80, "weight": 0.5}]}

    monkeypatch.setattr("app.modules.finance.health_score_service.build_health_score", _fake)
    out = await tools_mod.compute_finance_health(_fake_ctx())
    assert seen["tenant_id"] == 7
    assert out["kpis"][0]["value"] == "71.5"


@pytest.mark.asyncio
async def test_tna_heatmap_blocked_when_flag_off():
    out = await tools_mod.compute_order_tna_heatmap(_fake_ctx())
    assert out["blocked"] is True
    assert out["data"]["enabled"] is False


@pytest.mark.asyncio
async def test_budget_wrapper_is_tenant_scoped(db_session_integration):
    db = db_session_integration
    tenant_a, user_a, _ = await create_admin_tenant_with_user(db)
    tenant_b, _user_b, _ = await create_admin_tenant_with_user(db)
    db.add(Budget(tenant_id=tenant_b.id, budget_name="Other tenant budget", fiscal_year="2026-27", status="FINAL"))
    await db.flush()

    ctx_a = AgentContext(db=db, tenant=tenant_a, user=user_a, session_id=1, message_id=None, request_id="r1")
    out = await tools_mod.compute_budget_vs_actual(ctx_a)
    # Tenant A has no budget: tenant B's budget must be invisible.
    assert out["blocked"] is True
    assert out["data"] == {"has_budget": False}
    assert "Other tenant" not in out["summary"]


@pytest.mark.asyncio
async def test_stock_availability_no_match_is_blocked(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    ctx = AgentContext(db=db, tenant=tenant, user=user, session_id=1, message_id=None, request_id="r2")
    out = await tools_mod.compute_stock_availability(ctx, "no-such-item-100%_")
    assert out["blocked"] is True
    assert out["data"]["items_checked"] == 0


@pytest.mark.asyncio
async def test_r1_finance_tools_blocked_when_finance_gate_denies(db_session_integration, monkeypatch):
    from app.modules.ai_tool.agent.loop import execute_tool_call

    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    from app.modules.ai_tool import service as ai_service

    session = await ai_service.create_session(db, tenant=tenant, user=user, title="r1-gate-deny")
    ctx = AgentContext(db=db, tenant=tenant, user=user, session_id=session.id, message_id=None, request_id="gate-deny")

    async def _deny_finance(c, tool_name, gate):
        if gate is GATE_FINANCE or gate.module == "finance":
            return False, "No finance AI permission."
        return True, None

    monkeypatch.setattr("app.modules.ai_tool.agent.loop.check_gate", _deny_finance)
    for name in ("get_budget_vs_actual", "get_cash_runway", "get_finance_health_score"):
        result, _ = await execute_tool_call(ctx, name, {}, timeout=5.0)
        assert result.status == "BLOCKED", (name, result.status, result.reason_code, result.summary)
        assert result.reason_code == "POLICY_DENIED"


@pytest.mark.asyncio
async def test_r1_inventory_tool_blocked_when_inventory_gate_denies(db_session_integration, monkeypatch):
    from app.modules.ai_tool.agent.loop import execute_tool_call
    from app.modules.ai_tool import service as ai_service

    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    session = await ai_service.create_session(db, tenant=tenant, user=user, title="r1-inv-deny")
    ctx = AgentContext(db=db, tenant=tenant, user=user, session_id=session.id, message_id=None, request_id="inv-deny")

    async def _deny_inventory(c, tool_name, gate):
        if gate is GATE_INVENTORY or gate.module == "inventory":
            return False, "No inventory AI permission."
        return True, None

    monkeypatch.setattr("app.modules.ai_tool.agent.loop.check_gate", _deny_inventory)
    result, _ = await execute_tool_call(ctx, "get_stock_availability", {"query": "fabric"}, timeout=5.0)
    assert result.status == "BLOCKED"
    assert result.reason_code == "POLICY_DENIED"


@pytest.mark.asyncio
async def test_stock_availability_ignores_other_tenant_items(db_session_integration):
    from app.models.costing import Item, ItemCategory, ItemUnit

    db = db_session_integration
    tenant_a, user_a, _ = await create_admin_tenant_with_user(db)
    tenant_b, _user_b, _ = await create_admin_tenant_with_user(db)
    cat = ItemCategory(tenant_id=tenant_b.id, category_code="R1OC", name="Other cat")
    unit = ItemUnit(tenant_id=tenant_b.id, unit_code="R1OU", name="Kg")
    db.add_all([cat, unit])
    await db.flush()
    db.add(
        Item(
            tenant_id=tenant_b.id,
            item_code="R1-OTHER-STOCK",
            name="Secret Other Tenant Fabric",
            category_id=cat.id,
            unit_id=unit.id,
            is_active=True,
        )
    )
    await db.flush()
    ctx_a = AgentContext(db=db, tenant=tenant_a, user=user_a, session_id=1, message_id=None, request_id="stock-x")
    out = await tools_mod.compute_stock_availability(ctx_a, "Secret Other Tenant Fabric")
    assert out["blocked"] is True
    assert "Secret Other" not in out["summary"]
    assert out["data"].get("items_checked", 0) == 0


def test_payroll_ai_permission_is_in_settings_registry():
    from app.common.permissions import PERMISSION_AI_TOOLS_PAYROLL_READ
    from app.common import permissions as perms

    registry_blobs = []
    for attr in dir(perms):
        val = getattr(perms, attr)
        if isinstance(val, list) and val and isinstance(val[0], dict) and "key" in val[0]:
            registry_blobs.extend(val)
    all_keys = {row["key"] for row in registry_blobs}
    assert PERMISSION_AI_TOOLS_PAYROLL_READ in all_keys
    assert "ai.tools.finance.read" in all_keys
    assert "ai.tools.hr.read" in all_keys


# ---- R1-4 progress callback --------------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_tool_progress_reports_only_successful_tools_and_swallows_errors():
    calls: list[tuple[str, str]] = []

    async def _cb(name: str, summary: str) -> None:
        calls.append((name, summary))
        if name == "boom":
            raise RuntimeError("callback failed")

    ok = AiToolInvocationResult(tool_name="get_cash_runway", status="SUCCESS", summary="Cash runway: 10\nmonths", source_area="finance")
    failed = AiToolInvocationResult(tool_name="x", status="FAILED", summary="no", source_area="finance")
    boom = AiToolInvocationResult(tool_name="boom", status="SUCCESS", summary="s", source_area="finance")
    await _notify_tool_progress(_cb, [ok, failed, boom])
    assert calls == [("get_cash_runway", "Cash runway: 10 months"), ("boom", "s")]
    await _notify_tool_progress(None, [ok])  # no callback: no error


# ---- R1-6 privacy + usage classes ---------------------------------------------------------------------------------
def test_privacy_body_key_is_added_and_keeps_existing_provider_prefs():
    body = apply_privacy_preferences({"model": "m"})
    assert body["provider"] == {"data_collection": "deny"}
    body2 = apply_privacy_preferences({"provider": {"order": ["a"]}})
    assert body2["provider"] == {"order": ["a"], "data_collection": "deny"}


def test_privacy_body_key_can_be_switched_off(monkeypatch):
    monkeypatch.setattr(get_settings(), "openrouter_data_collection_deny", False)
    assert "provider" not in apply_privacy_preferences({"model": "m"})


def test_classify_ai_usage_and_feature_label():
    assert classify_ai_usage("ai_agent", failed=False) == BILLABLE
    assert classify_ai_usage("ai_agent", failed=True) == NON_BILLABLE
    assert classify_ai_usage("non_billable:ai_agent", failed=False) == NON_BILLABLE
    assert usage_feature_label("ai_agent", failed=True) == "non_billable:ai_agent"
    assert usage_feature_label("non_billable:ai_agent", failed=True) == "non_billable:ai_agent"
    assert usage_feature_label("ai_agent", failed=False) == "ai_agent"
    assert len(usage_feature_label("x" * 100, failed=True)) <= 64

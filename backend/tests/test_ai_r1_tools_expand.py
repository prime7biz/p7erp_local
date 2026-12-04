"""Enterprise AI R1-3 completion: the 22 extra thin read-only wrappers.

Run:
docker compose exec backend pytest -q tests/test_ai_r1_tools_expand.py
"""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.modules.ai_tool.agent import erp_metric_tools as tools_mod
from app.modules.ai_tool.agent.catalog import (
    AGENT_TOOLS,
    GATE_FINANCE,
    GATE_HR,
    GATE_INVENTORY,
    GATE_MFG_PRED,
    GATE_ORDERS,
    GATE_PRODUCTION,
)
from app.modules.ai_tool.agent.tool_selection import DOMAIN_PACKS
from app.modules.ai_tool.semantic.metric_registry import METRIC_REGISTRY

EXPANDED = {
    "get_party_aging": GATE_FINANCE,
    "get_overdue_amounts": GATE_FINANCE,
    "get_lc_exposure": GATE_FINANCE,
    "get_period_close_readiness": GATE_FINANCE,
    "get_entity_profit": GATE_FINANCE,
    "get_abc_analysis": GATE_INVENTORY,
    "get_low_stock": GATE_INVENTORY,
    "get_style_control": GATE_INVENTORY,
    "get_budget_watchlist": GATE_INVENTORY,
    "get_material_variance": GATE_INVENTORY,
    "get_customer_360": GATE_ORDERS,
    "get_merch_control_tower": GATE_ORDERS,
    "get_costing_variance": GATE_ORDERS,
    "get_pi_outstanding": GATE_ORDERS,
    "get_ci_outstanding": GATE_ORDERS,
    "get_line_loading": GATE_MFG_PRED,
    "get_order_readiness": GATE_MFG_PRED,
    "get_empirical_efficiency": GATE_MFG_PRED,
    "get_mfg_anomalies": GATE_MFG_PRED,
    "get_crew_gap_ot": GATE_PRODUCTION,
    "get_daily_attendance_manpower": GATE_HR,
    "get_smv_ratios": GATE_HR,
}


def _ctx(flags=None, user=None, db=None):
    tenant = SimpleNamespace(id=7, base_currency="BDT", feature_flags=flags or {})
    return SimpleNamespace(db=db, tenant=tenant, user=user)


def test_expanded_tools_registered_with_gates_schemas_metrics_and_packs():
    metric_tools = {m.tool_name for m in METRIC_REGISTRY}
    in_packs = set().union(*DOMAIN_PACKS.values())
    for name, gate in EXPANDED.items():
        assert name in AGENT_TOOLS, name
        assert AGENT_TOOLS[name].gate is gate, name
        assert AGENT_TOOLS[name].parameters.get("additionalProperties") is False, name
        assert name in metric_tools, name
        assert name in in_packs, name


def test_expanded_metric_ids_are_unique():
    ids = [m.metric_id for m in METRIC_REGISTRY]
    assert len(ids) == len(set(ids))


def test_jsonable_turns_money_into_decimal_strings():
    out = tools_mod._jsonable({"a": Decimal("1.5"), "b": [Decimal("2")]})
    assert out == {"a": "1.5000", "b": ["2.0000"]}


# ---- fail-closed: missing ids -----------------------------------------------------------------------------------
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fn",
    [
        tools_mod.compute_period_close_readiness,
        tools_mod.compute_style_control,
        tools_mod.compute_material_variance,
        tools_mod.compute_customer_360,
        tools_mod.compute_costing_variance,
        tools_mod.compute_pi_outstanding,
        tools_mod.compute_ci_outstanding,
        tools_mod.compute_order_readiness,
    ],
)
async def test_id_required_tools_are_blocked_without_id(fn):
    # Flags that matter are on, so the block must come from the missing id (no DB is touched before it).
    ctx = _ctx(
        flags={"material_control_hub_v1": True, "manufacturing_intelligence_v1": True},
        user=SimpleNamespace(tenant_id=7),
    )
    out = await fn(ctx)
    assert out["blocked"] is True
    assert "id" in out["summary"].lower() or "which" in out["summary"].lower()


@pytest.mark.asyncio
async def test_costing_variance_blocked_without_id():
    out = await tools_mod.compute_costing_variance(_ctx(), None)
    assert out["blocked"] is True


@pytest.mark.asyncio
async def test_entity_profit_blocked_without_kind_or_id():
    out = await tools_mod.compute_entity_profit(_ctx(), kind="order")
    assert out["blocked"] is True
    out = await tools_mod.compute_entity_profit(_ctx(), kind="nonsense", entity_id=3)
    assert out["blocked"] is True


@pytest.mark.asyncio
async def test_entity_profit_blocked_when_control_tower_flag_off():
    out = await tools_mod.compute_entity_profit(_ctx(), kind="order", entity_id=3)
    assert out["blocked"] is True
    assert out["data"]["enabled"] is False


# ---- fail-closed: flags -----------------------------------------------------------------------------------------
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fn",
    [
        tools_mod.compute_budget_watchlist,
        tools_mod.compute_line_loading,
        tools_mod.compute_empirical_efficiency,
        tools_mod.compute_mfg_anomalies,
        tools_mod.compute_crew_gap_ot,
        tools_mod.compute_daily_attendance_manpower,
        tools_mod.compute_smv_ratios,
    ],
)
async def test_flag_gated_tools_are_blocked_when_flag_off(fn):
    out = await fn(_ctx())
    assert out["blocked"] is True
    assert out["data"]["enabled"] is False


@pytest.mark.asyncio
async def test_order_readiness_blocked_when_mfg_intelligence_off():
    out = await tools_mod.compute_order_readiness(_ctx(), 5)
    assert out["blocked"] is True


@pytest.mark.asyncio
async def test_style_control_blocked_when_hub_flag_off():
    out = await tools_mod.compute_style_control(_ctx(), 5)
    assert out["blocked"] is True
    assert out["data"]["enabled"] is False


# ---- wrappers use ctx.tenant.id and return decimal strings -------------------------------------------------------
@pytest.mark.asyncio
async def test_party_aging_uses_tenant_id_and_money_strings(monkeypatch):
    seen = {}

    async def _fake(db, tenant_id, party_ledger_id=None, as_of_date=None, party_type=None):
        seen["tenant_id"] = tenant_id
        return {
            "as_of_date": "2026-12-01",
            "parties": [{"party_name": "ACME", "party_type": "CUSTOMER", "total_overdue": "50.0000", "days_91_plus": "5"}],
            "grand_total": {"not_due": "1", "days_1_30": "2", "days_31_60": "0", "days_61_90": "0", "days_91_plus": "5", "total_overdue": "50"},
        }

    monkeypatch.setattr("app.modules.finance.party_ledger_service.get_party_aging_report", _fake)
    out = await tools_mod.compute_party_aging(_ctx())
    assert seen["tenant_id"] == 7
    assert out["data"]["grand_total"]["total_overdue"] == "50.0000"
    assert out["rows"][0]["party"] == "ACME"


@pytest.mark.asyncio
async def test_low_stock_uses_tenant_id(monkeypatch):
    seen = {}

    async def _fake(db, tenant_id):
        seen["tenant_id"] = tenant_id
        return [{"item_id": 1, "item_code": "A", "name": "Zip", "current_stock": "1.0000", "reorder_level": "5.0000"}]

    monkeypatch.setattr("app.modules.inventory.stock_batch_service.get_low_stock_items", _fake)
    out = await tools_mod.compute_low_stock(_ctx())
    assert seen["tenant_id"] == 7
    assert out["data"]["low_stock_items"] == 1


@pytest.mark.asyncio
async def test_merch_control_tower_uses_tenant_id(monkeypatch):
    seen = {}

    async def _fake(db, *, tenant_id):
        seen["tenant_id"] = tenant_id
        return {"orders_with_drift": 2, "pending_change_requests": 1, "planning_risk": 0}

    monkeypatch.setattr("app.modules.merch.merch_control_tower_service.build_merch_control_tower_summary", _fake)
    out = await tools_mod.compute_merch_control_tower(_ctx())
    assert seen["tenant_id"] == 7
    assert out["data"]["orders_with_drift"] == 2

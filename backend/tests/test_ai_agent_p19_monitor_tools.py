"""P1-9 chat tools for the order-risk score and BTB cash coverage monitors (read-only, flag-gated).

The services are replaced with small fakes, so no database is needed. Covered: flag off, flag on, the
permission-blocked path, that the tools are gated and that the output carries no cash amounts.
"""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest
from app.modules.ai_tool.agent import catalog
from app.modules.ai_tool.agent.catalog import AgentContext
from app.modules.mfg_intelligence import finance_gate

ORDER_RISK_KEY = "order_risk_score_enabled"
BTB_FLAGS = {
    "btb_cash_coverage_v1": True,
    "manufacturing_intelligence_v1": True,
}


def _ctx(flags: dict) -> AgentContext:
    tenant = SimpleNamespace(id=1, feature_flags=flags)
    return AgentContext(
        db=None,  # type: ignore[arg-type]  # the flag-off and fake-service paths never touch the session
        tenant=tenant,  # type: ignore[arg-type]
        user=SimpleNamespace(id=7),  # type: ignore[arg-type]
        session_id=0,
        message_id=None,
        request_id="test",
    )


def test_both_tools_are_registered_with_the_expected_gates():
    assert catalog.AGENT_TOOLS["get_order_risk"].gate is catalog.GATE_ORDERS
    assert catalog.AGENT_TOOLS["get_btb_cash_coverage"].gate is catalog.GATE_FINANCE


@pytest.mark.asyncio
async def test_order_risk_is_off_without_its_flag():
    out = await catalog._order_risk(_ctx({}), {})
    assert out["data"] == {"enabled": False}
    assert "order_risk_score_enabled" in out["summary"]


@pytest.mark.asyncio
async def test_order_risk_lists_top_orders_when_flag_on(monkeypatch):
    from app.modules.merch import order_risk_service
    from app.modules.merch.routers import order_risk as router_mod

    async def fake_use_forecast(db, tenant, user):
        return False

    async def fake_list(db, *, tenant_id, limit, use_forecast=False):
        assert tenant_id == 1 and limit == 5 and use_forecast is False
        item = SimpleNamespace(
            order_id=11,
            order_code="ORD-11",
            buyer_name="Buyer A",
            delivery_date=date(2026, 12, 10),
            days_to_delivery=9,
            score=0.7234,
            band="high",
            reasons=["TNA overdue", "x" * 500],
        )
        return SimpleNamespace(items=[item])

    monkeypatch.setattr(router_mod, "_use_forecast", fake_use_forecast)
    monkeypatch.setattr(order_risk_service, "build_order_risk_list", fake_list)

    out = await catalog._order_risk(_ctx({ORDER_RISK_KEY: True}), {"limit": 5})
    assert out["data"]["enabled"] is True
    row = out["data"]["items"][0]
    assert row["order_code"] == "ORD-11"
    assert row["band"] == "HIGH" and row["score"] == 0.72
    assert row["delivery_date"] == "2026-12-10"
    assert all(len(r) <= 200 for r in row["reasons"])
    assert "ORD-11 (high, 0.72)" in out["summary"]


@pytest.mark.asyncio
async def test_order_risk_clamps_bad_limits(monkeypatch):
    from app.modules.merch import order_risk_service
    from app.modules.merch.routers import order_risk as router_mod

    seen: list[int] = []

    async def fake_use_forecast(db, tenant, user):
        return False

    async def fake_list(db, *, tenant_id, limit, use_forecast=False):
        seen.append(limit)
        return SimpleNamespace(items=[])

    monkeypatch.setattr(router_mod, "_use_forecast", fake_use_forecast)
    monkeypatch.setattr(order_risk_service, "build_order_risk_list", fake_list)
    flags = {ORDER_RISK_KEY: True}
    await catalog._order_risk(_ctx(flags), {"limit": "999"})
    await catalog._order_risk(_ctx(flags), {"limit": "abc"})
    await catalog._order_risk(_ctx(flags), {"limit": -4})
    assert seen == [20, 10, 1]


@pytest.mark.asyncio
async def test_btb_cash_coverage_is_off_unless_all_flags_are_on(monkeypatch):
    from app.modules.merch import alert_rules
    from app.modules.mfg_intelligence import flags as mfg_flags

    async def money_allowed(*args, **kwargs):
        return True

    async def must_not_run(db, tenant_id, config):
        raise AssertionError("the forecast must not run while the flags are off")

    monkeypatch.setattr(finance_gate, "may_view_mfg_finance", money_allowed)
    monkeypatch.setattr(alert_rules, "rule_btb_maturity_cash_shortfall", must_not_run)
    monkeypatch.setattr(mfg_flags, "financial_readiness_on", lambda tenant: True)

    # Each combination with one switch missing must stay off (the matrix behind AC3).
    for missing in BTB_FLAGS:
        flags = {k: v for k, v in BTB_FLAGS.items() if k != missing}
        out = await catalog._btb_cash_coverage(_ctx(flags), {})
        assert out["data"] == {"enabled": False}, missing
    out = await catalog._btb_cash_coverage(_ctx({"btb_cash_coverage_v1": True}), {})
    assert out["data"] == {"enabled": False}

    # Readiness (mfg_financial_readiness_v1) off also keeps it off.
    monkeypatch.setattr(mfg_flags, "financial_readiness_on", lambda tenant: False)
    out = await catalog._btb_cash_coverage(_ctx(BTB_FLAGS), {})
    assert out["data"] == {"enabled": False}


@pytest.mark.asyncio
async def test_btb_cash_coverage_reports_counts_and_dates_without_amounts(monkeypatch):
    from app.modules.merch import alert_rules
    from app.modules.mfg_intelligence import flags as mfg_flags

    async def money_allowed(*args, **kwargs):
        return True

    async def fake_rule(db, tenant_id, config):
        assert config is None
        return [
            {
                "severity": "high",
                "evidence_json": {
                    "facts": {
                        "reference": "BTB-2",
                        "due_date": "2027-01-20",
                        "date_confidence": "CONFIRMED",
                        "amount": "999999.99",
                    }
                },
            },
            {
                "severity": "medium",
                "evidence_json": {"facts": {"reference": "BTB-1", "due_date": "2027-01-05", "date_confidence": "ESTIMATED"}},
            },
        ]

    monkeypatch.setattr(finance_gate, "may_view_mfg_finance", money_allowed)
    monkeypatch.setattr(alert_rules, "rule_btb_maturity_cash_shortfall", fake_rule)
    monkeypatch.setattr(mfg_flags, "financial_readiness_on", lambda tenant: True)

    out = await catalog._btb_cash_coverage(_ctx(BTB_FLAGS), {})
    assert out["data"]["enabled"] is True
    assert out["data"]["count"] == 2
    assert [i["reference"] for i in out["data"]["items"]] == ["BTB-1", "BTB-2"]  # earliest due date first
    assert "2 BTB maturities" in out["summary"]
    assert "999999" not in str(out)  # amounts never leave this tool
    assert all("amount" not in i for i in out["data"]["items"])


@pytest.mark.asyncio
async def test_btb_cash_coverage_empty_result_is_honest_about_forecast_failures(monkeypatch):
    from app.modules.merch import alert_rules
    from app.modules.mfg_intelligence import flags as mfg_flags

    async def money_allowed(*args, **kwargs):
        return True

    async def no_rows(db, tenant_id, config):
        return []

    monkeypatch.setattr(finance_gate, "may_view_mfg_finance", money_allowed)
    monkeypatch.setattr(alert_rules, "rule_btb_maturity_cash_shortfall", no_rows)
    monkeypatch.setattr(mfg_flags, "financial_readiness_on", lambda tenant: True)

    out = await catalog._btb_cash_coverage(_ctx(BTB_FLAGS), {})
    assert out["data"]["count"] == 0
    assert "could not run" in out["summary"]


@pytest.mark.asyncio
async def test_btb_cash_coverage_is_blocked_without_the_strict_money_gate(monkeypatch):
    from app.modules.mfg_intelligence import flags as mfg_flags

    async def money_denied(*args, **kwargs):
        return False

    async def must_not_run(db, tenant_id, config):
        raise AssertionError("the forecast must not run for a user without the money gate")

    from app.modules.merch import alert_rules

    monkeypatch.setattr(finance_gate, "may_view_mfg_finance", money_denied)
    monkeypatch.setattr(alert_rules, "rule_btb_maturity_cash_shortfall", must_not_run)
    monkeypatch.setattr(mfg_flags, "financial_readiness_on", lambda tenant: True)

    out = await catalog._btb_cash_coverage(_ctx(BTB_FLAGS), {})
    assert out["blocked"] is True
    assert out["data"] == {}

"""P0-5 AI cost telemetry: price-table parsing, cost estimates, usage-log rows and agent-run audit cost.

Pure cases need no database. The DB cases check that AiUsageLog and the agent RESPONSE_SENT audit row carry an
estimated cost, and that agent runs do not change the tenant's monthly budget counters (that is a separate
decision).
"""

from __future__ import annotations

import json
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.common.ai_pricing import (
    DEFAULT_COST_PER_1M_TOKENS,
    SOURCE_CONFIGURED,
    SOURCE_DEFAULT,
    estimate_cost_usd,
    parse_price_table,
)
from app.common.gemini_tenant_budget import (
    agent_run_cost_usd,
    get_or_create_tenant_budget,
    record_agent_usage_log,
    record_gemini_usage,
)
from app.config import get_settings
from app.models import AiUsageLog
from app.models.ai_tool import AiAuditLog
from tests.go_live_fixtures import create_admin_tenant_with_user

# Reuse the agent-mode harness (scripted model with fixed usage 10 prompt / 5 completion, sample order).
from tests.test_ai_agent_mode import (  # noqa: F401
    _ask,
    _enable_agent,
    _order_setup,
    agent_env,
    use_model,
)

PRICES = {"priced-model": {"input_per_1m": 0.30, "output_per_1m": 2.50}}


# --- pure ---------------------------------------------------------------------------------


def test_empty_or_invalid_price_config_gives_an_empty_table():
    assert parse_price_table("") == {}
    assert parse_price_table("   ") == {}
    assert parse_price_table("{not json") == {}
    assert parse_price_table("[1, 2]") == {}


def test_only_valid_price_entries_are_kept():
    raw = json.dumps(
        {
            "good": {"input_per_1m": 0.3, "output_per_1m": 2.5},
            "  spaced  ": {"input_per_1m": "1", "output_per_1m": "2"},
            "bool-price": {"input_per_1m": True, "output_per_1m": 1},
            "negative": {"input_per_1m": -1, "output_per_1m": 1},
            "nan": {"input_per_1m": "NaN", "output_per_1m": 1},
            "missing": {"input_per_1m": 1},
            "not-object": 5,
        }
    )
    table = parse_price_table(raw)
    assert set(table) == {"good", "spaced"}
    assert table["good"] == (Decimal("0.3"), Decimal("2.5"))


def test_configured_model_is_priced_per_input_and_output_token():
    table = parse_price_table(json.dumps(PRICES))
    cost, source = estimate_cost_usd("priced-model", 1_000_000, 500_000, None, price_table=table)
    assert cost == Decimal("1.550000")  # 1M x 0.30 + 0.5M x 2.50
    assert source == SOURCE_CONFIGURED


def test_unknown_model_keeps_the_legacy_flat_estimate():
    cost, source = estimate_cost_usd("unpriced", 600_000, 400_000, None, price_table={})
    assert cost == Decimal("0.075000")  # 1M tokens at the legacy 0.075 per 1M
    assert source == SOURCE_DEFAULT


def test_total_only_usage_uses_the_default_even_for_a_priced_model():
    table = parse_price_table(json.dumps(PRICES))
    cost, source = estimate_cost_usd("priced-model", None, None, 2_000_000, price_table=table)
    assert cost == Decimal("0.150000")
    assert source == SOURCE_DEFAULT


def test_no_tokens_costs_nothing_and_negative_counts_are_clamped():
    cost, _ = estimate_cost_usd("priced-model", 0, 0, None, price_table={})
    assert cost == Decimal("0.000000")
    cost, _ = estimate_cost_usd("priced-model", -5, -9, None, price_table=parse_price_table(json.dumps(PRICES)))
    assert cost == Decimal("0.000000")


def test_huge_prices_are_dropped_and_huge_costs_are_capped():
    raw = json.dumps({"huge": {"input_per_1m": 1e25, "output_per_1m": 1}, "ok": {"input_per_1m": 1, "output_per_1m": 1}})
    assert set(parse_price_table(raw)) == {"ok"}
    # A 32-bit-scale token count with a 100000 price must stay inside Numeric(10, 6).
    table = {"ok": (Decimal("100000"), Decimal("100000"))}
    cost, _ = estimate_cost_usd("ok", 2_000_000_000_000, 2_000_000_000_000, None, price_table=table)
    assert cost == Decimal("9999.999999")
    cost, _ = estimate_cost_usd("ok", 9_999_999_999_999, 0, None, price_table={})
    assert cost <= Decimal("9999.999999")


def test_agent_run_cost_is_none_without_tokens(monkeypatch):
    monkeypatch.setattr(get_settings(), "ai_model_prices_json", json.dumps(PRICES))
    assert agent_run_cost_usd("priced-model", None, None) == (None, None)
    assert agent_run_cost_usd("priced-model", 10, 5)[0] == Decimal("0.000016")  # 10 x 0.30 + 5 x 2.50, per 1M


# --- database ------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_usage_log_row_uses_the_configured_price(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    monkeypatch.setattr(get_settings(), "ai_model_prices_json", json.dumps(PRICES))

    await record_gemini_usage(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        model="priced-model",
        feature="p05_test_priced",
        prompt_tokens=1_000_000,
        completion_tokens=500_000,
        total_tokens=None,
        provider="openrouter",
    )
    row = (
        await db.execute(select(AiUsageLog).where(AiUsageLog.tenant_id == tenant.id, AiUsageLog.feature == "p05_test_priced"))
    ).scalar_one()
    assert row.estimated_cost_usd == Decimal("1.550000")


@pytest.mark.asyncio
async def test_agent_usage_row_is_written_without_touching_the_budget(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    monkeypatch.setattr(get_settings(), "ai_model_prices_json", json.dumps(PRICES))
    # Create the budget row first, so the "unchanged" check compares real counters (not a missing row).
    budget = await get_or_create_tenant_budget(db, tenant.id)
    budget.current_month_tokens = 7
    budget.current_month_cost_usd = Decimal("1.00")
    await db.flush()

    await record_agent_usage_log(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        model="priced-model",
        prompt_tokens=1_000_000,
        completion_tokens=0,
    )
    row = (
        await db.execute(select(AiUsageLog).where(AiUsageLog.tenant_id == tenant.id, AiUsageLog.feature == "ai_agent"))
    ).scalar_one()
    assert row.provider == "openrouter"
    assert row.estimated_cost_usd == Decimal("0.300000")
    await db.refresh(budget)
    assert budget.current_month_tokens == 7
    assert budget.current_month_cost_usd == Decimal("1.00")


@pytest.mark.asyncio
async def test_run_without_reported_tokens_writes_no_usage_row(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    monkeypatch.setattr(get_settings(), "ai_model_prices_json", json.dumps(PRICES))
    await record_agent_usage_log(
        db, tenant_id=tenant.id, user_id=user.id, model="priced-model", prompt_tokens=None, completion_tokens=None
    )
    rows = (
        await db.execute(select(AiUsageLog).where(AiUsageLog.tenant_id == tenant.id, AiUsageLog.feature == "ai_agent"))
    ).scalars().all()
    assert rows == []


@pytest.mark.asyncio
async def test_failed_usage_write_is_swallowed_and_the_session_stays_usable(db_session_integration, monkeypatch):
    """A broken usage write must not abort the agent answer (savepoint + logged warning)."""
    from app.common import gemini_tenant_budget

    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    monkeypatch.setattr(get_settings(), "ai_model_prices_json", json.dumps(PRICES))

    class Boom:
        def __init__(self, **kwargs):
            raise ValueError("simulated usage-log failure")

    monkeypatch.setattr(gemini_tenant_budget, "AiUsageLog", Boom)
    await record_agent_usage_log(
        db, tenant_id=tenant.id, user_id=user.id, model="priced-model", prompt_tokens=10, completion_tokens=5
    )
    # The session still works after the swallowed failure.
    assert (await db.execute(select(AiAuditLog.id).limit(1))) is not None


@pytest.mark.asyncio
async def test_agent_run_records_cost_on_the_audit_row_and_usage_log(db_session_integration, agent_env, monkeypatch):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    _customer, order = await _order_setup(db, tenant)
    await _enable_agent(db, tenant)
    monkeypatch.setattr(get_settings(), "ai_model_prices_json", json.dumps({"google/gemini-2.5-flash": PRICES["priced-model"]}))
    use_model(
        monkeypatch,
        [
            {"tools": [("search_sales_orders", {"focus": order.order_code})]},
            {"text": f"**{order.order_code}** is NEW."},
        ],
    )

    await _ask(db, tenant, user, "What is the status of my latest order?")

    audit = (
        await db.execute(
            select(AiAuditLog).where(AiAuditLog.tenant_id == tenant.id, AiAuditLog.action == "RESPONSE_SENT")
        )
    ).scalars().all()
    assert audit, "agent answer must write a RESPONSE_SENT audit row"
    # Two model calls x (10 prompt, 5 completion): 20 x 0.30 + 10 x 2.50 = 31 per 1M tokens.
    assert audit[-1].cost_estimate_usd == pytest.approx(0.000031, abs=1e-9)

    usage = (
        await db.execute(select(AiUsageLog).where(AiUsageLog.tenant_id == tenant.id, AiUsageLog.feature == "ai_agent"))
    ).scalar_one()
    assert usage.prompt_tokens == 20 and usage.completion_tokens == 10
    assert usage.estimated_cost_usd == Decimal("0.000031")

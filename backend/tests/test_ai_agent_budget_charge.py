"""P0-5 follow-up: optional charging of agent run cost to the tenant's monthly AI budget (flag, default OFF).

Covered: the flag is strict and not a default; charging ON adds tokens and cost to the monthly counters;
charging OFF (default) leaves them untouched; the gate refuses a run once the monthly cost cap is reached
or the platform kill switch is on, and allows a run under the cap.
"""

from __future__ import annotations

import json
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.common import gemini_tenant_budget as gtb
from app.common.tenant_feature_keys import (
    AI_AGENT_BUDGET_CHARGE_V1,
    DEFAULT_ON_FEATURE_FLAGS,
    is_ai_agent_budget_charge_enabled,
)
from app.config import get_settings
from app.models import AiUsageLog
from tests.go_live_fixtures import create_admin_tenant_with_user

# Agent harness (scripted model, sample order). agent_env must be a module-level name for pytest fixtures.
from tests.test_ai_agent_mode import (  # noqa: F401
    _ask,
    _enable_agent,
    _order_setup,
    agent_env,
)

PRICES = {"priced-model": {"input_per_1m": 0.30, "output_per_1m": 2.50}}


def test_budget_charge_flag_is_strict_and_default_off():
    assert AI_AGENT_BUDGET_CHARGE_V1 not in DEFAULT_ON_FEATURE_FLAGS
    assert is_ai_agent_budget_charge_enabled({}) is False
    assert is_ai_agent_budget_charge_enabled({AI_AGENT_BUDGET_CHARGE_V1: "true"}) is False
    assert is_ai_agent_budget_charge_enabled({AI_AGENT_BUDGET_CHARGE_V1: 1}) is False
    assert is_ai_agent_budget_charge_enabled({AI_AGENT_BUDGET_CHARGE_V1: True}) is True


@pytest.mark.asyncio
async def test_charging_on_adds_tokens_and_cost_to_the_monthly_budget(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    monkeypatch.setattr(get_settings(), "ai_model_prices_json", json.dumps(PRICES))
    budget = await gtb.get_or_create_tenant_budget(db, tenant.id)
    budget.current_month_tokens = 7
    budget.current_month_cost_usd = Decimal("1.00")
    await db.flush()

    await gtb.record_agent_usage_log(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        model="priced-model",
        prompt_tokens=1_000_000,
        completion_tokens=0,
        charge_budget=True,
    )
    await db.refresh(budget)
    assert budget.current_month_tokens == 7 + 1_000_000
    assert budget.current_month_cost_usd == Decimal("1.300000")


@pytest.mark.asyncio
async def test_charging_off_leaves_the_monthly_budget_untouched(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    monkeypatch.setattr(get_settings(), "ai_model_prices_json", json.dumps(PRICES))
    budget = await gtb.get_or_create_tenant_budget(db, tenant.id)
    budget.current_month_tokens = 7
    budget.current_month_cost_usd = Decimal("1.00")
    await db.flush()

    await gtb.record_agent_usage_log(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        model="priced-model",
        prompt_tokens=1_000_000,
        completion_tokens=0,
    )
    await db.refresh(budget)
    assert budget.current_month_tokens == 7
    assert budget.current_month_cost_usd == Decimal("1.00")


@pytest.mark.asyncio
async def test_gate_refuses_a_run_once_the_monthly_cost_cap_is_reached(db_session_integration):
    db = db_session_integration
    tenant, _user, _ = await create_admin_tenant_with_user(db)
    budget = await gtb.get_or_create_tenant_budget(db, tenant.id)
    budget.monthly_cost_limit_usd = Decimal("1.00")
    budget.current_month_cost_usd = Decimal("1.00")
    await db.flush()

    assert await gtb.allow_agent_run_for_tenant(db, tenant.id) is False
    await db.refresh(budget)
    assert budget.is_throttled is True


@pytest.mark.asyncio
async def test_gate_allows_a_run_under_the_cap(db_session_integration):
    db = db_session_integration
    tenant, _user, _ = await create_admin_tenant_with_user(db)
    budget = await gtb.get_or_create_tenant_budget(db, tenant.id)
    budget.monthly_cost_limit_usd = Decimal("5.00")
    budget.current_month_cost_usd = Decimal("1.00")
    await db.flush()

    assert await gtb.allow_agent_run_for_tenant(db, tenant.id) is True


@pytest.mark.asyncio
async def test_gate_refuses_when_the_platform_kill_switch_is_on(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, _user, _ = await create_admin_tenant_with_user(db)

    async def kill_on(_db):
        return True

    monkeypatch.setattr(gtb, "is_platform_ai_kill_switch_on", kill_on)
    assert await gtb.allow_agent_run_for_tenant(db, tenant.id) is False


def test_completion_forecast_flag_is_not_a_default():
    from app.common.tenant_feature_keys import COMPLETION_FORECAST_V1

    assert COMPLETION_FORECAST_V1 not in DEFAULT_ON_FEATURE_FLAGS


@pytest.mark.asyncio
async def test_failed_charge_write_is_swallowed_and_the_session_stays_usable(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    monkeypatch.setattr(get_settings(), "ai_model_prices_json", json.dumps(PRICES))

    async def boom(_db, _tenant_id):
        raise RuntimeError("simulated budget write failure")

    monkeypatch.setattr(gtb, "get_or_create_tenant_budget", boom)
    # Must not raise: telemetry never breaks the answer that was just saved.
    await gtb.record_agent_usage_log(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        model="priced-model",
        prompt_tokens=10,
        completion_tokens=5,
        charge_budget=True,
    )
    monkeypatch.undo()
    # The session is still usable after the savepoint rollback.
    assert await gtb.allow_agent_run_for_tenant(db, tenant.id) is True


@pytest.mark.asyncio
async def test_capped_tenant_gets_no_agent_run_and_no_paid_llm_call(db_session_integration, agent_env, monkeypatch):
    """Wiring: flag ON + cap reached -> no agent run and no response-LLM call; the deterministic answer is used."""
    from app.modules.ai_tool import service as ai_service

    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    _customer, _order = await _order_setup(db, tenant)
    await _enable_agent(db, tenant)
    tenant.feature_flags = {**(tenant.feature_flags or {}), "ai_agent_budget_charge_v1": True}
    budget = await gtb.get_or_create_tenant_budget(db, tenant.id)
    budget.monthly_cost_limit_usd = Decimal("1.00")
    budget.current_month_cost_usd = Decimal("5.00")
    await db.flush()

    async def must_not_run(*_args, **_kwargs):
        raise AssertionError("the agent must not run once the monthly cap is reached")

    async def must_not_call_llm(*_args, **_kwargs):
        raise AssertionError("the paid response LLM must not be called once the monthly cap is reached")

    # Spy on the gate so the test proves it was reached and refused (not skipped by an earlier condition).
    gate_results: list[bool] = []
    real_gate = ai_service.allow_agent_run_for_tenant

    async def spy_gate(db_, tenant_id):
        result = await real_gate(db_, tenant_id)
        gate_results.append(result)
        return result

    monkeypatch.setattr(ai_service, "allow_agent_run_for_tenant", spy_gate)
    monkeypatch.setattr(ai_service, "run_agent", must_not_run)
    monkeypatch.setattr(ai_service, "_assistant_text_with_llm", must_not_call_llm)
    monkeypatch.setattr(ai_service, "_run_tier1_triage", must_not_call_llm)

    await _ask(db, tenant, user, "What is the status of my latest order?")

    assert gate_results == [False]
    usage = (
        await db.execute(select(AiUsageLog).where(AiUsageLog.tenant_id == tenant.id, AiUsageLog.feature == "ai_agent"))
    ).scalars().all()
    assert usage == []

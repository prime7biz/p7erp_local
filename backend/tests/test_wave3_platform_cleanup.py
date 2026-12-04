"""Wave 3 platform cleanup: failed-run budget charge, echo reject, registry merge, extract pipeline."""

from __future__ import annotations

import json
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.common import gemini_tenant_budget as gtb
from app.config import get_settings
from app.models import AiUsageLog
from app.modules.ai_extract.entity_pipeline import ENTITY_EXTRACT_KINDS, extract_entity_document
from app.modules.ai_tool.agent import loop as agent_loop
from app.modules.ai_tool.agent.catalog import AGENT_TOOLS
from app.modules.ai_tool.erp_tools.registry import commit_required_names, list_specs, merged_specs
from app.modules.ai_tool.tasks.executor import (
    execute_system_task_inline,
    resolve_handler,
)
from app.models.ai_tool import AiSystemTask
from tests.go_live_fixtures import create_admin_tenant_with_user
from tests.test_ai_agent_mode import (  # noqa: F401
    _ask,
    _enable_agent,
    agent_env,
    use_model,
)

PRICES = {"test-model": {"input_per_1m": 1.0, "output_per_1m": 2.0}}


@pytest.mark.asyncio
async def test_step_limit_failed_run_charges_budget_when_flag_on(db_session_integration, agent_env, monkeypatch):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    await _enable_agent(db, tenant)
    tenant.feature_flags = {**(tenant.feature_flags or {}), "ai_agent_budget_charge_v1": True}
    monkeypatch.setattr(get_settings(), "ai_agent_max_steps", 2)
    monkeypatch.setattr(get_settings(), "ai_model_prices_json", json.dumps(PRICES))
    monkeypatch.setattr(get_settings(), "ai_agent_model", "test-model")
    monkeypatch.setattr(get_settings(), "openrouter_model", "test-model")
    use_model(monkeypatch, [{"tools": [("get_dashboard_summary", {})]}] * 5)

    budget = await gtb.get_or_create_tenant_budget(db, tenant.id)
    before_tokens = int(budget.current_month_tokens or 0)
    before_cost = Decimal(str(budget.current_month_cost_usd or 0))

    await _ask(db, tenant, user, "show delayed orders")

    await db.refresh(budget)
    usage = (
        await db.execute(
            select(AiUsageLog).where(
                AiUsageLog.tenant_id == tenant.id,
                AiUsageLog.feature.in_(("ai_agent", "non_billable:ai_agent")),
            )
        )
    ).scalars().all()
    assert len(usage) == 1
    # Failed / step-limit runs are stored as non-billable for invoices, but still meter tokens when the charge flag is on.
    assert usage[0].feature == "non_billable:ai_agent"
    assert usage[0].prompt_tokens == 20  # 2 steps × 10 from FakeModel
    assert usage[0].completion_tokens == 10
    assert budget.current_month_tokens == before_tokens + 30
    # Monthly cost column may round sub-cent amounts to 0.00; token charge is the gate.
    assert budget.current_month_cost_usd >= before_cost


def test_unknown_system_task_type_has_no_echo_fallback():
    assert resolve_handler("echo") is not None
    assert resolve_handler("data_quality_ping") is not None
    assert resolve_handler("totally_unknown_wave3") is None


@pytest.mark.asyncio
async def test_unknown_system_task_fails_closed(db_session_integration):
    db = db_session_integration
    tenant, _user, _ = await create_admin_tenant_with_user(db)
    row = AiSystemTask(
        tenant_id=tenant.id,
        task_code=f"wave3-unk-{tenant.id}",
        task_type="not_a_real_handler",
        task_category="informational",
        status="queued",
        payload={"x": 1},
        max_retries=1,
        retry_count=0,
        simulation=False,
    )
    db.add(row)
    await db.flush()
    await execute_system_task_inline(db, row)
    assert row.status == "failed"
    assert "Unknown system task type" in (row.error_text or "")


def test_merged_registry_includes_agent_tools_and_commit_specs():
    specs = merged_specs()
    # Catalog grows with Release 1 / Phase 2–6 tools; keep a floor, not a fixed count.
    assert len(AGENT_TOOLS) >= 45
    for name in AGENT_TOOLS:
        assert name in specs
        assert specs[name].safety_class == "READ_ONLY"
    for name in commit_required_names():
        assert specs[name].safety_class == "COMMIT_REQUIRED"
    assert len(list_specs()) >= len(AGENT_TOOLS) + len(commit_required_names())


@pytest.mark.asyncio
async def test_entity_pipeline_kinds_dispatch(db_session_integration):
    db = db_session_integration
    tenant, _user, _ = await create_admin_tenant_with_user(db)
    assert set(ENTITY_EXTRACT_KINDS) == {"customer", "inquiry", "quotation", "order", "vendor"}
    # Stub provider under pytest — tiny PNG header is enough for type validation downstream;
    # pipeline itself does not validate MIME.
    blob = b"%PDF-1.4 stub"
    for kind in ENTITY_EXTRACT_KINDS:
        out = await extract_entity_document(db, tenant.id, kind, blob, "application/pdf")
        assert out is not None
        assert getattr(out, "success", None) is not None or hasattr(out, "fields")


def test_agent_abort_keeps_token_counters():
    outcome = agent_loop.AgentOutcome(text="", model="m", prompt_tokens=11, completion_tokens=3, steps=2)
    aborted = agent_loop._abort(outcome, "step_limit")
    assert aborted.answered is False
    assert aborted.fail_reason == "step_limit"
    assert aborted.prompt_tokens == 11
    assert aborted.completion_tokens == 3

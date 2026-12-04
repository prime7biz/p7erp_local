"""Enterprise AI Phase 1 — model default, permission tool pruning, failed-run metering, parallel tools."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from app.common.openrouter_model_presets import OPENROUTER_MODEL_PRESETS
from app.config import Settings, get_settings
from app.models import AiUsageLog
from app.modules.ai_tool.agent import loop as agent_loop
from app.modules.ai_tool.agent.catalog import (
    AGENT_TOOLS,
    GATE_FINANCE,
    AgentContext,
)
from app.modules.ai_tool.agent.tool_selection import permitted_agent_tools, permitted_openai_tool_specs
from app.modules.ai_tool.schemas import AiToolInvocationResult
from tests.go_live_fixtures import create_admin_tenant_with_user
from tests.test_ai_agent_mode import (  # noqa: F401 — agent_env fixture
    _ask,
    _enable_agent,
    agent_env,
    use_model,
)


def test_default_openrouter_model_is_gemini_38_flash():
    # Compare the code default (env may override OPENROUTER_MODEL in local/docker).
    assert Settings.model_fields["openrouter_model"].default == "google/gemini-3.8-flash"
    assert OPENROUTER_MODEL_PRESETS[0]["slug"] == "google/gemini-3.8-flash"


def test_resolve_agent_model_uses_flash_default(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "openrouter_enabled", True)
    monkeypatch.setattr(s, "openrouter_api_key", "sk-test")
    monkeypatch.setattr(s, "openrouter_model", "google/gemini-3.8-flash")
    monkeypatch.setattr(s, "ai_agent_model", "")
    monkeypatch.setattr(s, "ai_agent_allow_free_model", False)
    assert agent_loop.resolve_agent_model() == "google/gemini-3.8-flash"
    # :free still refused unless explicitly allowed
    monkeypatch.setattr(s, "openrouter_model", "google/gemma-4-31b-it:free")
    assert agent_loop.resolve_agent_model() is None


def test_is_tenant_text_ai_configured_openrouter_or_gemini(monkeypatch):
    from app.modules.ai_tool.llm_provider.openrouter_provider import is_tenant_text_ai_configured

    s = get_settings()
    monkeypatch.setattr(s, "openrouter_enabled", True)
    monkeypatch.setattr(s, "openrouter_api_key", "sk-test")
    monkeypatch.setattr(s, "openrouter_model", "google/gemini-3.8-flash")
    monkeypatch.setattr(s, "openrouter_tenant_text_enabled", True)
    monkeypatch.setattr(s, "gemini_enabled", False)
    monkeypatch.setattr(s, "gemini_api_key", "")
    assert is_tenant_text_ai_configured() is True

    monkeypatch.setattr(s, "openrouter_enabled", False)
    monkeypatch.setattr(s, "gemini_enabled", True)
    monkeypatch.setattr(s, "gemini_api_key", "gk-test")
    assert is_tenant_text_ai_configured() is True

    monkeypatch.setattr(s, "gemini_enabled", False)
    monkeypatch.setattr(s, "gemini_api_key", "")
    assert is_tenant_text_ai_configured() is False


@pytest.mark.asyncio
async def test_permitted_tools_drop_finance_when_gate_denies(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    ctx = AgentContext(
        db=db,
        tenant=tenant,
        user=user,
        session_id=1,
        message_id=1,
        request_id="req-prune",
    )

    async def _deny_finance(c, tool_name, gate):
        if gate is GATE_FINANCE or gate.module == "finance" or "finance" in (gate.permission_key or ""):
            return False, "No finance AI permission."
        return True, None

    monkeypatch.setattr("app.modules.ai_tool.agent.tool_selection.check_gate", _deny_finance)
    tools = await permitted_agent_tools(ctx)
    names = {t.name for t in tools}
    assert "finance_statement_summary" not in names
    assert "get_financial_summary" not in names
    assert "search_records" in names
    # Focused domain-pack specs are a subset; full_catalog matches permitted_agent_tools.
    focused = await permitted_openai_tool_specs(ctx, domains=[])
    full_specs = await permitted_openai_tool_specs(ctx, full_catalog=True)
    assert all(s["function"]["name"] != "finance_statement_summary" for s in full_specs)
    assert len(full_specs) == len(tools)
    assert len(focused) <= len(full_specs)
    assert len(full_specs) < len(AGENT_TOOLS)


@pytest.mark.asyncio
async def test_failed_agent_run_with_tokens_writes_usage_log(db_session_integration, agent_env, monkeypatch):
    """Wave 3 / Phase 1: aborted agent turns that already spent tokens still meter usage for billing."""
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    await _enable_agent(db, tenant)
    monkeypatch.setattr(
        get_settings(),
        "ai_model_prices_json",
        json.dumps({"google/gemini-2.5-flash-lite": {"input_per_1m": 0.10, "output_per_1m": 0.40}}),
    )
    # First model step burns tokens then the loop hits step_limit with no final text.
    # FakeModel always reports prompt/completion tokens; keep asking for tools until step_limit.
    use_model(
        monkeypatch,
        [
            {"tools": [("search_records", {"query": "x"})]},
            {"tools": [("search_records", {"query": "y"})]},
            {"tools": [("search_records", {"query": "z"})]},
        ],
    )
    monkeypatch.setattr(get_settings(), "ai_agent_max_steps", 2)

    resp = await _ask(db, tenant, user, "show everything forever")
    assert (resp.assistant_message.content_json or {}).get("mode") != "agent"

    rows = (
        await db.execute(
            select(AiUsageLog).where(
                AiUsageLog.tenant_id == tenant.id,
                AiUsageLog.feature.in_(["ai_agent", "non_billable:ai_agent"]),
            )
        )
    ).scalars().all()
    assert len(rows) >= 1
    # R1-6: a failed / aborted run is recorded but marked non-billable (cost 0).
    assert rows[0].feature == "non_billable:ai_agent"
    assert float(rows[0].estimated_cost_usd or 0) == 0.0
    assert (rows[0].prompt_tokens or 0) + (rows[0].completion_tokens or 0) > 0


@pytest.mark.asyncio
async def test_multi_tool_step_runs_sequentially_in_order(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    ctx = AgentContext(
        db=db,
        tenant=tenant,
        user=user,
        session_id=1,
        message_id=None,
        request_id="req-multi",
    )
    isolated = AsyncMock()

    async def _fake_sequential(c, name, raw_args, *, timeout):
        return (
            AiToolInvocationResult(
                tool_name=name,
                status="SUCCESS",
                summary=f"ok-{name}",
                source_area="dashboard",
                data={"n": name},
            ),
            [],
        )

    monkeypatch.setattr(agent_loop, "_execute_tool_call_isolated", isolated)
    monkeypatch.setattr(agent_loop, "execute_tool_call", _fake_sequential)
    calls = [
        {"id": "1", "function": {"name": "search_records", "arguments": "{}"}},
        {"id": "2", "function": {"name": "get_dashboard_summary", "arguments": "{}"}},
    ]
    results = await agent_loop._execute_tool_calls_for_step(ctx, calls, tool_timeout=5.0)
    assert [r[0].tool_name for r in results] == ["search_records", "get_dashboard_summary"]
    assert [r[0].summary for r in results] == ["ok-search_records", "ok-get_dashboard_summary"]
    isolated.assert_not_awaited()


@pytest.mark.asyncio
async def test_single_tool_step_uses_request_session_not_isolated(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    ctx = AgentContext(
        db=db,
        tenant=tenant,
        user=user,
        session_id=1,
        message_id=None,
        request_id="req-single",
    )
    isolated = AsyncMock(
        return_value=(
            AiToolInvocationResult(
                tool_name="search_records",
                status="SUCCESS",
                summary="isolated",
                source_area="dashboard",
                data={},
            ),
            [],
        )
    )
    sequential = AsyncMock(
        return_value=(
            AiToolInvocationResult(
                tool_name="search_records",
                status="SUCCESS",
                summary="sequential",
                source_area="dashboard",
                data={},
            ),
            [],
        )
    )
    monkeypatch.setattr(agent_loop, "_execute_tool_call_isolated", isolated)
    monkeypatch.setattr(agent_loop, "execute_tool_call", sequential)
    results = await agent_loop._execute_tool_calls_for_step(
        ctx,
        [{"id": "1", "function": {"name": "search_records", "arguments": "{}"}}],
        tool_timeout=5.0,
    )
    assert results[0][0].summary == "sequential"
    isolated.assert_not_awaited()
    sequential.assert_awaited_once()


@pytest.mark.asyncio
async def test_isolated_tool_context_keeps_committed_message_id(db_session_integration, monkeypatch):
    """After process_prompt commits the user turn, parallel tools keep message_id for audit links."""
    from unittest.mock import AsyncMock, MagicMock

    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    parent = AgentContext(
        db=db,
        tenant=tenant,
        user=user,
        session_id=42,
        message_id=99,
        request_id="req-isolated-msg",
    )
    seen: dict[str, object] = {}

    async def _capture_execute(tool_ctx, name, raw_args, *, timeout):
        seen["message_id"] = tool_ctx.message_id
        seen["session_id"] = tool_ctx.session_id
        return (
            AiToolInvocationResult(
                tool_name=name,
                status="SUCCESS",
                summary="ok",
                source_area="dashboard",
                data={},
            ),
            [],
        )

    fake_db = MagicMock()
    fake_db.commit = AsyncMock()
    fake_db.__aenter__ = AsyncMock(return_value=fake_db)
    fake_db.__aexit__ = AsyncMock(return_value=None)

    monkeypatch.setattr(agent_loop, "execute_tool_call", _capture_execute)
    monkeypatch.setattr("app.database.AsyncSessionLocal", lambda: fake_db)
    monkeypatch.setattr("app.common.rls.bind_session_tenant", AsyncMock())

    result, _ = await agent_loop._execute_tool_call_isolated(
        parent, "get_dashboard_summary", {}, timeout=5.0
    )
    assert result.status == "SUCCESS"
    assert seen["message_id"] == 99
    assert seen["session_id"] == 42
    fake_db.commit.assert_awaited()

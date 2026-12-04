"""R1-2: domain packs + expand_domain_tools discovery."""

from __future__ import annotations

import pytest

from app.modules.ai_tool.agent.catalog import AGENT_TOOLS, AgentContext
from app.modules.ai_tool.agent.tool_selection import (
    normalize_domain,
    permitted_openai_tool_specs,
    permitted_tools_for_domains,
)
from tests.go_live_fixtures import create_admin_tenant_with_user


def test_expand_domain_tools_in_catalog():
    assert "expand_domain_tools" in AGENT_TOOLS
    assert normalize_domain("fin") == "finance"
    assert normalize_domain("mfg") == "production"
    assert normalize_domain("nope") is None


@pytest.mark.asyncio
async def test_focused_specs_smaller_than_full_catalog(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    ctx = AgentContext(
        db=db,
        tenant=tenant,
        user=user,
        session_id=1,
        message_id=1,
        request_id="req-domains",
    )
    focused = await permitted_openai_tool_specs(ctx, domains=[])
    full = await permitted_openai_tool_specs(ctx, full_catalog=True)
    focused_names = {(s.get("function") or {}).get("name") for s in focused}
    assert "expand_domain_tools" in focused_names
    assert "search_records" in focused_names
    assert len(focused) < len(full)
    # Finance tools not in core until activated
    assert "finance_statement_summary" not in focused_names

    with_finance = await permitted_tools_for_domains(ctx, ["finance"], include_core=True)
    names = {t.name for t in with_finance}
    assert "expand_domain_tools" in names
    assert "get_financial_summary" in names or "get_ar_ap_due" in names


@pytest.mark.asyncio
async def test_expand_domain_tools_handler_activates(db_session_integration):
    from app.modules.ai_tool.agent.tool_selection import expand_domain_tools_handler

    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    ctx = AgentContext(
        db=db,
        tenant=tenant,
        user=user,
        session_id=1,
        message_id=1,
        request_id="req-expand",
    )
    out = await expand_domain_tools_handler(ctx, {"domains": ["finance", "inventory"]})
    assert out["status"] == "OK"
    data = out["data"]
    assert "finance" in data["activated_domains"]
    assert "inventory" in data["activated_domains"]
    assert data["activated_tools"]
    assert data["available_domains"]

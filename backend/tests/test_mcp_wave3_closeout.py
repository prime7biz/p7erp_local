"""Wave 3 MCP closeout: fail-closed .write keys, ErpToolSpec coverage, rate limits."""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from datetime import date

import pytest

from app.config import get_settings
from app.models import User
from app.modules.ai_tool.agent.catalog import AGENT_TOOLS
from app.modules.ai_tool.authz import is_fail_closed_tool_key
from app.modules.ai_tool.erp_tools.registry import ERP_TOOL_SPECS, commit_required_names, merged_specs
from app.modules.ai_tool.tool_registry import REGISTRY as LEGACY_CHAT_TOOLS
from app.modules.mcp_server.safety import TOOL_SAFETY
from app.modules.mcp_server.tools import TOOL_REGISTRY, execute_tool_call
from tests.go_live_fixtures import create_admin_tenant_with_user
from tests.merch_fixtures import _create_role_for_tenant


def _use_test_session(monkeypatch, db) -> None:
    """Permission check opens AsyncSessionLocal; reuse the integration transaction."""

    @asynccontextmanager
    async def _factory():
        yield db

    monkeypatch.setattr("app.database.AsyncSessionLocal", _factory)


async def _role_user(db, tenant, *, role_name: str, permissions: dict) -> User:
    slug = uuid.uuid4().hex[:8]
    role = await _create_role_for_tenant(
        db,
        tenant_id=tenant.id,
        name=f"{role_name}-{slug}",
        display_name=role_name.title(),
        permissions=permissions,
    )
    user = User(
        tenant_id=tenant.id,
        role_id=role.id,
        username=f"mcp{slug}",
        email=f"mcp{slug}@example.com",
        password_hash="unused",
        is_active=True,
    )
    db.add(user)
    await db.flush()
    return user


def test_write_keys_are_fail_closed():
    assert is_fail_closed_tool_key("ai.tools.finance.write") is True
    assert is_fail_closed_tool_key("ai.tools.merch.write") is True
    assert is_fail_closed_tool_key("ai.tools.inventory.write") is True
    assert is_fail_closed_tool_key("ai.tools.automation.write") is True
    assert is_fail_closed_tool_key("ai.tools.knowledge.read") is False
    assert is_fail_closed_tool_key("ai.tools.merch.read") is False


def test_merged_specs_cover_mcp_agent_and_legacy():
    specs = merged_specs()
    for name in TOOL_REGISTRY:
        assert name in specs, name
        assert name in ERP_TOOL_SPECS, name
        assert specs[name].safety_class == TOOL_SAFETY[name]
    for name in AGENT_TOOLS:
        assert name in specs, name
    for name in LEGACY_CHAT_TOOLS:
        assert name in specs, name
    # Commit-class set stays exactly the three L4 simulation tools.
    assert commit_required_names() == frozenset(
        {"create_sales_inquiry", "create_financial_voucher", "process_goods_receipt"}
    )
    for name in commit_required_names():
        assert specs[name].safety_class == "COMMIT_REQUIRED"


def test_commit_tools_always_carry_domain_permission():
    """P2-1 allowlist guard: every COMMIT_REQUIRED ERP spec has a domain gate key."""
    from app.modules.ai_tool.erp_tools.registry import ERP_TOOL_SPECS, commit_required_names

    for name in commit_required_names():
        spec = ERP_TOOL_SPECS[name]
        assert spec.domain_permission_key, name
        assert spec.requires_artifact is True
        assert spec.permission_key.endswith(".write"), name
        assert "mcp" in spec.surfaces


def test_merged_specs_surface_matrix():
    """P2-1: every agent/keyword/mcp name is tagged; COMMIT tools never appear on agent."""
    from app.modules.ai_tool.erp_tools.registry import names_for_surface

    specs = merged_specs()
    agent_names = names_for_surface("agent")
    keyword_names = names_for_surface("keyword")
    mcp_names = names_for_surface("mcp")

    assert set(AGENT_TOOLS) <= agent_names
    assert set(LEGACY_CHAT_TOOLS) <= keyword_names
    assert set(TOOL_REGISTRY) <= mcp_names
    assert set(TOOL_REGISTRY) <= set(ERP_TOOL_SPECS)

    for name in commit_required_names():
        assert "mcp" in specs[name].surfaces
        assert "agent" not in specs[name].surfaces
        assert name not in AGENT_TOOLS

    # Overlap example keeps both agent and mcp when shared.
    if "analyze_structured_metrics" in AGENT_TOOLS:
        assert "agent" in specs["analyze_structured_metrics"].surfaces
        assert "mcp" in specs["analyze_structured_metrics"].surfaces


def test_shared_spec_overlay_flag_strict():
    """P2-1: ERP_TOOL_SPECS permission keys apply only when the unified registry flag is ON."""
    from app.modules.ai_tool.erp_tools.registry import resolve_tool_auth, shared_spec_overlay

    assert shared_spec_overlay("analyze_structured_metrics", {}) is None
    assert shared_spec_overlay("analyze_structured_metrics", {"ai_unified_tool_registry_v1": True}) is not None

    mod, perm, safety, _acc = resolve_tool_auth(
        "analyze_structured_metrics",
        feature_flags={},
        fallback_module="dashboard",
        fallback_permission_key="ai.tools.dashboard.read",
    )
    assert mod == "dashboard"
    assert perm == "ai.tools.dashboard.read"
    assert safety == "READ_ONLY"

    mod2, perm2, safety2, _acc2 = resolve_tool_auth(
        "analyze_structured_metrics",
        feature_flags={"ai_unified_tool_registry_v1": True},
        fallback_module="dashboard",
        fallback_permission_key="ai.tools.dashboard.read",
    )
    assert mod2 == "analytics"
    assert perm2 == "ai.tools.analytics.read"
    assert safety2 == "READ_ONLY"

    # Chat-only tools stay on their fallbacks even with the flag on.
    mod3, perm3, _, _ = resolve_tool_auth(
        "get_dashboard_summary",
        feature_flags={"ai_unified_tool_registry_v1": True},
        fallback_module="dashboard",
        fallback_permission_key="ai.tools.dashboard.read",
    )
    assert mod3 == "dashboard"
    assert perm3 == "ai.tools.dashboard.read"


@pytest.mark.asyncio
async def test_agent_gate_uses_shared_permission_when_flag_on(db_session_integration, monkeypatch):
    """Flag ON overlays analytics.read; an explicit False on that key blocks (dashboard.read alone is not enough)."""
    from app.modules.ai_tool.agent.catalog import AGENT_TOOLS, AgentContext, check_gate

    db = db_session_integration
    _use_test_session(monkeypatch, db)
    tenant, _admin, _ = await create_admin_tenant_with_user(db)
    tool = AGENT_TOOLS["analyze_structured_metrics"]

    # Flag OFF: catalog gate stays dashboard.read — explicit analytics deny does not apply.
    tenant.feature_flags = {**(tenant.feature_flags or {}), "ai_unified_tool_registry_v1": False}
    await db.flush()
    denied_analytics = await _role_user(
        db,
        tenant,
        role_name="no-analytics",
        permissions={
            "ai.read": True,
            "ai.tools.dashboard.read": True,
            "ai.tools.analytics.read": False,
        },
    )
    ctx_off = AgentContext(
        db=db, tenant=tenant, user=denied_analytics, session_id=1, message_id=None, request_id="off"
    )
    ok_off, _ = await check_gate(ctx_off, "analyze_structured_metrics", tool.gate)
    assert ok_off is True

    # Flag ON: shared ERP_TOOL_SPECS key wins → analytics.read False blocks.
    tenant.feature_flags = {**(tenant.feature_flags or {}), "ai_unified_tool_registry_v1": True}
    await db.flush()
    ctx_on = AgentContext(
        db=db, tenant=tenant, user=denied_analytics, session_id=1, message_id=None, request_id="on"
    )
    ok_on, reason = await check_gate(ctx_on, "analyze_structured_metrics", tool.gate)
    assert ok_on is False
    assert reason

    analytics_ok = await _role_user(
        db,
        tenant,
        role_name="analytics",
        permissions={"ai.read": True, "ai.tools.analytics.read": True},
    )
    ctx_ok = AgentContext(
        db=db, tenant=tenant, user=analytics_ok, session_id=1, message_id=None, request_id="ok"
    )
    ok_an, _ = await check_gate(ctx_ok, "analyze_structured_metrics", tool.gate)
    assert ok_an is True


@pytest.mark.asyncio
async def test_readonly_ai_user_blocked_from_write_mcp_tools(db_session_integration, monkeypatch):
    db = db_session_integration
    _use_test_session(monkeypatch, db)
    tenant, _admin, _ = await create_admin_tenant_with_user(db)
    reader = await _role_user(db, tenant, role_name="reader", permissions={"ai.read": True})

    for tool_name, args in (
        (
            "create_sales_inquiry",
            {"tenant_id": tenant.id, "customer_id": 1, "items": [{"sku": "A", "qty": 1}]},
        ),
        (
            "process_goods_receipt",
            {
                "tenant_id": tenant.id,
                "po_number": "PO-1",
                "received_items": [{"sku": "A", "qty": 1}],
                "reference_document": "R1",
            },
        ),
        (
            "create_financial_voucher",
            {
                "tenant_id": tenant.id,
                "voucher_type": "PAYMENT",
                "amount": 1.0,
                "debit_account": "Cash",
                "credit_account": "Bank",
                "voucher_date": date(2026, 1, 1),
                "narrative": "x",
            },
        ),
        (
            "create_system_task",
            {"tenant_id": tenant.id, "task_type": "echo", "payload": {}},
        ),
    ):
        out = await execute_tool_call(
            tool_name,
            args,
            context_tenant_id=tenant.id,
            user=reader,
        )
        assert out["status"] == "BLOCKED", tool_name
        assert "permission" in (out.get("message") or "").lower() or "Missing" in (out.get("message") or "")


@pytest.mark.asyncio
async def test_explicit_merch_write_reaches_approval_gate(db_session_integration, monkeypatch):
    db = db_session_integration
    _use_test_session(monkeypatch, db)
    tenant, _admin, _ = await create_admin_tenant_with_user(db)
    writer = await _role_user(
        db,
        tenant,
        role_name="merch_writer",
        permissions={"ai.read": True, "ai.tools.merch.write": True},
    )
    out = await execute_tool_call(
        "create_sales_inquiry",
        {"tenant_id": tenant.id, "customer_id": 1, "items": [{"sku": "A", "qty": 1}]},
        context_tenant_id=tenant.id,
        user=writer,
    )
    # Permission passed; human approval still required for COMMIT_REQUIRED.
    assert out["status"] == "APPROVAL_REQUIRED"


@pytest.mark.asyncio
async def test_tenant_max_safety_blocks_draft_mcp_tool(db_session_integration, monkeypatch):
    db = db_session_integration
    _use_test_session(monkeypatch, db)
    tenant, admin, _ = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {**(tenant.feature_flags or {}), "ai_max_safety_class": "READ_ONLY"}
    await db.flush()
    out = await execute_tool_call(
        "generate_forecast",
        {"tenant_id": tenant.id, "target_variable": "sales_trend"},
        context_tenant_id=tenant.id,
        user=admin,
    )
    assert out["status"] == "BLOCKED"
    assert "safety" in (out.get("message") or "").lower()


@pytest.mark.asyncio
async def test_mcp_heavy_rate_limit_blocks_second_call(db_session_integration, monkeypatch):
    db = db_session_integration
    _use_test_session(monkeypatch, db)
    tenant, admin, _ = await create_admin_tenant_with_user(db)
    monkeypatch.setattr(get_settings(), "ai_rate_limit_heavy_per_window", 1)
    monkeypatch.setattr(get_settings(), "ai_rate_limit_window_seconds", 60)

    args = {"tenant_id": tenant.id, "customer_id": 1, "items": [{"sku": "A", "qty": 1}]}
    first = await execute_tool_call(
        "create_sales_inquiry",
        args,
        context_tenant_id=tenant.id,
        user=admin,
    )
    # Admin passes permission; first call hits approval or simulation gate.
    assert first["status"] in {"APPROVAL_REQUIRED", "SIMULATION", "DRAFT_CREATED", "SUCCESS"}

    second = await execute_tool_call(
        "create_sales_inquiry",
        args,
        context_tenant_id=tenant.id,
        user=admin,
    )
    assert second["status"] == "BLOCKED"
    assert "rate limit" in (second.get("message") or "").lower()


@pytest.mark.asyncio
async def test_cross_tenant_still_blocked(db_session_integration, monkeypatch):
    db = db_session_integration
    _use_test_session(monkeypatch, db)
    tenant_a, user_a, _ = await create_admin_tenant_with_user(db)
    tenant_b, _user_b, _ = await create_admin_tenant_with_user(db)
    out = await execute_tool_call(
        "search_unstructured_context",
        {"tenant_id": tenant_b.id, "query": "late shipments", "domain": "merch"},
        context_tenant_id=tenant_a.id,
        user=user_a,
    )
    assert out["status"] == "BLOCKED"

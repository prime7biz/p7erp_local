"""Wave 3 platform guards: L4 stays simulation; registries stay allowlisted; Celery AI jobs registered.

Does not unify registries yet — that is a later Wave 3 slice. This pack blocks accidental
real ERP writes through MCP adapters and documents the three tool surfaces.
"""

from __future__ import annotations

from datetime import date

import pytest

from app.common.celery_app import celery_app
from app.modules.ai_tool.agent import catalog as agent_catalog
from app.modules.ai_tool.tool_registry import REGISTRY as LEGACY_CHAT_TOOLS
from app.modules.mcp_server import erp_backend
from app.modules.ai_tool.erp_tools.executor import ErpToolCommitBlocked, assert_simulation_only, describe_execution_mode
from app.modules.ai_tool.erp_tools.registry import ERP_TOOL_SPECS, commit_required_names
from app.modules.mcp_server.safety import TOOL_SAFETY, effective_tool_safety
from app.modules.mcp_server.tools import TOOL_REGISTRY as MCP_TOOLS


# MCP tools that would write ERP money/stock/sales if they were ever made real.
MCP_L4_WRITE_TOOLS = frozenset(
    {"create_sales_inquiry", "create_financial_voucher", "process_goods_receipt"}
)


def test_three_ai_tool_surfaces_are_documented():
    """Inventory guard: chat keyword tools, agent tools, and MCP tools remain separate allowlists."""
    assert len(LEGACY_CHAT_TOOLS) >= 10
    assert len(agent_catalog.AGENT_TOOLS) >= 10
    assert len(MCP_TOOLS) >= 3
    # Agent mode must not expose MCP write names (model-visible tools are read-only).
    assert MCP_L4_WRITE_TOOLS.isdisjoint(agent_catalog.AGENT_TOOLS)


@pytest.mark.asyncio
async def test_mcp_write_adapters_always_simulation():
    """Hard gate for Wave 4: ERP backend write adapters must stay previews until unified approvals exist."""
    inquiry = await erp_backend.create_sales_inquiry(
        tenant_id=1, customer_id=1, items=[{"sku": "X", "qty": 1}], raw_notes="wave3"
    )
    voucher = await erp_backend.create_financial_voucher(
        tenant_id=1,
        voucher_type="PAYMENT",
        amount=1.0,
        debit_account="Cash",
        credit_account="Bank",
        voucher_date=date(2026, 1, 1),
        narrative="wave3",
    )
    grn = await erp_backend.process_goods_receipt(
        tenant_id=1,
        po_number="PO-1",
        received_items=[{"sku": "X", "qty": 1}],
        reference_document="REF",
    )
    for row in (inquiry, voucher, grn):
        assert row["status"] == "SIMULATION"
        assert row.get("simulation") is True
        assert row.get("committed") is False
        assert "SIMULATION" in row.get("message", "")


def test_mcp_write_tools_are_commit_required_class():
    for name in MCP_L4_WRITE_TOOLS:
        assert name in MCP_TOOLS
        assert TOOL_SAFETY[name] == "COMMIT_REQUIRED"
        assert effective_tool_safety(name, {}) == "COMMIT_REQUIRED"


def test_legacy_chat_registry_has_no_commit_required():
    """Keyword chat tools must not jump to COMMIT_REQUIRED without the Wave 4 approval path."""
    commit = [n for n, t in LEGACY_CHAT_TOOLS.items() if t.safety_class == "COMMIT_REQUIRED"]
    assert commit == []


def test_wave2_celery_ai_jobs_registered():
    """P2-3: scheduled AI jobs stay registered on the Celery app."""
    assert "governed_ai.exception_scan_daily" in celery_app.tasks
    assert "ai.embedding_reindex_stale" in celery_app.tasks
    assert "ai.knowledge_embed_document" in celery_app.tasks
    assert "ai.completion_forecast_mirror_daily" in celery_app.tasks
    assert "ai.scorecard_roll_daily" in celery_app.tasks


def test_erp_tool_specs_cover_mcp_commit_tools():
    """P2-1 shim: shared ErpToolSpec is the checked source for MCP L4 names."""
    assert commit_required_names() == MCP_L4_WRITE_TOOLS
    for name in MCP_L4_WRITE_TOOLS:
        spec = ERP_TOOL_SPECS[name]
        assert spec.safety_class == "COMMIT_REQUIRED"
        assert spec.requires_artifact is True
        assert TOOL_SAFETY[name] == spec.safety_class
        mode = describe_execution_mode(name)
        assert mode["execution_mode"] == "simulation"
        assert mode["committed"] is False
        with pytest.raises(ErpToolCommitBlocked):
            assert_simulation_only(name)


def test_unified_registry_flag_strict_default_off():
    from app.common.tenant_feature_keys import (
        AI_UNIFIED_TOOL_REGISTRY_V1,
        DEFAULT_ON_FEATURE_FLAGS,
        is_ai_unified_tool_registry_v1_enabled,
    )

    assert AI_UNIFIED_TOOL_REGISTRY_V1 not in DEFAULT_ON_FEATURE_FLAGS
    assert is_ai_unified_tool_registry_v1_enabled({}) is False
    assert is_ai_unified_tool_registry_v1_enabled({AI_UNIFIED_TOOL_REGISTRY_V1: "true"}) is False
    assert is_ai_unified_tool_registry_v1_enabled({AI_UNIFIED_TOOL_REGISTRY_V1: True}) is True


def test_unified_registry_flag_off_keeps_tool_safety_behaviour():
    """Flag OFF: safety comes from TOOL_SAFETY (byte-identical path for known tools)."""
    from app.modules.mcp_server.safety import check_commit_allowed, get_tool_safety_class

    for name in MCP_L4_WRITE_TOOLS:
        assert get_tool_safety_class(name, feature_flags={}) == "COMMIT_REQUIRED"
        assert get_tool_safety_class(name, feature_flags=None) == TOOL_SAFETY[name]
        ok, msg = check_commit_allowed(tool_name=name, arguments={}, feature_flags={})
        assert ok is False
        assert msg and "approval" in msg.lower()


def test_unified_registry_flag_on_uses_erp_tool_specs():
    from app.common.tenant_feature_keys import AI_UNIFIED_TOOL_REGISTRY_V1
    from app.modules.mcp_server.safety import (
        artifact_commit_tool_names,
        check_commit_allowed,
        get_tool_safety_class,
    )

    flags = {AI_UNIFIED_TOOL_REGISTRY_V1: True}
    for name in MCP_L4_WRITE_TOOLS:
        assert get_tool_safety_class(name, feature_flags=flags) == ERP_TOOL_SPECS[name].safety_class
    assert artifact_commit_tool_names(feature_flags=flags) == commit_required_names()
    # Unknown static COMMIT tool (not in ErpToolSpec) is refused when flag ON.
    TOOL_SAFETY["__test_orphan_commit__"] = "COMMIT_REQUIRED"
    try:
        ok, msg = check_commit_allowed(
            tool_name="__test_orphan_commit__", arguments={}, feature_flags=flags
        )
        assert ok is False
        assert msg and "unified ErpToolSpec registry" in msg
    finally:
        TOOL_SAFETY.pop("__test_orphan_commit__", None)


def test_unified_registry_flag_on_keeps_commit_when_spec_demoted(monkeypatch):
    """SEC-P2-1-01: demoting ErpToolSpec must not skip human approval."""
    from app.common.tenant_feature_keys import AI_UNIFIED_TOOL_REGISTRY_V1
    from app.modules.ai_tool.erp_tools import registry as erp_registry
    from app.modules.ai_tool.erp_tools.spec import ErpToolSpec
    from app.modules.mcp_server.safety import check_commit_allowed, get_tool_safety_class

    flags = {AI_UNIFIED_TOOL_REGISTRY_V1: True}
    name = "create_financial_voucher"
    original = ERP_TOOL_SPECS[name]
    demoted = ErpToolSpec(
        name=original.name,
        module=original.module,
        permission_key=original.permission_key,
        safety_class="READ_ONLY",
        autonomy_max=original.autonomy_max,
        requires_artifact=original.requires_artifact,
        audit_resource=original.audit_resource,
        sensitive=original.sensitive,
        erp_service=original.erp_service,
        description=original.description,
    )
    monkeypatch.setitem(erp_registry.ERP_TOOL_SPECS, name, demoted)
    assert get_tool_safety_class(name, feature_flags=flags) == "COMMIT_REQUIRED"
    ok, msg = check_commit_allowed(tool_name=name, arguments={}, feature_flags=flags)
    assert ok is False
    assert msg and "approval" in msg.lower()

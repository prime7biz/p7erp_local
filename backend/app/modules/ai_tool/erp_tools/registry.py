"""Canonical specs for MCP tools + agent/legacy chat inventory (Wave 3 closeout).

Existing MCP ``TOOL_REGISTRY`` / ``TOOL_SAFETY`` remain the runtime maps. This dictionary
is the checked source of truth for safety class + artifact requirements so L4 cannot be
turned on by editing only ``erp_backend.py``.

``merged_specs()`` overlays legacy chat + agent tools as READ_ONLY/DRAFT entries, then
lets ``ERP_TOOL_SPECS`` win on name collision so commit-class tools stay authoritative.
Each row carries ``surfaces`` (agent / keyword / mcp); dispatch paths stay separate.
"""

from __future__ import annotations

from dataclasses import replace

from app.modules.ai_tool.erp_tools.spec import ErpToolSpec, SafetyClass

_MCP = frozenset({"mcp"})
_AGENT = frozenset({"agent"})
_KEYWORD = frozenset({"keyword"})


ERP_TOOL_SPECS: dict[str, ErpToolSpec] = {
    "create_sales_inquiry": ErpToolSpec(
        name="create_sales_inquiry",
        module="merch",
        # Write keys are reserved for L4; not registered in Roles UI until P3-1.
        permission_key="ai.tools.merch.write",
        safety_class="COMMIT_REQUIRED",
        autonomy_max=3,
        requires_artifact=True,
        audit_resource="sales_inquiry",
        sensitive=False,
        erp_service="app.modules.mcp_server.erp_backend.create_sales_inquiry",
        domain_permission_key="merch.access",
        description="Draft sales inquiry (simulation unless ai_l4_draft_inquiry_v1 is on).",
        surfaces=_MCP,
    ),
    "create_financial_voucher": ErpToolSpec(
        name="create_financial_voucher",
        module="finance",
        permission_key="ai.tools.finance.write",
        safety_class="COMMIT_REQUIRED",
        autonomy_max=3,
        requires_artifact=True,
        audit_resource="voucher",
        sensitive=True,
        erp_service="app.modules.mcp_server.erp_backend.create_financial_voucher",
        domain_permission_key="finance.access",
        description="Preview a financial voucher (simulation; never posts).",
        surfaces=_MCP,
    ),
    "process_goods_receipt": ErpToolSpec(
        name="process_goods_receipt",
        module="inventory",
        permission_key="ai.tools.inventory.write",
        safety_class="COMMIT_REQUIRED",
        autonomy_max=3,
        requires_artifact=True,
        audit_resource="goods_receipt",
        sensitive=False,
        erp_service="app.modules.mcp_server.erp_backend.process_goods_receipt",
        domain_permission_key="inventory.access",
        description="Preview a goods receipt (simulation; no stock movement).",
        surfaces=_MCP,
    ),
    # Non-commit MCP tools (must stay aligned with mcp_server.safety.TOOL_SAFETY).
    "search_unstructured_context": ErpToolSpec(
        name="search_unstructured_context",
        module="knowledge",
        permission_key="ai.tools.knowledge.read",
        safety_class="READ_ONLY",
        autonomy_max=5,
        requires_artifact=False,
        audit_resource="unstructured_search",
        sensitive=False,
        erp_service="app.modules.ai_tool.retrieval.unstructured_search.search_unstructured_context",
        description="Tenant-safe semantic search over notes, follow-ups, and knowledge.",
        surfaces=_MCP,
    ),
    "analyze_structured_metrics": ErpToolSpec(
        name="analyze_structured_metrics",
        module="analytics",
        permission_key="ai.tools.analytics.read",
        safety_class="READ_ONLY",
        autonomy_max=5,
        requires_artifact=False,
        audit_resource="structured_metrics",
        sensitive=False,
        erp_service="app.modules.ai_tool.analysis.registry.run_analysis",
        description="Run a tenant-scoped structured analysis pipeline.",
        surfaces=_MCP,
    ),
    "generate_forecast": ErpToolSpec(
        name="generate_forecast",
        module="forecast",
        permission_key="ai.tools.forecast.read",
        safety_class="DRAFT_ONLY",
        autonomy_max=4,
        requires_artifact=False,
        audit_resource="forecast_run",
        sensitive=False,
        erp_service="app.modules.ai_tool.forecast.job_manager.run_forecast_for_mcp",
        description="Generate a draft forecast run (persisted for polling; not a commit).",
        surfaces=_MCP,
    ),
    "create_system_task": ErpToolSpec(
        name="create_system_task",
        module="automation",
        permission_key="ai.tools.automation.write",
        # Static class is DRAFT_ONLY; approval_gated task types elevate via effective_tool_safety.
        safety_class="DRAFT_ONLY",
        autonomy_max=3,
        requires_artifact=False,
        audit_resource="system_task",
        sensitive=False,
        erp_service="app.modules.ai_tool.tasks.executor.execute_system_task_inline",
        description="Create an automation task; approval-gated types need human approval fields.",
        surfaces=_MCP,
    ),
}


def _agent_read_specs() -> dict[str, ErpToolSpec]:
    """Map chat-agent tools into ErpToolSpec (READ_ONLY). Lazy import avoids cycles."""
    from app.modules.ai_tool.agent.catalog import AGENT_TOOLS

    out: dict[str, ErpToolSpec] = {}
    for name, tool in AGENT_TOOLS.items():
        gate = tool.gate
        out[name] = ErpToolSpec(
            name=name,
            module=gate.module,
            permission_key=gate.permission_key,
            safety_class="READ_ONLY",
            autonomy_max=5,
            requires_artifact=False,
            audit_resource=f"agent.{name}",
            sensitive=gate.module in {"finance", "hr"},
            erp_service=f"app.modules.ai_tool.agent.catalog.AGENT_TOOLS[{name!r}]",
            domain_permission_key=(gate.access_keys[0] if gate.access_keys else None),
            description=(tool.description or "")[:300],
            surfaces=_AGENT,
        )
    return out


def _legacy_chat_specs() -> dict[str, ErpToolSpec]:
    """Map keyword-chat REGISTRY tools into ErpToolSpec. Lazy import avoids cycles."""
    from app.modules.ai_tool.tool_registry import REGISTRY

    out: dict[str, ErpToolSpec] = {}
    for name, tool in REGISTRY.items():
        out[name] = ErpToolSpec(
            name=name,
            module=tool.source_area,
            permission_key=tool.permission_key,
            safety_class=tool.safety_class,  # type: ignore[arg-type]
            autonomy_max=5 if tool.is_read_only else 3,
            requires_artifact=False,
            audit_resource=f"legacy.{name}",
            sensitive=tool.source_area in {"finance", "hr", "payroll"},
            erp_service=f"app.modules.ai_tool.tool_registry.REGISTRY[{name!r}]",
            description=f"Legacy keyword-chat tool ({tool.source_area}).",
            surfaces=_KEYWORD,
        )
    return out


def merged_specs() -> dict[str, ErpToolSpec]:
    """Precedence: ERP_TOOL_SPECS (MCP) > AGENT_TOOLS > legacy chat REGISTRY.

    Surfaces are unioned across sources so overlapping names keep agent+keyword+mcp tags
    while ERP metadata (safety/permission) still wins on collision.
    """
    merged: dict[str, ErpToolSpec] = {}
    for name, spec in _legacy_chat_specs().items():
        merged[name] = spec
    for name, spec in _agent_read_specs().items():
        prev = merged.get(name)
        if prev is None:
            merged[name] = spec
        else:
            merged[name] = replace(spec, surfaces=prev.surfaces | spec.surfaces)
    for name, spec in ERP_TOOL_SPECS.items():
        prev = merged.get(name)
        if prev is None:
            merged[name] = spec
        else:
            merged[name] = replace(spec, surfaces=prev.surfaces | spec.surfaces)
    return merged


def get_spec(name: str) -> ErpToolSpec | None:
    return merged_specs().get(name)


def list_specs() -> list[ErpToolSpec]:
    return list(merged_specs().values())


def commit_required_names() -> frozenset[str]:
    return frozenset(n for n, s in ERP_TOOL_SPECS.items() if s.safety_class == "COMMIT_REQUIRED")


def names_for_surface(surface: str) -> frozenset[str]:
    """P2-1: tool names registered for one execution surface."""
    return frozenset(n for n, s in merged_specs().items() if surface in (s.surfaces or frozenset()))


def shared_spec_overlay(name: str, feature_flags: object | None) -> ErpToolSpec | None:
    """P2-1: when ``ai_unified_tool_registry_v1`` is ON, return the authoritative ERP_TOOL_SPECS row.

    Agent/legacy maps stay as fallbacks when the flag is off or the name is chat-only.
    Only tools listed in ``ERP_TOOL_SPECS`` are overlaid (not the full merged inventory).
    """
    from app.common.tenant_feature_keys import is_ai_unified_tool_registry_v1_enabled

    if not is_ai_unified_tool_registry_v1_enabled(feature_flags):
        return None
    return ERP_TOOL_SPECS.get(name)


def resolve_tool_auth(
    name: str,
    *,
    feature_flags: object | None,
    fallback_module: str,
    fallback_permission_key: str,
    fallback_safety_class: SafetyClass = "READ_ONLY",
    fallback_access_keys: tuple[str, ...] = (),
) -> tuple[str, str, SafetyClass, tuple[str, ...]]:
    """Return (module, permission_key, safety_class, access_keys) with optional shared overlay."""
    spec = shared_spec_overlay(name, feature_flags)
    if spec is None:
        return fallback_module, fallback_permission_key, fallback_safety_class, fallback_access_keys
    access = (spec.domain_permission_key,) if spec.domain_permission_key else fallback_access_keys
    return spec.module, spec.permission_key, spec.safety_class, access

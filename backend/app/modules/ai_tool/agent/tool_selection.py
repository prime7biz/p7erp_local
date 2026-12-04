"""Enterprise AI R1: permission prune + domain packs + controlled expand_domain_tools.

Sending every AGENT_TOOLS schema on each model step wastes input tokens. Permission pruning
drops tools the dual gate would block. Domain packs keep the first-step tool list focused
(8–15 tools typical). ``expand_domain_tools`` lets the model pull additional domain packs for
cross-module CEO / profitability questions without shipping the full catalog every turn.
"""

from __future__ import annotations

from typing import Any

from app.modules.ai_tool.agent.catalog import (
    AGENT_TOOLS,
    GATE_COMMERCIAL,
    GATE_KNOWLEDGE,
    AgentContext,
    AgentTool,
    MFG_PREDICTIVE_TOOL_NAMES,
    _commercial_module_allowed,
    check_gate,
    mfg_predictive_tools_enabled,
)
from app.modules.ai_tool.agent.enterprise_tools import enterprise_tool_enabled

# Always-available discovery + knowledge tools (when permission allows).
CORE_TOOL_NAMES: frozenset[str] = frozenset(
    {
        "expand_domain_tools",
        "search_records",
        "get_record_summary",
        "get_dashboard_summary",
        "get_pending_approvals",
        "search_help_articles",
        "search_tutorials",
        "search_notes",
    }
)

DOMAIN_PACKS: dict[str, frozenset[str]] = {
    "finance": frozenset(
        {
            "get_financial_summary",
            "finance_statement_summary",
            "get_ar_ap_due",
            "get_btb_cash_coverage",
            "get_buyer_ar_scorecard",
            "mgmt_performance_summary",
            "mfg_cash_requirement",
            "mfg_cost_at_completion",
            "get_budget_vs_actual",
            "get_cash_runway",
            "get_finance_health_score",
            "get_party_aging",
            "get_overdue_amounts",
            "get_lc_exposure",
            "get_period_close_readiness",
            "get_entity_profit",
            # Enterprise AI Phases 2-4 (flag-gated; hidden unless the tenant flag is on)
            "run_analytical_query",
            "get_cash_ladder",
            "run_whatif_scenario",
        }
    ),
    "inventory": frozenset(
        {
            "get_inventory_snapshot",
            "get_stock_valuation",
            "search_inventory_shortages",
            "stock_aging_summary",
            "search_inventory_docs",
            "get_inventory_doc_summary",
            "get_consumption_reconciliation",
            "get_stock_availability",
            "get_abc_analysis",
            "get_low_stock",
            "get_style_control",
            "get_budget_watchlist",
            "get_material_variance",
        }
    ),
    "production": frozenset(
        {
            "get_production_summary",
            "get_mfg_capacity",
            "prod_control_floor_board",
            "search_production_issues",
            "get_start_readiness",
            "run_bounded_optimize",
            "get_completion_forecast",
            "mfg_delivery_forecast",
            "mfg_bottlenecks",
            "mfg_supplier_lateness",
            "get_line_loading",
            "get_order_readiness",
            "get_empirical_efficiency",
            "get_mfg_anomalies",
            "get_crew_gap_ot",
        }
    ),
    "merch": frozenset(
        {
            "search_sales_orders",
            "get_order_risk",
            "search_quotations",
            "get_quotation_summary",
            "suggest_bom_from_similar_style",
            "suggest_items_for_bom_line",
            "suggest_vendor_for_item",
            "suggest_orders_with_shortage",
            "get_order_tna_heatmap",
            "get_customer_360",
            "get_merch_control_tower",
            "get_costing_variance",
        }
    ),
    "commercial": frozenset(
        {
            "search_commercial",
            "get_commercial_summary",
            "get_lc_discrepancy",
            "get_btb_cash_coverage",
            "get_vendor_scorecard",
            "search_repeated_late_vendors",
            "get_pi_outstanding",
            "get_ci_outstanding",
        }
    ),
    "hr": frozenset(
        {
            "get_salary_cost",
            "get_employee_ops_summary",
            "get_daily_attendance_manpower",
            "get_smv_ratios",
        }
    ),
    "calendar": frozenset(
        {
            "calendar_summary",
            "calendar_impact",
            "analyze_structured_metrics",
        }
    ),
}

DOMAIN_ALIASES: dict[str, str] = {
    "fin": "finance",
    "money": "finance",
    "cash": "finance",
    "stock": "inventory",
    "warehouse": "inventory",
    "rm": "inventory",
    "mfg": "production",
    "manufacturing": "production",
    "sewing": "production",
    "orders": "merch",
    "style": "merch",
    "quotation": "merch",
    "lc": "commercial",
    "btb": "commercial",
    "export": "commercial",
    "payroll": "hr",
    "people": "hr",
}


def normalize_domain(name: str | None) -> str | None:
    raw = (name or "").strip().lower()
    if not raw:
        return None
    raw = DOMAIN_ALIASES.get(raw, raw)
    if raw in DOMAIN_PACKS:
        return raw
    return None


def list_domain_pack_names() -> list[str]:
    return sorted(DOMAIN_PACKS.keys())


_PROMPT_DOMAIN_HINTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("finance", ("finance", "cash", "receivable", "payable", "budget", "profit", "p&l", "ledger", "voucher", "debtor", "creditor", "runway", "health score")),
    ("inventory", ("stock", "inventory", "warehouse", "shortage", "grn", "material", "availability")),
    ("production", ("production", "capacity", "sewing", "bottleneck", "smv", "floor", "line plan", "forecast", "efficiency")),
    ("merch", ("order", "quotation", "style", "buyer", "bom", "sample", "tna")),
    ("commercial", (" lc", "btb", "export", "commercial", "shipment", "master contract", "proforma")),
    ("hr", ("salary", "payroll", "employee", "attendance", "manpower")),
    ("calendar", ("calendar", "this week", "schedule")),
)


def infer_domains_from_prompt(prompt: str) -> list[str]:
    """Pre-activate domain packs from simple prompt keywords (still permission-filtered)."""
    p = f" {(prompt or '').strip().lower()} "
    found: list[str] = []
    for domain, keys in _PROMPT_DOMAIN_HINTS:
        if any(k in p for k in keys):
            found.append(domain)
    return found


async def permitted_agent_tools(ctx: AgentContext) -> list[AgentTool]:
    """Tools this user may call under the current tenant flags (order matches AGENT_TOOLS)."""
    show_mfg = mfg_predictive_tools_enabled(ctx.tenant)
    commercial_ok: bool | None = None
    out: list[AgentTool] = []
    for tool in AGENT_TOOLS.values():
        if tool.name == "expand_domain_tools":
            # Discovery meta-tool is always offered when the catalog includes it; gate is knowledge.
            allowed, _reason = await check_gate(ctx, tool.name, tool.gate)
            if allowed:
                out.append(tool)
            continue
        if not show_mfg and tool.name in MFG_PREDICTIVE_TOOL_NAMES:
            continue
        if not enterprise_tool_enabled(tool.name, ctx.tenant):
            continue
        allowed, _reason = await check_gate(ctx, tool.name, tool.gate)
        if not allowed:
            continue
        if tool.gate is GATE_COMMERCIAL:
            if commercial_ok is None:
                commercial_ok = await _commercial_module_allowed(ctx)
            if not commercial_ok:
                continue
        out.append(tool)
    return out


async def permitted_tools_for_domains(
    ctx: AgentContext,
    domains: list[str] | None = None,
    *,
    include_core: bool = True,
) -> list[AgentTool]:
    """Permission-filtered tools limited to core + selected domain packs."""
    allowed = await permitted_agent_tools(ctx)
    allowed_by_name = {t.name: t for t in allowed}
    selected: set[str] = set()
    if include_core:
        selected |= CORE_TOOL_NAMES
    for d in domains or []:
        key = normalize_domain(d)
        if key:
            selected |= DOMAIN_PACKS[key]
    # Always keep expand_domain_tools when permitted so the model can widen scope.
    selected.add("expand_domain_tools")
    out: list[AgentTool] = []
    for tool in AGENT_TOOLS.values():
        if tool.name in selected and tool.name in allowed_by_name:
            out.append(allowed_by_name[tool.name])
    return out


def _openai_specs(tools: list[AgentTool]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.parameters,
            },
        }
        for tool in tools
    ]


async def permitted_openai_tool_specs(
    ctx: AgentContext,
    *,
    domains: list[str] | None = None,
    full_catalog: bool = False,
) -> list[dict[str, Any]]:
    """OpenAI-compatible tool specs for the agent loop.

    Default: core + optional domain packs (focused). Pass ``full_catalog=True`` only as a
    fallback when the focused list is empty.
    """
    if full_catalog:
        return _openai_specs(await permitted_agent_tools(ctx))
    tools = await permitted_tools_for_domains(ctx, domains or [], include_core=True)
    if not tools:
        tools = await permitted_agent_tools(ctx)
    return _openai_specs(tools)


async def expand_domain_tools_handler(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    """Meta-tool: list or activate extra domain packs for this turn (permission-filtered)."""
    raw_domains = args.get("domains") or args.get("domain") or []
    if isinstance(raw_domains, str):
        raw_domains = [raw_domains]
    requested = [normalize_domain(str(d)) for d in raw_domains]
    requested_ok = [d for d in requested if d]
    unknown = [str(d) for d in (args.get("domains") or args.get("domain") or []) if not normalize_domain(str(d))]
    if isinstance(args.get("domains") or args.get("domain"), str):
        unknown = [] if requested_ok else [str(args.get("domains") or args.get("domain"))]

    available = []
    for name in list_domain_pack_names():
        tools = await permitted_tools_for_domains(ctx, [name], include_core=False)
        # exclude expand itself from count
        names = [t.name for t in tools if t.name != "expand_domain_tools"]
        if names:
            available.append({"domain": name, "tool_count": len(names), "tools": names})

    activated_tools: list[str] = []
    if requested_ok:
        tools = await permitted_tools_for_domains(ctx, requested_ok, include_core=False)
        activated_tools = [t.name for t in tools if t.name != "expand_domain_tools"]

    summary = (
        f"Available domain packs: {', '.join(d['domain'] for d in available) or 'none'}."
        + (
            f" Activated {len(activated_tools)} tool(s) for: {', '.join(requested_ok)}."
            if requested_ok
            else " Pass domains to activate extra tools for this investigation."
        )
    )
    return {
        "status": "OK",
        "summary": summary,
        "data": {
            "llm_summary": summary,
            "available_domains": available,
            "activated_domains": requested_ok,
            "activated_tools": activated_tools,
            "unknown_domains": unknown,
            "ui_blocks": [],
        },
    }

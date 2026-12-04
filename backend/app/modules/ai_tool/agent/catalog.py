"""Read-only ERP tools the agent model may call, each behind the caller's own permissions.

Every call is checked twice:
1. ``evaluate_ai_safety_for_user`` (tenant AI flags, ``AiPermissionPolicy`` rows and the ``ai.tools.*`` key,
   which is fail-closed for finance / HR / payroll even when RBAC enforcement is off), and
2. ``can_access_module`` for each ERP module the tool reads (only denies in enforced RBAC mode).

``tenant_id`` always comes from the signed-in session; any ``tenant_id`` the model sends is dropped.
Tools not listed here (including every write tool) do not exist for the model.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Tenant, User
from app.modules.ai_tool.policy_eval import evaluate_ai_safety_for_user
from app.modules.ai_tool.screen_context import can_access_module, resolve_screen_context_nested

MAX_FOCUS_CHARS = 300
MAX_AGENT_FINANCE_FACTS = 40
FINANCE_REPORTS = (
    "trial_balance",
    "balance_sheet",
    "profit_loss",
    "cash_flow_monthly",
    "funds_flow_monthly",
    "ratio_analysis",
    "budget_analytics",
    "expense_analysis",
    "control_tower",
    "mgmt_performance",
)


@dataclass
class AgentContext:
    db: AsyncSession
    tenant: Tenant
    user: User
    session_id: int | None
    message_id: int | None
    request_id: str
    _gate_cache: dict[tuple, tuple[bool, str | None]] = field(default_factory=dict)


@dataclass(frozen=True)
class Gate:
    """One permission requirement: AI policy ``module`` + ``ai.tools.*`` key + ERP module access keys."""

    module: str
    permission_key: str
    access_keys: tuple[str, ...] = ()


async def check_gate(ctx: AgentContext, tool_name: str, gate: Gate) -> tuple[bool, str | None]:
    from app.modules.ai_tool.erp_tools.registry import resolve_tool_auth

    module, permission_key, safety_class, access_keys = resolve_tool_auth(
        tool_name,
        feature_flags=ctx.tenant.feature_flags,
        fallback_module=gate.module,
        fallback_permission_key=gate.permission_key,
        fallback_safety_class="READ_ONLY",
        fallback_access_keys=gate.access_keys,
    )
    # Cache on effective auth, not only the static Gate (flag overlay can change the key).
    key = (tool_name, module, permission_key, safety_class, access_keys)
    if key in ctx._gate_cache:
        return ctx._gate_cache[key]
    ok, reason = await evaluate_ai_safety_for_user(
        ctx.db,
        user=ctx.user,
        tenant=ctx.tenant,
        tool_name=tool_name,
        module=module,
        safety_class=safety_class,
        permission_key=permission_key,
    )
    if ok:
        for access_key in access_keys:
            if not await can_access_module(ctx.db, ctx.tenant, ctx.user, access_key):
                ok, reason = False, "No access to this ERP module."
                break
    ctx._gate_cache[key] = (ok, reason)
    return ok, reason


async def gate_allowed(ctx: AgentContext, tool_name: str, gate: Gate) -> bool:
    return (await check_gate(ctx, tool_name, gate))[0]


GATE_DASHBOARD = Gate("dashboard", "ai.tools.dashboard.read")
GATE_ORDERS = Gate("orders", "ai.tools.orders.read", ("merch.access",))
GATE_INVENTORY = Gate("inventory", "ai.tools.inventory.read", ("inventory.access",))
GATE_PRODUCTION = Gate("manufacturing", "ai.tools.production.read", ("production.access",))
GATE_FINANCE = Gate("finance", "ai.tools.finance.read", ("finance.access",))
GATE_HR = Gate("hr", "ai.tools.hr.read", ("hr.access",))
GATE_PAYROLL = Gate("hr", "ai.tools.payroll.read", ("hr.access",))
GATE_BOM = Gate("merch", "ai.tools.inventory.read", ("merch.access",))
GATE_SHORTAGE = Gate("merch", "ai.tools.inventory.read", ("merch.access", "inventory.access"))
GATE_KNOWLEDGE = Gate("knowledge", "ai.tools.knowledge.read")
# A4: AI policy only — module access is merch.access OR trade.access (when trade enabled).
GATE_COMMERCIAL = Gate("orders", "ai.tools.orders.read", ())
# Manufacturing Intelligence Phase 4 (plan 15 section 17.7): predictive read tools.
GATE_MFG_PRED = Gate("manufacturing", "ai.tools.production.read", ("production.access", "production.planning.read"))
MFG_PREDICTIVE_TOOL_NAMES = frozenset({"mfg_delivery_forecast", "mfg_bottlenecks", "mfg_supplier_lateness"})


async def _commercial_module_allowed(ctx: AgentContext) -> bool:
    """Allow commercial tools when the user has merch.access, or trade.access while Trade is on."""
    if await can_access_module(ctx.db, ctx.tenant, ctx.user, "merch.access"):
        return True
    flags = getattr(ctx.tenant, "feature_flags", None) or {}
    if flags.get("trade_enabled") is False:
        return False
    return await can_access_module(ctx.db, ctx.tenant, ctx.user, "trade.access")

# Kinds the record search / record summary tools can return, and who may see each.
SEARCH_KIND_GATES: dict[str, Gate] = {
    "customer": GATE_ORDERS,
    "order": GATE_ORDERS,
    "quotation": GATE_ORDERS,
    "inquiry": GATE_ORDERS,
    "purchase_order": GATE_INVENTORY,
    "item": GATE_INVENTORY,
    "vendor": GATE_INVENTORY,
    "voucher": GATE_FINANCE,
    "employee": GATE_HR,
}
RECORD_TYPE_GATES: dict[str, Gate] = {
    "order": GATE_ORDERS,
    "customer": GATE_ORDERS,
    "style": GATE_ORDERS,
    "inquiry": GATE_ORDERS,
    "quotation": GATE_ORDERS,
    "proforma_invoice": GATE_ORDERS,
    "master_contract": GATE_ORDERS,
    "btb_lc": GATE_ORDERS,
    "voucher": GATE_FINANCE,
    "employee": GATE_HR,
    "purchase_order": GATE_INVENTORY,
    "goods_receiving": GATE_INVENTORY,
    "delivery_challan": GATE_INVENTORY,
}
ANALYSIS_GATES: dict[str, Gate] = {
    "margin": GATE_ORDERS,
    "costing": GATE_ORDERS,
    "order_risk": GATE_ORDERS,
    "tna_delay": GATE_ORDERS,
    "inventory_variance": GATE_INVENTORY,
    "wastage": GATE_PRODUCTION,
    "finance_exceptions": GATE_FINANCE,
}
UNSTRUCTURED_DOMAINS = ("merch", "logistics", "hr", "knowledge")

ToolHandler = Callable[[AgentContext, dict[str, Any]], Awaitable[dict[str, Any]]]


@dataclass(frozen=True)
class AgentTool:
    name: str
    description: str
    parameters: dict[str, Any]
    gate: Gate
    handler: ToolHandler


def _focus(args: dict[str, Any], key: str = "focus") -> str:
    return str(args.get(key) or "").strip()[:MAX_FOCUS_CHARS]


def source_gate(source_module: str) -> Gate:
    """Gate for text indexed from a source module: its ``ai.tools.*`` key (fail-closed for finance / HR)
    plus the ERP module access key, so it does not depend on RBAC enforce mode or per-chunk keys."""
    from app.modules.ai_tool.retrieval.source_registry import (
        module_access_key_for_source,
        permission_key_for_module,
    )

    access = module_access_key_for_source(source_module)
    return Gate("dashboard", permission_key_for_module(source_module), (access,) if access else ())


async def _include_flags(ctx: AgentContext, tool_name: str) -> dict[str, bool]:
    return {
        "include_finance": await gate_allowed(ctx, tool_name, GATE_FINANCE),
        "include_hr": await gate_allowed(ctx, tool_name, GATE_HR),
        "include_inventory": await gate_allowed(ctx, tool_name, GATE_INVENTORY),
    }


# ---- handlers -------------------------------------------------------------------------------


async def _expand_domain_tools(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.agent.tool_selection import expand_domain_tools_handler

    return await expand_domain_tools_handler(ctx, args)


async def _search_records(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.global_search.service import SEARCH_KINDS, search_records

    query = _focus(args, "query")
    if len(query) < 2:
        return {"summary": "Give at least 2 characters to search for.", "data": {"groups": []}}
    raw_kinds = args.get("kinds")
    kinds = {k for k in raw_kinds if k in SEARCH_KINDS} if isinstance(raw_kinds, list) and raw_kinds else None

    async def _kind_allowed(kind: str) -> bool:
        gate = SEARCH_KIND_GATES.get(kind)
        return gate is not None and await gate_allowed(ctx, "search_records", gate)

    res = await search_records(
        ctx.db, tenant=ctx.tenant, user=ctx.user, query=query, limit=5, kinds=kinds, source_allowed=_kind_allowed
    )
    groups = [g.model_dump() for g in res.groups]
    citations = [
        {"label": h["title"], "href": h["href"], "record_type": h["kind"]} for g in groups for h in g["hits"]
    ]
    count = sum(len(g["hits"]) for g in groups)
    return {"summary": f"Found {count} matching record(s).", "data": {"groups": groups}, "citations": citations}


async def _get_record_summary(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    record_type = str(args.get("record_type") or "")
    try:
        record_id = int(args.get("record_id"))
    except (TypeError, ValueError):
        return {"summary": "record_id must be a number.", "data": {}}
    gate = RECORD_TYPE_GATES.get(record_type)
    not_found = {"summary": "Record not found.", "data": {"record_type": record_type, "record_id": record_id}}
    if gate is None or not await gate_allowed(ctx, "get_record_summary", gate):
        return not_found
    sc = await resolve_screen_context_nested(
        ctx.db, tenant=ctx.tenant, user=ctx.user, record_type=record_type, record_id=record_id
    )
    if sc is None:
        return not_found
    return {
        "summary": sc.summary_line(),
        "data": {"record_type": sc.record_type, "record_id": sc.record_id, "label": sc.label, "href": sc.href, "facts": sc.facts},
        "citations": [sc.citation()],
    }


async def _search_sales_orders(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.tools import search_sales_orders

    out = await search_sales_orders(ctx.db, tenant_id=ctx.tenant.id, prompt=_focus(args) or "orders")
    items = (out.get("data") or {}).get("items") or []
    out["citations"] = [
        {"label": f"Order {x['order_code']}", "href": f"/app/orders/{x['id']}", "record_type": "order"}
        for x in items
        if isinstance(x, dict) and x.get("id") and x.get("order_code")
    ][:10]
    return out


async def _pending_approvals(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.tools import search_pending_approvals

    flags = await _include_flags(ctx, "get_pending_approvals")
    return await search_pending_approvals(ctx.db, tenant_id=ctx.tenant.id, prompt=_focus(args), **flags)


async def _dashboard(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.tools import get_dashboard_summary

    flags = await _include_flags(ctx, "get_dashboard_summary")
    return await get_dashboard_summary(ctx.db, tenant_id=ctx.tenant.id, **flags)


async def _inventory_snapshot(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.tools import get_inventory_snapshot

    return await get_inventory_snapshot(ctx.db, tenant_id=ctx.tenant.id)


async def _inventory_shortages(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.tools import search_inventory_shortages

    return await search_inventory_shortages(ctx.db, tenant_id=ctx.tenant.id, prompt=_focus(args) or "shortages")


async def _production_summary(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.tools import get_production_summary

    return await get_production_summary(ctx.db, tenant_id=ctx.tenant.id)


async def _production_issues(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.tools import search_production_issues

    return await search_production_issues(ctx.db, tenant_id=ctx.tenant.id, prompt=_focus(args) or "production issues")


async def _prod_control_floor_board(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    """Read-only live floor efficiency / DHU (flag ``floor_live_monitor_v1``)."""
    from datetime import date as date_cls

    from app.common.business_date import today_local
    from app.common.tenant_feature_keys import is_floor_live_monitor_v1_enabled
    from app.modules.production.floor_monitor_service import live_board

    if not is_floor_live_monitor_v1_enabled(ctx.tenant.feature_flags):
        return {
            "summary": "Live floor board is off for this company (floor_live_monitor_v1).",
            "data": {"enabled": False},
        }
    raw = (args.get("production_date") or "").strip()
    d = date_cls.fromisoformat(raw) if raw else today_local(ctx.tenant)
    board = await live_board(ctx.db, tenant=ctx.tenant, production_date=d)
    lines = board.get("lines") or []
    low = [ln for ln in lines if float(ln.get("efficiency_pct") or 0) < 50]
    high_dhu = [ln for ln in lines if float(ln.get("dhu_pct") or 0) > 5]
    return {
        "summary": (
            f"Floor board for {d.isoformat()}: {len(lines)} lines; "
            f"{len(low)} below 50% efficiency; {len(high_dhu)} with DHU over 5%."
        ),
        "data": board,
        "citations": [{"label": "Production Control Center", "href": "/app/production/control-center"}],
    }



async def _late_vendors(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.tools import search_repeated_late_vendors

    return await search_repeated_late_vendors(ctx.db, tenant_id=ctx.tenant.id, prompt=_focus(args) or "late vendors")


async def _vendor_scorecard(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    """P1-9 / P2-4: live supplier OTD + QC scorecard (read-only)."""
    from fastapi import HTTPException

    from app.common.permissions import (
        PERMISSION_INVENTORY_VENDOR_SCORECARD_VIEW,
        assert_soft_permission_allowed,
    )
    from app.modules.ai_tool.scorecard_roll_service import summarize_vendor_rows
    from app.modules.inventory.grn_qc_service import vendor_scorecard

    try:
        await assert_soft_permission_allowed(
            ctx.db,
            ctx.user,
            ctx.tenant.id,
            permission_key=PERMISSION_INVENTORY_VENDOR_SCORECARD_VIEW,
        )
    except HTTPException:
        return {"summary": "Blocked: vendor scorecard is not available to you.", "data": {}, "blocked": True}

    days_raw = args.get("days")
    days = int(days_raw) if days_raw is not None else 90
    days = max(7, min(days, 365))
    rows = await vendor_scorecard(ctx.db, ctx.tenant.id, days=days)
    summary = summarize_vendor_rows(rows)
    top = summary.get("top_vendors") or []
    names = ", ".join(str(t.get("vendor_name") or t.get("vendor_id")) for t in top[:3]) or "none"
    return {
        "summary": (
            f"Vendor scorecard ({days}d): {summary.get('vendor_count', 0)} vendors; "
            f"{summary.get('at_risk_count', 0)} at risk, {summary.get('qc_risk_count', 0)} QC risk. "
            f"Top: {names}."
        ),
        "data": {"days": days, **summary, "rows": rows[:25]},
        "citations": [{"label": "Vendor scorecard", "href": "/app/inventory/vendor-scorecard"}],
    }


async def _buyer_ar_scorecard(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    """P1-9 / P2-5: buyer AR overdue scorecard when tenant flag is on (read-only)."""
    from datetime import date as date_cls

    from fastapi import HTTPException

    from app.common.permissions import PERMISSION_MIS_REPORT_VIEW, assert_soft_permission_allowed
    from app.common.tenant_feature_keys import is_buyer_ar_scorecard_v1_enabled
    from app.modules.ai_tool.scorecard_roll_service import summarize_buyer_payload
    from app.modules.finance.buyer_ar_scorecard_service import build_buyer_ar_scorecard

    if not is_buyer_ar_scorecard_v1_enabled(ctx.tenant.feature_flags):
        return {
            "summary": "Buyer AR scorecard is off for this company (buyer_ar_scorecard_v1).",
            "data": {"enabled": False},
        }
    try:
        await assert_soft_permission_allowed(
            ctx.db,
            ctx.user,
            ctx.tenant.id,
            permission_key=PERMISSION_MIS_REPORT_VIEW,
        )
    except HTTPException:
        return {"summary": "Blocked: buyer AR scorecard is not available to you.", "data": {}, "blocked": True}

    as_of_raw = str(args.get("as_of") or "").strip()
    as_of = date_cls.fromisoformat(as_of_raw) if as_of_raw else None
    payload = await build_buyer_ar_scorecard(ctx.db, ctx.tenant, as_of=as_of, limit=50)
    summary = summarize_buyer_payload(payload)
    top = summary.get("top_buyers") or []
    names = ", ".join(str(t.get("customer_name") or t.get("customer_id")) for t in top[:3]) or "none"
    return {
        "summary": (
            f"Buyer AR scorecard: {summary.get('buyer_count', 0)} buyers with open AR; "
            f"{summary.get('critical_count', 0)} critical, {summary.get('watch_count', 0)} watch. "
            f"Top: {names}."
        ),
        "data": summary,
        "citations": [{"label": "Buyer AR scorecard", "href": "/app/accounts/reports/buyer-ar-scorecard"}],
    }


async def _order_risk(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    """P1-9 / P1-3: open orders ranked by the order-risk score (read-only, flag order_risk_score_enabled).

    The Phase 4 forecast signal is used only when the same rule as the order-risk router allows it.
    """
    from app.common.tenant_feature_keys import is_order_risk_score_enabled
    from app.modules.merch.order_risk_service import MODEL_VERSION, build_order_risk_list
    from app.modules.merch.routers.order_risk import _use_forecast

    if not is_order_risk_score_enabled(ctx.tenant.feature_flags):
        return {
            "summary": "Order risk score is off for this company (order_risk_score_enabled).",
            "data": {"enabled": False},
        }
    try:
        limit = max(1, min(int(args.get("limit") if args.get("limit") is not None else 10), 20))
    except (TypeError, ValueError, OverflowError):
        limit = 10
    result = await build_order_risk_list(
        ctx.db,
        tenant_id=ctx.tenant.id,
        limit=limit,
        use_forecast=await _use_forecast(ctx.db, ctx.tenant, ctx.user),
    )
    items = [
        {
            "order_id": it.order_id,
            "order_code": str(it.order_code)[:80],
            "buyer_name": str(it.buyer_name)[:80] if it.buyer_name else None,
            "delivery_date": it.delivery_date.isoformat() if it.delivery_date else None,
            "days_to_delivery": it.days_to_delivery,
            "score": round(float(it.score), 2),
            "band": str(it.band).upper(),
            "reasons": [str(r)[:200] for r in (it.reasons or [])[:3]],
        }
        for it in result.items
    ]
    high = sum(1 for it in items if it["band"] == "HIGH")
    top = ", ".join(f"{it['order_code']} ({it['band'].lower()}, {it['score']:.2f})" for it in items[:3]) or "none"
    return {
        "summary": f"Order risk ({MODEL_VERSION}): {len(items)} top open orders by score, {high} high. Top: {top}.",
        "data": {"enabled": True, "model_version": MODEL_VERSION, "items": items},
        "citations": [{"label": "Order risk", "href": "/app/merchandising/control-tower"}],
    }


async def _completion_forecast(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    """P1-4: EWMA completion and shipment delay forecast (read-only, flag completion_forecast_v1).

    One order (order_id) or the open line plans in progress. Dates only when there is enough output history;
    otherwise the status says INSUFFICIENT_DATA. Other tenants' orders look like "not found".
    """
    from app.common.business_date import today_local
    from app.common.tenant_feature_keys import is_completion_forecast_v1_enabled
    from app.modules.production.completion_forecast_service import forecast_order, list_line_plan_forecasts

    if not is_completion_forecast_v1_enabled(ctx.tenant.feature_flags):
        return {
            "summary": "Completion forecast is off for this company (completion_forecast_v1).",
            "data": {"enabled": False},
        }
    as_of = today_local(ctx.tenant)
    raw_order = args.get("order_id")
    if raw_order is not None:
        # The model may send anything: reject booleans and values outside the database integer range.
        if isinstance(raw_order, bool):
            return {"summary": "order_id must be a whole number.", "data": {}}
        try:
            order_id = int(raw_order)
        except (TypeError, ValueError, OverflowError):
            return {"summary": "order_id must be a whole number.", "data": {}}
        if not 1 <= order_id <= 2_147_483_647:
            return {"summary": "Order not found.", "data": {}}
        result = await forecast_order(ctx.db, ctx.tenant, order_id, as_of=as_of)
        if result is None:
            return {"summary": "Order not found.", "data": {}}
        lines = [
            {
                "line_style_config_id": ln["line_style_config_id"],
                "status": ln["status"],
                "remaining_qty": ln["remaining_qty"],
                "daily_rate": ln["daily_rate"],
                "forecast_end_date": ln["forecast_end_date"],
                "confidence": ln["confidence"],
            }
            for ln in result["lines"][:10]
        ]
        summary = (
            f"Order {order_id} completion forecast: {result['status']}. "
            f"Forecast end {result['forecast_end_date'] or 'unknown'}, "
            f"ship target {result['shipment_target_date'] or 'unknown'}, "
            f"delay {result['delay_days'] if result['delay_days'] is not None else 'unknown'} days."
        )
        return {
            "summary": summary,
            "data": {
                "enabled": True,
                "model_version": result["model_version"],
                "order_id": order_id,
                "status": result["status"],
                "delivery_date": result["delivery_date"],
                "shipment_target_date": result["shipment_target_date"],
                "forecast_end_date": result["forecast_end_date"],
                "delay_days": result["delay_days"],
                "lines": lines,
            },
            "citations": [{"label": "Production planning", "href": "/app/production/planning"}],
        }
    result = await list_line_plan_forecasts(ctx.db, ctx.tenant.id, as_of=as_of, line_status="in_progress")
    items = [
        {
            "line_style_config_id": ln["line_style_config_id"],
            "order_id": ln["order_id"],
            "status": ln["status"],
            "remaining_qty": ln["remaining_qty"],
            "daily_rate": ln["daily_rate"],
            "forecast_end_date": ln["forecast_end_date"],
            "confidence": ln["confidence"],
        }
        for ln in result["items"][:20]
    ]
    insufficient = sum(1 for it in items if it["status"] == "INSUFFICIENT_DATA")
    return {
        "summary": (
            f"Completion forecast ({result['model_version']}): {len(items)} line plans in progress, "
            f"{insufficient} without enough output history yet."
        ),
        "data": {"enabled": True, "model_version": result["model_version"], "items": items},
        "citations": [{"label": "Production planning", "href": "/app/production/planning"}],
    }


async def _start_readiness(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    """P1-9 / P1-5: material shortage vs line-plan start (read-only, flag start_readiness_alerts_enabled).

    Same dual gate as the GET: inventory (catalog GATE_INVENTORY) plus production.planning.read.
    Quantities are included only when both gates pass.
    """
    from fastapi import HTTPException

    from app.common.business_date import tenant_today
    from app.common.permissions import assert_soft_permission_allowed
    from app.common.tenant_feature_keys import is_start_readiness_alerts_enabled
    from app.modules.inventory.start_readiness_service import (
        MODEL_VERSION,
        assess_start_readiness,
        clamp_window_days,
        readiness_payload,
    )

    if not is_start_readiness_alerts_enabled(ctx.tenant.feature_flags):
        return {
            "summary": "Start readiness is off for this company (start_readiness_alerts_enabled).",
            "data": {"enabled": False},
        }
    try:
        await assert_soft_permission_allowed(
            ctx.db,
            ctx.user,
            ctx.tenant.id,
            permission_key="production.planning.read",
        )
    except HTTPException:
        return {
            "summary": "Blocked: start readiness needs production planning read as well as inventory access.",
            "data": {},
            "blocked": True,
        }

    days = clamp_window_days(args.get("days"))
    today = await tenant_today(ctx.db, ctx.tenant.id)
    items = await assess_start_readiness(ctx.db, ctx.tenant.id, window_days=days, today=today)
    rows = readiness_payload(items)
    at_risk = [r for r in rows if r["status"] == "AT_RISK"]
    lines = []
    for r in at_risk[:15]:
        short = [
            {
                "item_code": str(s.get("item_code") or "")[:40],
                "shortfall": str(s.get("shortfall") or "")[:24],
                "earliest_po_after_start": s.get("earliest_po_after_start"),
            }
            for s in (r.get("short_items") or [])[:5]
        ]
        lines.append(
            {
                "line_code": str(r.get("line_code") or "")[:40],
                "order_code": str(r.get("order_code") or "")[:40],
                "start_date": r.get("start_date"),
                "days_to_start": r.get("days_to_start"),
                "status": r.get("status"),
                "short_items": short,
            }
        )
    ready = sum(1 for r in rows if r["status"] == "READY")
    top = ", ".join(f"{ln['line_code']}/{ln['order_code']}" for ln in lines[:3]) or "none"
    return {
        "summary": (
            f"Start readiness ({MODEL_VERSION}, {days}d): {len(rows)} line plans, "
            f"{ready} ready, {len(at_risk)} at risk. At risk: {top}."
        ),
        "data": {
            "enabled": True,
            "model_version": MODEL_VERSION,
            "window_days": days,
            "line_plan_count": len(rows),
            "ready_count": ready,
            "at_risk_count": len(at_risk),
            "at_risk": lines,
        },
        "citations": [{"label": "Start readiness", "href": "/app/inventory/mrp"}],
    }


async def _btb_cash_coverage(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    """P1-9 / P1-2: BTB maturities that projected cash may not cover (read-only).

    Returns counts and dates only. Cash amounts stay on the finance cash requirement page.
    """
    from app.common.tenant_feature_keys import (
        is_btb_cash_coverage_v1_enabled,
        is_manufacturing_intelligence_v1_enabled,
    )
    from app.modules.merch.alert_rules import BTB_COVERAGE_HORIZON_DAYS, rule_btb_maturity_cash_shortfall
    from app.modules.mfg_intelligence.finance_gate import may_view_mfg_finance
    from app.modules.mfg_intelligence.flags import financial_readiness_on

    flags = ctx.tenant.feature_flags
    if not (
        is_btb_cash_coverage_v1_enabled(flags)
        and is_manufacturing_intelligence_v1_enabled(flags)
        and financial_readiness_on(ctx.tenant)
    ):
        return {
            "summary": "BTB cash coverage check is off for this company (btb_cash_coverage_v1).",
            "data": {"enabled": False},
        }
    # Same strict money gate as the finance cash requirement page (admin/manager, or explicit
    # finance.access + finance.mis_report.view). Fails closed.
    if not await may_view_mfg_finance(ctx.db, ctx.user, ctx.tenant):
        return {"summary": "Blocked: BTB cash coverage is not available to you.", "data": {}, "blocked": True}

    alerts = await rule_btb_maturity_cash_shortfall(ctx.db, ctx.tenant.id, None)
    items = []
    for a in alerts:
        facts = (a.get("evidence_json") or {}).get("facts") or {}
        items.append(
            {
                "reference": str(facts.get("reference") or "")[:80] or None,
                "due_date": facts.get("due_date"),
                "severity": a.get("severity"),
                "date_confidence": facts.get("date_confidence"),
            }
        )
    items.sort(key=lambda it: str(it["due_date"] or "9999-99-99"))
    count = len(items)
    horizon = BTB_COVERAGE_HORIZON_DAYS
    if count:
        summary = (
            f"BTB cash coverage ({horizon}d): {count} BTB maturit{'y' if count == 1 else 'ies'} may not be "
            "covered by projected cash. Amounts are on the cash requirement page."
        )
    else:
        summary = (
            f"BTB cash coverage ({horizon}d): no BTB maturity is projected to be uncovered. "
            "An empty result can also mean the forecast could not run."
        )
    return {
        "summary": summary,
        "data": {"enabled": True, "horizon_days": horizon, "count": count, "items": items[:25]},
        "citations": [{"label": "Operations control tower", "href": "/app/operations/control-tower"}],
    }


async def _financial_summary(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.tools import get_financial_summary

    return await get_financial_summary(ctx.db, tenant_id=ctx.tenant.id)


async def _metric_tool_payload(
    ctx: AgentContext,
    metric_id: str,
    compute: Callable[[AgentContext], Awaitable[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Shared Metric Registry compute + ui_blocks for agent tools (Enterprise AI Phase 1)."""
    from app.modules.ai_tool.semantic.instant_box import build_ui_blocks
    from app.modules.ai_tool.semantic.metric_registry import METRIC_REGISTRY

    metric = next((m for m in METRIC_REGISTRY if m.metric_id == metric_id), None)
    if metric is None:
        return {"summary": "Metric is not configured.", "data": {}, "blocked": True}
    try:
        payload = await (compute or metric.compute)(ctx)
    except Exception:
        return {"summary": f"{metric.label} could not be computed right now.", "data": {}, "blocked": True}
    if not isinstance(payload, dict):
        return {"summary": f"{metric.label} returned no data.", "data": {}, "blocked": True}
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    ui_blocks = build_ui_blocks(metric, payload)
    out: dict[str, Any] = {
        "summary": str(payload.get("summary") or f"{metric.label}: ready."),
        "data": {**data, "ui_blocks": ui_blocks, "metric_id": metric.metric_id},
        "citations": [{"label": metric.label, "href": metric.href, "record_type": "metric"}],
    }
    if payload.get("blocked"):
        out["blocked"] = True
    return out


async def _get_stock_valuation(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    return await _metric_tool_payload(ctx, "stock_valuation")


async def _get_ar_ap_due(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    return await _metric_tool_payload(ctx, "ar_ap_due")


async def _get_salary_cost(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    return await _metric_tool_payload(ctx, "salary_cost")


async def _get_budget_vs_actual(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    return await _metric_tool_payload(ctx, "budget_vs_actual")


async def _get_cash_runway(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    return await _metric_tool_payload(ctx, "cash_runway")


async def _get_finance_health_score(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    return await _metric_tool_payload(ctx, "finance_health_score")


async def _get_stock_availability(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.agent.erp_metric_tools import compute_stock_availability

    query = _focus(args, "query")

    async def _compute(c: AgentContext) -> dict[str, Any]:
        return await compute_stock_availability(c, query or None)

    return await _metric_tool_payload(ctx, "stock_availability", _compute)


async def _get_order_tna_heatmap(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.agent.erp_metric_tools import compute_order_tna_heatmap

    try:
        weeks = int(args.get("weeks") or 8)
    except (TypeError, ValueError):
        weeks = 8

    async def _compute(c: AgentContext) -> dict[str, Any]:
        return await compute_order_tna_heatmap(c, weeks)

    return await _metric_tool_payload(ctx, "order_tna_heatmap", _compute)



# ---- R1-3 completion: one shared factory for the thin read-only metric wrappers ------------------------------------
def _metric_handler(metric_id: str, fn_name: str, arg_types: dict[str, type] | None = None) -> ToolHandler:
    """Build a handler: parse the allowed args, call ``erp_metric_tools.<fn_name>``, wrap like other metric tools."""
    arg_types = arg_types or {}

    async def _handler(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
        from app.modules.ai_tool.agent import erp_metric_tools

        fn = getattr(erp_metric_tools, fn_name)
        kwargs: dict[str, Any] = {}
        for name, kind in arg_types.items():
            raw = args.get(name)
            if raw in (None, ""):
                continue
            try:
                kwargs[name] = str(raw).strip()[:MAX_FOCUS_CHARS] if kind is str else kind(raw)
            except (TypeError, ValueError):
                continue

        async def _compute(c: AgentContext) -> dict[str, Any]:
            return await fn(c, **kwargs)

        return await _metric_tool_payload(ctx, metric_id, _compute)

    _handler.__name__ = f"_get_{metric_id}"
    return _handler


def _id_schema(**props: str) -> dict[str, Any]:
    """Object schema for tools with optional integer / string args (no extra properties allowed)."""
    out: dict[str, Any] = {}
    for name, kind in props.items():
        label = name.replace("_", " ")
        if kind == "int":
            out[name] = {"type": "integer", "minimum": 1, "description": f"Numeric {label}."}
        else:
            out[name] = {"type": "string", "description": f"{label.capitalize()}."}
    return {"type": "object", "properties": out, "additionalProperties": False}


async def _get_mfg_capacity(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    return await _metric_tool_payload(ctx, "mfg_capacity_7d")


async def _similar_style_boms(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.tools import suggest_bom_from_similar_style

    return await suggest_bom_from_similar_style(ctx.db, tenant_id=ctx.tenant.id, prompt=_focus(args))


async def _items_for_bom_line(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.tools import suggest_items_for_bom_line

    return await suggest_items_for_bom_line(ctx.db, tenant_id=ctx.tenant.id, prompt=_focus(args))


async def _vendor_for_item(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.tools import suggest_vendor_for_item

    try:
        item_id = int(args.get("item_id"))
    except (TypeError, ValueError):
        return {"summary": "item_id must be a number (find it with search_records kind 'item').", "data": {}}
    return await suggest_vendor_for_item(ctx.db, tenant_id=ctx.tenant.id, prompt=f"item {item_id}")


async def _orders_with_shortage(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.tools import suggest_orders_with_shortage

    return await suggest_orders_with_shortage(ctx.db, tenant_id=ctx.tenant.id, prompt=_focus(args))


async def _calendar_summary(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.tools.calendar_tools import calendar_summary_tool

    return await calendar_summary_tool(ctx.db, ctx.tenant.id, _focus(args) or "factory calendar")


async def _calendar_impact(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.tools.calendar_tools import calendar_impact_tool

    return await calendar_impact_tool(ctx.db, ctx.tenant.id, _focus(args) or "calendar impact")


async def _analyze_metrics(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.analysis.registry import run_analysis

    metric_type = str(args.get("metric_type") or "")
    gate = ANALYSIS_GATES.get(metric_type)
    if gate is None:
        return {"summary": f"Unknown metric_type. Use one of: {', '.join(ANALYSIS_GATES)}.", "data": {}}
    ok, reason = await check_gate(ctx, "analyze_structured_metrics", gate)
    if not ok:
        return {"summary": f"Blocked: {reason or 'no permission'}", "data": {}, "blocked": True}
    out = await run_analysis(ctx.db, tenant_id=ctx.tenant.id, metric_type=metric_type, parameters={}, user=ctx.user)
    return {"summary": str(out.get("commentary") or f"Completed {metric_type} analysis."), "data": out}


async def _search_notes(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.retrieval.unstructured_search import search_unstructured_context

    query = _focus(args, "query")
    domain = str(args.get("domain") or "merch")
    if domain not in UNSTRUCTURED_DOMAINS:
        domain = "merch"

    async def _source_allowed(source_module: str) -> bool:
        return await gate_allowed(ctx, "search_notes", source_gate(source_module))

    out = await search_unstructured_context(
        ctx.db,
        tenant_id=ctx.tenant.id,
        query=query,
        domain=domain,
        filters=None,
        top_k=5,
        user=ctx.user,
        source_allowed=_source_allowed,
    )
    return {"summary": f"Retrieved {out.get('total_found', 0)} note(s).", "data": out}


async def _help_articles(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    """Company knowledge docs, with a Tutorials failsafe for how-to questions when SOPs are empty."""
    from app.modules.ai_tool.agent.tutorial_search import looks_like_howto, search_tutorials
    from app.modules.ai_tool.retrieval.adapters import SqlKeywordRetrievalAdapter
    from app.modules.ai_tool.retrieval.unstructured_search import filter_hits_by_source

    query = _focus(args, "query")
    if len(query) < 2:
        return {"summary": "Give a longer question.", "data": {"sources": []}}

    async def _source_allowed(source_module: str) -> bool:
        return await gate_allowed(ctx, "search_help_articles", source_gate(source_module))

    hits = await SqlKeywordRetrievalAdapter(db=ctx.db, tenant_id=ctx.tenant.id, user=ctx.user).search(query, top_k=5)
    hits = await filter_hits_by_source(hits, _source_allowed)
    sources = [
        {"title": h.title, "doc_type": h.doc_type, "source_area": h.source_area, "heading": h.heading, "snippet": h.snippet}
        for h in hits
    ]
    tutorials = search_tutorials(query)
    tutorial_items = tutorials.get("data", {}).get("items") or []
    citations = list(tutorials.get("citations") or [])
    # Prefer in-app Tutorials for how-to (or when the company has no SOP hits).
    if tutorial_items and (looks_like_howto(query) or not sources):
        return {
            "summary": (
                f"Found {len(tutorial_items)} in-app tutorial(s) for this how-to question."
                if looks_like_howto(query) or not sources
                else f"Found {len(sources)} document section(s) and {len(tutorial_items)} tutorial(s)."
            ),
            "data": {"sources": sources, "tutorials": tutorial_items, "prefer": "tutorials"},
            "citations": citations,
        }
    summary = f"Found {len(sources)} matching document section(s)." if sources else "No matching help document."
    return {"summary": summary, "data": {"sources": sources, "tutorials": tutorial_items}, "citations": citations}


async def _search_tutorials(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    """In-app Help & Tutorials (product guides), not tenant knowledge docs."""
    from app.modules.ai_tool.agent.tutorial_search import search_tutorials

    return search_tutorials(_focus(args, "query"))


async def _consumption_reconciliation(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    """P2-9: quote→BOM→issue consumption recon for one order (read-only; same service as the merch screen)."""
    from app.modules.merch.routers.consumption_recon import _get_consumption_recon_data

    if isinstance(args.get("order_id"), bool):
        return {"summary": "order_id must be a whole number.", "data": {}}
    try:
        order_id = int(args.get("order_id"))
    except (TypeError, ValueError, OverflowError):
        return {"summary": "order_id must be a whole number (find it with search_records kind 'order').", "data": {}}
    if not 1 <= order_id <= 2_147_483_647:
        return {"summary": "Order not found.", "data": {}}
    raw_tol = args.get("tolerance_pct", 5)
    try:
        tolerance = float(raw_tol)
    except (TypeError, ValueError):
        return {"summary": "tolerance_pct must be a number (default 5).", "data": {}}
    if not 0 <= tolerance <= 100:
        return {"summary": "tolerance_pct must be between 0 and 100.", "data": {}}

    data = await _get_consumption_recon_data(order_id, tolerance, ctx.tenant, ctx.db)
    if data is None:
        return {"summary": "Order not found.", "data": {}}

    exceeding = sorted(
        [it for it in data.items if abs(float(it.variance_pct or 0)) >= tolerance],
        key=lambda it: abs(float(it.variance_pct or 0)),
        reverse=True,
    )[:10]
    top = [
        {
            "item_code": it.item_code,
            "item_name": it.item_name,
            "planned_qty": it.planned_qty,
            "actual_qty": it.actual_qty,
            "variance_pct": it.variance_pct,
            "material_type": it.material_type,
        }
        for it in exceeding
    ]
    code = data.order.order_code
    summary = (
        f"Order {code}: planned {data.summary.total_planned} vs actual {data.summary.total_actual} "
        f"({data.summary.overall_variance_pct}% variance); "
        f"{data.summary.items_exceeding_tolerance} item(s) at or over {tolerance}% tolerance."
    )
    return {
        "summary": summary,
        "data": {
            "order_id": order_id,
            "order_code": code,
            "tolerance_pct": tolerance,
            "bom_status": data.bom_status,
            "overall_variance_pct": data.summary.overall_variance_pct,
            "items_exceeding_tolerance": data.summary.items_exceeding_tolerance,
            "total_planned": data.summary.total_planned,
            "total_actual": data.summary.total_actual,
            "top_exceeding": top,
        },
        "citations": [
            {
                "label": "Consumption reconciliation",
                "href": f"/app/merchandising/consumption-reconciliation?order_id={order_id}",
            }
        ],
    }


async def _search_commercial(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.agent.data_reads import search_commercial

    if not await _commercial_module_allowed(ctx):
        return {"summary": "Blocked: No access to this ERP module.", "data": {}, "blocked": True}
    kind = str(args.get("kind") or "").strip() or None
    return await search_commercial(ctx.db, tenant_id=ctx.tenant.id, query=_focus(args, "query"), kind=kind)


async def _get_commercial_summary(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.agent.data_reads import get_commercial_summary

    if not await _commercial_module_allowed(ctx):
        return {"summary": "Blocked: No access to this ERP module.", "data": {}, "blocked": True}
    kind = str(args.get("kind") or "")
    try:
        record_id = int(args.get("record_id"))
    except (TypeError, ValueError):
        return {"summary": "record_id must be a number.", "data": {}}
    return await get_commercial_summary(ctx.db, tenant_id=ctx.tenant.id, kind=kind, record_id=record_id)


async def _lc_discrepancy(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    """P2-12 / P1-9: MSC vs PI, order, export case, invoice amounts and packing-list pcs (Decimal, no LLM)."""
    from app.modules.commercial.erp_lc_discrepancy_service import build_master_contract_discrepancy

    if not await _commercial_module_allowed(ctx):
        return {"summary": "Blocked: No access to this ERP module.", "data": {}, "blocked": True}
    try:
        master_contract_id = int(args.get("master_contract_id"))
    except (TypeError, ValueError):
        return {"summary": "master_contract_id must be a number (find it with search_commercial kind master_contract).", "data": {}}
    if master_contract_id < 1:
        return {"summary": "master_contract_id must be a positive id.", "data": {}}

    result = await build_master_contract_discrepancy(
        ctx.db, tenant_id=ctx.tenant.id, master_contract_id=master_contract_id
    )
    if not result.get("found"):
        return {"summary": "Master contract not found in this company.", "data": {}}

    alerts = list(result.get("alerts") or [])[:20]
    facts = result.get("facts") or {}
    codes = [a.get("code") for a in alerts if isinstance(a, dict)]
    if not alerts:
        summary = (
            f"No MSC discrepancy above the 2% threshold for "
            f"{facts.get('reference') or facts.get('lc_number') or f'#{master_contract_id}'}."
        )
    else:
        summary = (
            f"{len(alerts)} discrepancy alert(s) for "
            f"{facts.get('reference') or facts.get('lc_number') or f'#{master_contract_id}'}: "
            + ", ".join(str(c) for c in codes if c)
        )
    return {
        "summary": summary,
        "data": {
            "master_contract_id": master_contract_id,
            "alert_count": len(alerts),
            "alert_codes": codes,
            "alerts": alerts,
            "facts": facts,
        },
    }


async def _search_inventory_docs(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.agent.data_reads import search_inventory_docs

    kind = str(args.get("kind") or "").strip() or None
    return await search_inventory_docs(ctx.db, tenant_id=ctx.tenant.id, query=_focus(args, "query"), kind=kind)


async def _get_inventory_doc_summary(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.agent.data_reads import get_inventory_doc_summary

    kind = str(args.get("kind") or "")
    try:
        record_id = int(args.get("record_id"))
    except (TypeError, ValueError):
        return {"summary": "record_id must be a number.", "data": {}}
    return await get_inventory_doc_summary(ctx.db, tenant_id=ctx.tenant.id, kind=kind, record_id=record_id)


async def _get_employee_ops_summary(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.agent.data_reads import get_employee_ops_summary

    try:
        employee_id = int(args.get("employee_id"))
    except (TypeError, ValueError):
        return {"summary": "employee_id must be a number.", "data": {}}
    return await get_employee_ops_summary(ctx.db, tenant=ctx.tenant, user=ctx.user, employee_id=employee_id)


async def _stock_aging_summary(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.agent.analysis_reads import stock_aging_summary

    item_id = args.get("item_id")
    warehouse_id = args.get("warehouse_id")
    bucket = str(args.get("bucket") or "").strip() or None
    return await stock_aging_summary(
        ctx.db,
        tenant_id=ctx.tenant.id,
        item_id=int(item_id) if item_id is not None else None,
        warehouse_id=int(warehouse_id) if warehouse_id is not None else None,
        bucket=bucket,
    )


async def _mfg_cost_at_completion(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.agent.analysis_reads import mfg_cost_at_completion
    from app.modules.mfg_intelligence.finance_gate import may_view_mfg_finance

    if not await may_view_mfg_finance(ctx.db, ctx.user, ctx.tenant):
        return {"summary": "Blocked: cost figures are not available to you.", "data": {}, "blocked": True}
    order_id = args.get("order_id")
    order_code = str(args.get("order_code") or "").strip() or None
    return await mfg_cost_at_completion(
        ctx.db,
        tenant=ctx.tenant,
        order_id=int(order_id) if order_id is not None else None,
        order_code=order_code,
    )


async def _mfg_cash_requirement(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.agent.analysis_reads import mfg_cash_requirement
    from app.modules.mfg_intelligence.finance_gate import may_view_mfg_finance

    if not await may_view_mfg_finance(ctx.db, ctx.user, ctx.tenant):
        return {"summary": "Blocked: cash figures are not available to you.", "data": {}, "blocked": True}
    horizon = args.get("horizon_days")
    return await mfg_cash_requirement(
        ctx.db,
        tenant=ctx.tenant,
        horizon_days=int(horizon) if horizon is not None else None,
    )


async def _mgmt_performance_summary(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    """Uses ViewerScope / finance.mgmt_performance.view — stricter than GATE_FINANCE alone."""
    from app.modules.ai_tool.agent.analysis_reads import mgmt_performance_summary

    period = str(args.get("period") or "").strip() or None
    return await mgmt_performance_summary(ctx.db, tenant=ctx.tenant, user=ctx.user, period_text=period)


async def _finance_statement_summary(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    """Same service and permissions as POST /finance/statements/commentary, deterministic text only (the agent
    model itself writes the answer; no second provider call). Read-only."""
    from datetime import date

    from fastapi import HTTPException

    from app.modules.finance.ai_insights.constants import AI_TOOL_NAME, COMPARISONS, REPORTS
    from app.modules.finance.ai_insights.schemas import CommentaryRequest
    from app.modules.finance.ai_insights.service import assert_commentary_allowed, build_commentary

    def _date(key: str) -> date | None:
        raw = args.get(key)
        return date.fromisoformat(str(raw)) if raw else None

    blocked = {"summary": "Blocked: finance statement summaries are not available to you.", "data": {}, "blocked": True}
    ok, reason = await check_gate(ctx, AI_TOOL_NAME, GATE_FINANCE)
    if not ok:
        return {"summary": f"Blocked: {reason or 'no permission'}", "data": {}, "blocked": True}
    try:
        await assert_commentary_allowed(ctx.db, ctx.tenant, ctx.user)
    except HTTPException:
        return blocked

    comparison = str(args.get("comparison") or "none")
    report = str(args.get("report") or "")
    if report not in REPORTS or comparison not in COMPARISONS:
        return {"summary": f"report must be one of: {', '.join(REPORTS)}.", "data": {}}
    if report in ("balance_sheet", "profit_loss"):
        from app.common.authority.policy import can_view_pnl_balance_sheet

        if not await can_view_pnl_balance_sheet(ctx.db, ctx.user, feature_flags=ctx.tenant.feature_flags):
            return blocked
    try:
        fy = args.get("fiscal_year")
        req = CommentaryRequest(
            report=report,  # type: ignore[arg-type]
            from_date=_date("from_date"),
            to_date=_date("to_date"),
            fiscal_year=int(fy) if fy not in (None, "") else None,
            comparison=comparison,  # type: ignore[arg-type]
            question=_focus(args, "question") or None,
            use_ai=False,
        )
    except (ValueError, TypeError) as exc:
        return {"summary": f"Invalid arguments: {str(exc)[:MAX_FOCUS_CHARS]}", "data": {}}
    try:
        out = await build_commentary(ctx.db, ctx.tenant, ctx.user, req, audit=False)
    except HTTPException as exc:
        if exc.status_code in (403, 404):
            return blocked
        return {"summary": f"Could not build the report: {str(exc.detail)[:MAX_FOCUS_CHARS]}", "data": {}}
    except (ValueError, LookupError) as exc:
        return {"summary": f"Could not build the report: {str(exc)[:MAX_FOCUS_CHARS]}", "data": {}}
    data = out.model_dump(mode="json", exclude={"summary"})
    # Cited facts first, then the rest, so a truncated tool message still holds the numbers the findings use.
    cited = {fid for f in data["findings"] for fid in f["fact_ids"]}
    facts = sorted(data["facts"], key=lambda f: f["id"] not in cited)
    data["facts_total"] = len(facts)
    data["facts"] = facts[:MAX_AGENT_FINANCE_FACTS]
    return {"summary": out.summary, "data": data}


def mfg_predictive_tools_enabled(tenant: Tenant) -> bool:
    """Phase 4 *read* tools need predictive intelligence only (not the LLM wording flag).

    ``mfg_predictive_ai_text_v1`` still gates Explain / narrative endpoints separately.
    """
    from app.modules.mfg_intelligence.flags import predictive_on

    return predictive_on(tenant)


def _jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))


MFG_INVENTORY_KINDS = ("LATE_MATERIAL",)


async def _vendor_codes(ctx: AgentContext, vendor_ids: list[int]) -> dict[int, str]:
    """Vendor code per id (`V-<id>` when the vendor has no code); this tenant only."""
    from sqlalchemy import select

    from app.models.inventory import Vendor

    ids = sorted({int(i) for i in vendor_ids if i is not None})
    found: dict[int, str] = {}
    if ids:
        for vid, code in (
            await ctx.db.execute(
                select(Vendor.id, Vendor.vendor_code).where(Vendor.tenant_id == ctx.tenant.id, Vendor.id.in_(ids))
            )
        ).all():
            if (code or "").strip():
                found[int(vid)] = code.strip()
    return {i: found.get(i, f"V-{i}") for i in ids}


def _without_vendor_names(value: Any) -> Any:
    """Drop any `vendor_name` key (nested) before a result goes to the external model."""
    if isinstance(value, dict):
        return {k: _without_vendor_names(v) for k, v in value.items() if k != "vendor_name"}
    if isinstance(value, list):
        return [_without_vendor_names(v) for v in value]
    return value


_MFG_DISABLED = {
    "summary": "FEATURE_DISABLED: predictive manufacturing intelligence is not switched on for this company.",
    "data": {},
    "blocked": True,
}


async def _mfg_delivery_forecast(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from sqlalchemy import select

    from app.common.business_date import today_local
    from app.models import Order
    from app.modules.mfg_intelligence.delivery_forecast_service import forecast_deliveries

    if not mfg_predictive_tools_enabled(ctx.tenant):
        return dict(_MFG_DISABLED)
    stmt = select(Order).where(Order.tenant_id == ctx.tenant.id)
    code = _focus(args, "order_code")
    try:
        order_id = int(args["order_id"]) if args.get("order_id") not in (None, "") else None
    except (TypeError, ValueError):
        return {"summary": "order_id must be a number.", "data": {}}
    if order_id is not None:
        stmt = stmt.where(Order.id == order_id)
    elif code:
        stmt = stmt.where(Order.order_code == code)
    else:
        return {"summary": "Give an order_code or order_id.", "data": {}}
    order = (await ctx.db.execute(stmt.limit(1))).scalar_one_or_none()
    if order is None:
        return {"summary": "Order not found.", "data": {}}
    result = (await forecast_deliveries(ctx.db, ctx.tenant, [order], today=today_local(ctx.tenant)))[0]
    material = result.get("material") or None
    if material and not await gate_allowed(ctx, "mfg_delivery_forecast", GATE_INVENTORY):
        material = {k: v for k, v in material.items() if k != "po_lines"}
    keys = ("order_id", "order_code", "target_date", "band", "on_time_probability", "probability_display",
            "calibration_label", "spread_mode", "p50_date", "p80_date", "p90_date", "start_date", "delay_days",
            "confidence", "efficiency_source", "drivers", "reason_codes", "missing_inputs")
    data = {k: result.get(k) for k in keys}
    data["material"] = material
    href = f"/app/control-tower?tab=predictions&order={order.id}"
    summary = (
        f"Order {order.order_code}: {result.get('band')}, likely finish {result.get('p50_date')}, "
        f"worst case {result.get('p90_date')}, on-time chance {result.get('probability_display') or 'not available'}."
    )
    return {"summary": summary, "data": _jsonable(data),
            "citations": [{"label": f"Forecast {order.order_code}", "href": href, "record_type": "order"}]}


async def _mfg_bottlenecks(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.models.mfg_predictive import FINDING_KINDS
    from app.modules.mfg_intelligence.predictive_read_service import recommendations_payload

    if not mfg_predictive_tools_enabled(ctx.tenant):
        return dict(_MFG_DISABLED)
    kind = str(args.get("kind") or "").strip().upper() or None
    if kind is not None and kind not in FINDING_KINDS:
        return {"summary": f"kind must be one of: {', '.join(FINDING_KINDS)}.", "data": {}}
    inventory = await gate_allowed(ctx, "mfg_bottlenecks", GATE_INVENTORY)
    out = await recommendations_payload(
        ctx.db, ctx.tenant.id, status="OPEN", kind=kind, limit=20,
        hidden_kinds=() if inventory else MFG_INVENTORY_KINDS,  # same rule as GET /recommendations
    )
    items = []
    for item in out["items"]:
        payload = _without_vendor_names(dict(item.get("payload") or {}))
        if not inventory:
            payload.pop("material", None)  # PO / vendor detail only with the inventory gate
        items.append({**item, "payload": payload})
    citations = [
        {"label": f"{i['kind']} {i.get('order_code') or i.get('line_code') or ''}".strip(),
         "href": f"/app/control-tower?tab=predictions&finding={i['id']}", "record_type": "finding"}
        for i in items[:10]
    ]
    return {"summary": f"{len(items)} open production bottleneck(s).", "data": _jsonable({"items": items}),
            "citations": citations}


async def _mfg_supplier_lateness(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from app.common.business_date import today_local
    from app.modules.mfg_intelligence.supplier_lateness_service import supplier_lateness_payload

    if not mfg_predictive_tools_enabled(ctx.tenant):
        return dict(_MFG_DISABLED)
    ok, reason = await check_gate(ctx, "mfg_supplier_lateness", GATE_INVENTORY)
    if not ok:
        return {"summary": f"Blocked: {reason or 'no inventory access'}", "data": {}, "blocked": True}
    payload = await supplier_lateness_payload(ctx.db, ctx.tenant.id, today=today_local(ctx.tenant))
    vendors = payload["vendors"][:10]
    codes = await _vendor_codes(ctx, [v["vendor_id"] for v in vendors])
    # Data minimisation: the external model gets vendor codes, never vendor names.
    vendors = [{**{k: v for k, v in row.items() if k != "vendor_name"}, "vendor_code": codes.get(row["vendor_id"])}
               for row in vendors]
    data = {"tenant": payload["tenant"], "vendors": vendors, "promise_basis": payload["promise_basis"],
            "window_days": payload["window_days"]}
    t = payload["tenant"]
    return {"summary": f"Supplier lateness over {payload['window_days']} days: {t['n']} PO lines, median "
                       f"{t['p50_days']} day(s), 90 % within {t['p90_days']} day(s).",
            "data": _jsonable(data)}


# ---- schemas --------------------------------------------------------------------------------

_NO_ARGS: dict[str, Any] = {"type": "object", "properties": {}, "additionalProperties": False}


MAX_QUOTATION_RESULTS = 10


def _quotation_row(q: Any, customer_name: str | None, *, with_costs: bool) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": q.id,
        "quotation_code": q.quotation_code,
        "version_no": q.version_no,
        "status": q.status,
        "is_current": q.superseded_at is None,
        "style_ref": q.style_ref,
        "customer_name": customer_name,
        "quantity": q.projected_quantity,
        "currency": q.currency,
        "quoted_price": None if q.quoted_price is None else format(q.quoted_price, "f"),
        "total_amount": None if q.total_amount is None else format(q.total_amount, "f"),
        "valid_until": q.valid_until.isoformat() if q.valid_until else None,
        "href": f"/app/quotations/{q.id}",
    }
    if q.costing_basis is not None:
        # Dozen-first quotation: quoted_price / total_amount are order totals; the buyer unit price is per piece.
        row["quoted_price_per_piece"] = None if q.quoted_price_per_piece is None else format(q.quoted_price_per_piece, "f")
    if with_costs:
        row["total_cost"] = None if q.total_cost is None else format(q.total_cost, "f")
        row["cost_per_piece"] = None if q.cost_per_piece is None else format(q.cost_per_piece, "f")
        row["profit_percentage"] = None if q.profit_percentage is None else format(q.profit_percentage, "f")
    return row


async def _search_quotations(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from sqlalchemy import select

    from app.models import Customer
    from app.models.merch import Quotation

    query = _focus(args, "query")
    if len(query) < 2:
        return {"summary": "Give at least 2 characters to search for.", "data": {"items": []}}
    like = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    stmt = (
        select(Quotation, Customer.name)
        .join(Customer, (Customer.id == Quotation.customer_id) & (Customer.tenant_id == ctx.tenant.id), isouter=True)
        .where(
            Quotation.tenant_id == ctx.tenant.id,
            Quotation.superseded_at.is_(None),
            (Quotation.quotation_code.ilike(like, escape="\\"))
            | (Quotation.style_ref.ilike(like, escape="\\"))
            | (Customer.name.ilike(like, escape="\\")),
        )
        .order_by(Quotation.id.desc())
        .limit(MAX_QUOTATION_RESULTS)
    )
    status_filter = str(args.get("status") or "").strip().upper()
    if status_filter:
        stmt = stmt.where(Quotation.status == status_filter[:32])
    from app.modules.mfg_intelligence.finance_gate import may_view_mfg_finance

    with_costs = (await gate_allowed(ctx, "search_quotations", GATE_FINANCE)) and await may_view_mfg_finance(
        ctx.db, ctx.user, ctx.tenant
    )
    rows = (await ctx.db.execute(stmt)).all()
    items = [_quotation_row(q, cname, with_costs=with_costs) for q, cname in rows]
    return {
        "summary": f"Found {len(items)} current quotation(s).",
        "data": {"items": items, "costs_included": with_costs},
        "citations": [{"label": f"Quotation {i['quotation_code']}", "href": i["href"], "record_type": "quotation"} for i in items],
    }


async def _get_quotation_summary(ctx: AgentContext, args: dict[str, Any]) -> dict[str, Any]:
    from sqlalchemy import select

    from app.models import Customer
    from app.models.merch import Quotation

    not_found = {"summary": "Quotation not found.", "data": {}}
    try:
        quotation_id = int(args.get("quotation_id"))
    except (TypeError, ValueError):
        return {"summary": "quotation_id must be a number.", "data": {}}
    row = (
        await ctx.db.execute(
            select(Quotation, Customer.name)
            .join(Customer, (Customer.id == Quotation.customer_id) & (Customer.tenant_id == ctx.tenant.id), isouter=True)
            .where(Quotation.id == quotation_id, Quotation.tenant_id == ctx.tenant.id)
        )
    ).first()
    if row is None:
        return not_found
    from app.modules.mfg_intelligence.finance_gate import may_view_mfg_finance

    with_costs = (await gate_allowed(ctx, "get_quotation_summary", GATE_FINANCE)) and await may_view_mfg_finance(
        ctx.db, ctx.user, ctx.tenant
    )
    item = _quotation_row(row[0], row[1], with_costs=with_costs)
    return {
        "summary": f"Quotation {item['quotation_code']} v{item['version_no']} is {item['status']}.",
        "data": {**item, "costs_included": with_costs},
        "citations": [{"label": f"Quotation {item['quotation_code']}", "href": item["href"], "record_type": "quotation"}],
    }


def _focus_schema(description: str) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {"focus": {"type": "string", "description": description}},
        "additionalProperties": False,
    }


def _query_schema(description: str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    props: dict[str, Any] = {"query": {"type": "string", "description": description}}
    props.update(extra or {})
    return {"type": "object", "properties": props, "required": ["query"], "additionalProperties": False}


AGENT_TOOLS: dict[str, AgentTool] = {
    t.name: t
    for t in [
        AgentTool(
            "expand_domain_tools",
            "List or activate extra ERP tool packs for this investigation. Use when the question needs "
            "finance, inventory, production, merch, commercial, HR or calendar tools beyond the starter set. "
            "Pass domains like finance, production, merch, commercial, inventory, hr, calendar.",
            {
                "type": "object",
                "properties": {
                    "domains": {
                        "type": "array",
                        "items": {
                            "type": "string",
                            "enum": [
                                "finance",
                                "inventory",
                                "production",
                                "merch",
                                "commercial",
                                "hr",
                                "calendar",
                            ],
                        },
                        "description": "Domain packs to activate for the rest of this turn.",
                    }
                },
                "additionalProperties": False,
            },
            GATE_KNOWLEDGE,
            _expand_domain_tools,
        ),
        AgentTool(
            "search_records",
            "Find customers, orders, purchase orders, items, vendors, vouchers or employees by name, code or number. "
            "Returns ids and links; use get_record_summary for details.",
            _query_schema(
                "Name, code or number to look for (e.g. 'H&M', 'ORD-1023', 'denim').",
                {
                    "kinds": {
                        "type": "array",
                        "items": {"type": "string", "enum": list(SEARCH_KIND_GATES)},
                        "description": "Optional: only these record kinds.",
                    }
                },
            ),
            GATE_DASHBOARD,
            _search_records,
        ),
        AgentTool(
            "search_quotations",
            "Find current (not superseded) quotations by code, style reference or buyer name. Returns at most 10 "
            "with status, quantity and quoted price; cost and margin only when the user may see finance figures.",
            _query_schema(
                "Quotation code, style reference or buyer name.",
                {"status": {"type": "string", "description": "Optional status such as SENT or APPROVED."}},
            ),
            GATE_ORDERS,
            _search_quotations,
        ),
        AgentTool(
            "get_quotation_summary",
            "Headline facts of one quotation by id (version, status, quantity, quoted price, validity).",
            {
                "type": "object",
                "properties": {"quotation_id": {"type": "integer", "minimum": 1}},
                "required": ["quotation_id"],
                "additionalProperties": False,
            },
            GATE_ORDERS,
            _get_quotation_summary,
        ),
        AgentTool(
            "get_record_summary",
            "Headline facts of one record (status, dates, buyer, quantities) by type and id.",
            {
                "type": "object",
                "properties": {
                    "record_type": {"type": "string", "enum": list(RECORD_TYPE_GATES)},
                    "record_id": {"type": "integer", "minimum": 1},
                },
                "required": ["record_type", "record_id"],
                "additionalProperties": False,
            },
            GATE_DASHBOARD,
            _get_record_summary,
        ),
        AgentTool(
            "search_sales_orders",
            "List sales orders with filters written in plain words: status, delayed only, buyer-wise, date range, "
            "order code / style / buyer name, 'top 20'.",
            _focus_schema("e.g. 'delayed orders', 'buyer-wise order status', 'orders for H&M last 30 days'."),
            GATE_ORDERS,
            _search_sales_orders,
        ),
        AgentTool(
            "get_pending_approvals",
            "Counts of items waiting for approval per queue (vouchers, payment runs, bank reconciliations, "
            "leave, payroll). Queues the user may not see are left out.",
            _focus_schema("Optional, e.g. 'above 10'."),
            GATE_DASHBOARD,
            _pending_approvals,
        ),
        AgentTool(
            "get_dashboard_summary",
            "Company headline numbers: order count, customer count, pending approvals.",
            _NO_ARGS,
            GATE_DASHBOARD,
            _dashboard,
        ),
        AgentTool(
            "get_inventory_snapshot",
            "Top items by on-hand stock quantity.",
            _NO_ARGS,
            GATE_INVENTORY,
            _inventory_snapshot,
        ),
        AgentTool(
            "search_inventory_shortages",
            "Items at or below a stock threshold (default 0).",
            _focus_schema("e.g. 'stock below 50', 'top 20 shortages'."),
            GATE_INVENTORY,
            _inventory_shortages,
        ),
        AgentTool(
            "get_production_summary",
            "Production overview: work orders, output and shop-floor status.",
            _NO_ARGS,
            GATE_PRODUCTION,
            _production_summary,
        ),
        AgentTool(
            "prod_control_floor_board",
            "Live sewing-line floor board: efficiency %, DHU %, RFT %, manpower and hourly good qty (read-only).",
            {
                "type": "object",
                "properties": {
                    "production_date": {
                        "type": "string",
                        "description": "YYYY-MM-DD, optional (defaults to today).",
                    },
                },
                "additionalProperties": False,
            },
            GATE_PRODUCTION,
            _prod_control_floor_board,
        ),
        AgentTool(
            "search_production_issues",
            "Production issues: downtime, NCRs and quality problems.",
            _focus_schema("e.g. 'downtime this week', 'open NCRs'."),
            GATE_PRODUCTION,
            _production_issues,
        ),
        AgentTool(
            "search_repeated_late_vendors",
            "Vendors that repeatedly deliver late.",
            _focus_schema("Optional filter, e.g. 'last 90 days'."),
            GATE_INVENTORY,
            _late_vendors,
        ),
        AgentTool(
            "get_vendor_scorecard",
            "Supplier OTD and QC scorecard: on-time delivery rate, rejection rate, and risk band per vendor.",
            {
                "type": "object",
                "properties": {
                    "days": {
                        "type": "integer",
                        "minimum": 7,
                        "maximum": 365,
                        "description": "Lookback window in days (default 90).",
                    },
                },
                "additionalProperties": False,
            },
            GATE_INVENTORY,
            _vendor_scorecard,
        ),
        AgentTool(
            "get_buyer_ar_scorecard",
            "Buyer AR overdue scorecard: open receivables ranked by overdue share (not classic sales DSO). "
            "Needs tenant flag buyer_ar_scorecard_v1.",
            {
                "type": "object",
                "properties": {
                    "as_of": {
                        "type": "string",
                        "description": "YYYY-MM-DD as-of date, optional (defaults to today).",
                    },
                },
                "additionalProperties": False,
            },
            GATE_FINANCE,
            _buyer_ar_scorecard,
        ),
        AgentTool(
            "get_order_risk",
            "Open orders ranked by risk score (overdue TNA steps, time to delivery, production forecast when you may see it). "
            "Needs tenant flag order_risk_score_enabled.",
            {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "minimum": 1, "maximum": 20, "description": "Orders to list (default 10)."},
                },
                "additionalProperties": False,
            },
            GATE_ORDERS,
            _order_risk,
        ),
        AgentTool(
            "get_completion_forecast",
            "Production completion and shipment delay forecast from actual daily output (EWMA). With order_id: that order's "
            "forecast end, ship target and delay. Without it: line plans in progress. Dates only with enough output history. "
            "Needs tenant flag completion_forecast_v1.",
            {
                "type": "object",
                "properties": {
                    "order_id": {"type": "integer", "minimum": 1, "description": "Order to forecast (optional)."},
                },
                "additionalProperties": False,
            },
            GATE_MFG_PRED,
            _completion_forecast,
        ),
        AgentTool(
            "get_start_readiness",
            "Material shortage vs production line start: which line plans starting soon are short of materials "
            "(on-hand + dedicated holds/pegs + open PO ETA on or before start). Needs flag "
            "start_readiness_alerts_enabled and both inventory access and production.planning.read.",
            {
                "type": "object",
                "properties": {
                    "days": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 60,
                        "description": "Look-ahead window in days (default 14).",
                    },
                },
                "additionalProperties": False,
            },
            GATE_INVENTORY,
            _start_readiness,
        ),
        AgentTool(
            "get_btb_cash_coverage",
            "BTB (back-to-back LC) maturities that projected cash may not cover. Counts and dates only, no amounts. "
            "Needs tenant flags btb_cash_coverage_v1, manufacturing_intelligence_v1 and mfg_financial_readiness_v1.",
            _NO_ARGS,
            GATE_FINANCE,
            _btb_cash_coverage,
        ),
        AgentTool(
            "get_financial_summary",
            "Finance overview: vouchers by status, cash and reconciliation position.",
            _NO_ARGS,
            GATE_FINANCE,
            _financial_summary,
        ),
        AgentTool(
            "get_stock_valuation",
            "Total inventory stock value across valued lines (FIFO when available). Use for stock/inventory value KPIs.",
            _NO_ARGS,
            GATE_INVENTORY,
            _get_stock_valuation,
        ),
        AgentTool(
            "get_ar_ap_due",
            "Debtors and creditors due/open totals (AR/AP). Use for receivables, payables, outstanding money questions.",
            _NO_ARGS,
            GATE_FINANCE,
            _get_ar_ap_due,
        ),
        AgentTool(
            "get_salary_cost",
            "Monthly salary bill and costed headcount. Needs payroll AI permission (fail-closed).",
            _NO_ARGS,
            GATE_PAYROLL,
            _get_salary_cost,
        ),
        AgentTool(
            "get_mfg_capacity",
            "Corrected production capacity for the next 7 days (available vs firm load minutes). Needs Manufacturing Intelligence.",
            _NO_ARGS,
            GATE_PRODUCTION,
            _get_mfg_capacity,
        ),
        # Enterprise AI R1-3: read-only wrappers in agent/erp_metric_tools.py (same compute as the Metric Registry).
        AgentTool(
            "get_budget_vs_actual",
            "Budget versus actual spend for the latest budget (total budget, actual, variance and top lines).",
            _NO_ARGS,
            GATE_FINANCE,
            _get_budget_vs_actual,
        ),
        AgentTool(
            "get_cash_runway",
            "Cash runway: current cash, expected net monthly cash flow and how many months the cash lasts.",
            _NO_ARGS,
            GATE_FINANCE,
            _get_cash_runway,
        ),
        AgentTool(
            "get_finance_health_score",
            "Composite finance health score (0-100) with its transparent sub-scores.",
            _NO_ARGS,
            GATE_FINANCE,
            _get_finance_health_score,
        ),
        AgentTool(
            "get_stock_availability",
            "Stock availability (on hand, in transit, reserved, available) for items matching a code or name; "
            "without a query it totals the first items.",
            {
                "type": "object",
                "properties": {"query": {"type": "string", "description": "Item code or name, e.g. 'denim'."}},
                "additionalProperties": False,
            },
            GATE_INVENTORY,
            _get_stock_availability,
        ),
        AgentTool(
            "get_order_tna_heatmap",
            "Overdue and upcoming open TNA milestones per phase on open orders, by week. Needs order risk to be on.",
            {
                "type": "object",
                "properties": {"weeks": {"type": "integer", "minimum": 1, "maximum": 12}},
                "additionalProperties": False,
            },
            GATE_ORDERS,
            _get_order_tna_heatmap,
        ),
        # R1-3 completion: thin read-only wrappers (erp_metric_tools.py); they fail closed on flags / ids.
        AgentTool(
            'get_party_aging',
            'Receivable / payable aging by party (not due, 1-30, 31-60, 61-90, 91+ days) with the top overdue parties. Optional party_type.',
            _id_schema(party_type="str"),
            GATE_FINANCE,
            _metric_handler("party_aging", "compute_party_aging", {'party_type': str}),
        ),
        AgentTool(
            'get_overdue_amounts',
            'Total overdue bill amount across party ledgers and the parties with the most overdue.',
            _NO_ARGS,
            GATE_FINANCE,
            _metric_handler("overdue_amounts", "compute_overdue_amounts"),
        ),
        AgentTool(
            'get_lc_exposure',
            'LC exposure for one master contract (master_contract_id), or the BTB maturity ladder when no id is given.',
            _id_schema(master_contract_id="int"),
            GATE_FINANCE,
            _metric_handler("lc_exposure", "compute_lc_exposure", {'master_contract_id': int}),
        ),
        AgentTool(
            'get_period_close_readiness',
            'Read-only checklist of what blocks closing one accounting period (needs period_id). Does not close anything.',
            _id_schema(period_id="int"),
            GATE_FINANCE,
            _metric_handler("period_close_readiness", "compute_period_close_readiness", {'period_id': int}),
        ),
        AgentTool(
            'get_entity_profit',
            'Gross / nett profit and margin for one order, style, buyer or master contract (needs kind and entity_id). Needs finance control tower and the MIS report permission.',
            {"type": "object", "properties": {"kind": {"type": "string", "enum": ["order", "style", "buyer", "master_contract"]}, "entity_id": {"type": "integer", "minimum": 1}, "from_date": {"type": "string", "description": "YYYY-MM-DD, optional."}, "to_date": {"type": "string", "description": "YYYY-MM-DD, optional."}}, "additionalProperties": False},
            GATE_FINANCE,
            _metric_handler("entity_profit", "compute_entity_profit", {'kind': str, 'entity_id': int, 'from_date': str, 'to_date': str}),
        ),
        AgentTool(
            'get_abc_analysis',
            'ABC classification of stock items (stored classes: item count and value per class A/B/C). Optional abc_class A, B or C lists those items.',
            _id_schema(abc_class="str"),
            GATE_INVENTORY,
            _metric_handler("abc_analysis", "compute_abc_analysis", {'abc_class': str}),
        ),
        AgentTool(
            'get_low_stock',
            'Active items at or below their reorder level.',
            _NO_ARGS,
            GATE_INVENTORY,
            _metric_handler("low_stock", "compute_low_stock"),
        ),
        AgentTool(
            'get_style_control',
            'Style control sheet: orders and chain health for one style (needs style_id). Needs the Material Control hub on.',
            _id_schema(style_id="int"),
            GATE_INVENTORY,
            _metric_handler("style_control", "compute_style_control", {'style_id': int}),
        ),
        AgentTool(
            'get_budget_watchlist',
            'Material cost-leak watchlist: aged remnants, unbilled GRN, overbuy vs BOM, QC rejects, process loss. Needs material budget plan on.',
            _NO_ARGS,
            GATE_INVENTORY,
            _metric_handler("budget_watchlist", "compute_budget_watchlist"),
        ),
        AgentTool(
            'get_material_variance',
            'Quoted vs BOM vs actual issue material variance for one order (needs order_id).',
            _id_schema(order_id="int"),
            GATE_INVENTORY,
            _metric_handler("material_variance", "compute_material_variance", {'order_id': int}),
        ),
        AgentTool(
            'get_customer_360',
            'Customer 360 summary for one customer (needs customer_id).',
            _id_schema(customer_id="int"),
            GATE_ORDERS,
            _metric_handler("customer_360", "compute_customer_360", {'customer_id': int}),
        ),
        AgentTool(
            'get_merch_control_tower',
            'Merchandising control tower counts: order drift, change requests, BOM status, overdue TNA, planning risk, samples.',
            _NO_ARGS,
            GATE_ORDERS,
            _metric_handler("merch_control_tower", "compute_merch_control_tower"),
        ),
        AgentTool(
            'get_costing_variance',
            'Tentative (quote/BOM) vs actual (PO/GRN) material cost variance for one order (needs order_id). Money: admin/manager or finance permission only.',
            _id_schema(order_id="int"),
            GATE_ORDERS,
            _metric_handler("costing_variance", "compute_costing_variance", {'order_id': int}),
        ),
        AgentTool(
            'get_pi_outstanding',
            'Proforma invoice amount versus receipts: what is still outstanding for one PI (needs pi_id).',
            _id_schema(pi_id="int"),
            GATE_ORDERS,
            _metric_handler("pi_outstanding", "compute_pi_outstanding", {'pi_id': int}),
        ),
        AgentTool(
            'get_ci_outstanding',
            'Commercial invoice total versus receipts: what is still outstanding for one invoice (needs invoice_id).',
            _id_schema(invoice_id="int"),
            GATE_ORDERS,
            _metric_handler("ci_outstanding", "compute_ci_outstanding", {'invoice_id': int}),
        ),
        AgentTool(
            'get_line_loading',
            'Sewing line loading (firm / soft / draft load, unresolved plan rows) for the next days (default 14). Needs Manufacturing Intelligence.',
            {"type": "object", "properties": {"days": {"type": "integer", "minimum": 1, "maximum": 31}}, "additionalProperties": False},
            GATE_MFG_PRED,
            _metric_handler("line_loading", "compute_line_loading", {'days': int}),
        ),
        AgentTool(
            'get_order_readiness',
            'Production readiness dimensions (material, commercial, plan) for one order (needs order_id). Needs Manufacturing Intelligence.',
            _id_schema(order_id="int"),
            GATE_MFG_PRED,
            _metric_handler("order_readiness", "compute_order_readiness", {'order_id': int}),
        ),
        AgentTool(
            'get_empirical_efficiency',
            'Observed (empirical) sewing line efficiency from recent production. Needs predictive intelligence.',
            _NO_ARGS,
            GATE_MFG_PRED,
            _metric_handler("empirical_efficiency", "compute_empirical_efficiency"),
        ),
        AgentTool(
            'get_mfg_anomalies',
            'Unusual line efficiency, rejection or hourly output in the last days (default 7). Needs predictive intelligence.',
            {"type": "object", "properties": {"days": {"type": "integer", "minimum": 1, "maximum": 31}}, "additionalProperties": False},
            GATE_MFG_PRED,
            _metric_handler("mfg_anomalies", "compute_mfg_anomalies", {'days': int}),
        ),
        AgentTool(
            'get_crew_gap_ot',
            'Daily crew shortfall and advisory overtime hours. Needs the crew gap / OT advisory on.',
            _NO_ARGS,
            GATE_PRODUCTION,
            _metric_handler("crew_gap_ot", "compute_crew_gap_ot"),
        ),
        AgentTool(
            'get_daily_attendance_manpower',
            "Today's attendance versus sanctioned manpower grouped by department, section, line or category. Needs Manpower control on.",
            {"type": "object", "properties": {"group_by": {"type": "string", "enum": ["department", "section", "line", "category"]}}, "additionalProperties": False},
            GATE_HR,
            _metric_handler("daily_attendance_manpower", "compute_daily_attendance_manpower", {'group_by': str}),
        ),
        AgentTool(
            'get_smv_ratios',
            'Manpower and SMV ratios against targets. Needs Manpower control and the SMV panel on.',
            _NO_ARGS,
            GATE_HR,
            _metric_handler("smv_ratios", "compute_smv_ratios"),
        ),
        AgentTool(
            "finance_statement_summary",
            "Computed figures and plain commentary for one finance report (trial balance, balance sheet, profit and "
            "loss, cash flow, funds flow, ratios, budget analytics, expense analysis, control tower, management "
            "performance), optionally compared with the previous period or year. Every number comes with a fact id.",
            {
                "type": "object",
                "properties": {
                    "report": {"type": "string", "enum": list(FINANCE_REPORTS)},
                    "from_date": {"type": "string", "description": "YYYY-MM-DD, optional."},
                    "to_date": {"type": "string", "description": "YYYY-MM-DD, optional."},
                    "fiscal_year": {"type": "integer", "description": "Year the fiscal year starts in, optional."},
                    "comparison": {"type": "string", "enum": ["none", "previous_period", "previous_year"]},
                    "question": {"type": "string", "description": "Optional topic, e.g. 'why did gross margin fall'."},
                },
                "required": ["report"],
                "additionalProperties": False,
            },
            GATE_FINANCE,
            _finance_statement_summary,
        ),
        AgentTool(
            "suggest_bom_from_similar_style",
            "BOMs of similar styles (same department) as a starting point.",
            _focus_schema("e.g. 'style 5' or 'department Knit'."),
            GATE_BOM,
            _similar_style_boms,
        ),
        AgentTool(
            "suggest_items_for_bom_line",
            "Inventory items matching a name, code or category (for a BOM line).",
            _focus_schema("Item name, code or category."),
            GATE_INVENTORY,
            _items_for_bom_line,
        ),
        AgentTool(
            "suggest_vendor_for_item",
            "Vendors used for an item in past purchase orders.",
            {
                "type": "object",
                "properties": {"item_id": {"type": "integer", "minimum": 1}},
                "required": ["item_id"],
                "additionalProperties": False,
            },
            GATE_INVENTORY,
            _vendor_for_item,
        ),
        AgentTool(
            "suggest_orders_with_shortage",
            "Recent orders whose issued material is below the BOM requirement.",
            _focus_schema("Optional, e.g. 'top 10'."),
            GATE_SHORTAGE,
            _orders_with_shortage,
        ),
        AgentTool(
            "calendar_summary",
            "Factory calendar: working days, next holidays.",
            _focus_schema("e.g. 'working days this month', 'next holiday'."),
            GATE_PRODUCTION,
            _calendar_summary,
        ),
        AgentTool(
            "calendar_impact",
            "What happens to working days if a holiday is added (read-only preview).",
            _focus_schema("e.g. 'what if we add a holiday on 2026-12-16'."),
            GATE_PRODUCTION,
            _calendar_impact,
        ),
        AgentTool(
            "analyze_structured_metrics",
            "Run one analysis: margin, costing, order_risk, tna_delay, inventory_variance, wastage, finance_exceptions.",
            {
                "type": "object",
                "properties": {"metric_type": {"type": "string", "enum": list(ANALYSIS_GATES)}},
                "required": ["metric_type"],
                "additionalProperties": False,
            },
            GATE_DASHBOARD,
            _analyze_metrics,
        ),
        AgentTool(
            "search_notes",
            "Search free-text notes: order/style remarks, follow-up and shipment logs, HR policies, SOPs.",
            _query_schema(
                "What to look for.",
                {"domain": {"type": "string", "enum": list(UNSTRUCTURED_DOMAINS)}},
            ),
            GATE_DASHBOARD,
            _search_notes,
        ),
        AgentTool(
            "search_help_articles",
            "Search the company's approved how-to and policy documents (SOPs stored in knowledge), not the product Tutorials library.",
            _query_schema("The how-to question about company policy or SOP."),
            GATE_KNOWLEDGE,
            _help_articles,
        ),
        AgentTool(
            "search_tutorials",
            "Search Prime7 in-app Help & Tutorials (how do I create a GRN, use payroll, …). Returns titles and /app/tutorials links.",
            _query_schema("The how-to question about using the ERP screens."),
            GATE_KNOWLEDGE,
            _search_tutorials,
        ),
        AgentTool(
            "get_consumption_reconciliation",
            "Quote→BOM→issue consumption for one order: planned vs issued qty, overall variance %, and the worst "
            "items over the tolerance (default 5%). Read-only; same numbers as Merchandising → Consumption reconciliation.",
            {
                "type": "object",
                "properties": {
                    "order_id": {"type": "integer", "minimum": 1, "description": "Order id."},
                    "tolerance_pct": {
                        "type": "number",
                        "minimum": 0,
                        "maximum": 100,
                        "description": "Percent tolerance for 'exceeding' items (default 5).",
                    },
                },
                "required": ["order_id"],
                "additionalProperties": False,
            },
            GATE_BOM,
            _consumption_reconciliation,
        ),
        AgentTool(
            "search_commercial",
            "Find commercial documents: proforma invoices (PI), master sales contracts / export LCs, BTB LCs, export cases.",
            _query_schema(
                "Reference, LC number or buyer name.",
                {
                    "kind": {
                        "type": "string",
                        "enum": ["proforma_invoice", "master_contract", "btb_lc", "export_case"],
                        "description": "Optional: only this document kind.",
                    }
                },
            ),
            GATE_COMMERCIAL,
            _search_commercial,
        ),
        AgentTool(
            "get_commercial_summary",
            "Headline facts for one commercial document by kind and id (no money detail beyond status/reference).",
            {
                "type": "object",
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": ["proforma_invoice", "master_contract", "btb_lc", "export_case"],
                    },
                    "record_id": {"type": "integer", "minimum": 1},
                },
                "required": ["kind", "record_id"],
                "additionalProperties": False,
            },
            GATE_COMMERCIAL,
            _get_commercial_summary,
        ),
        AgentTool(
            "get_lc_discrepancy",
            "Deterministic MSC/export LC check vs linked PI, order, export-case and invoice amounts, and packing-list "
            "pieces vs order colour×size (2%/5% bands). Decimal rules only — not AI. Needs merch or trade access.",
            {
                "type": "object",
                "properties": {
                    "master_contract_id": {
                        "type": "integer",
                        "minimum": 1,
                        "description": "Master sales contract / export LC id.",
                    },
                },
                "required": ["master_contract_id"],
                "additionalProperties": False,
            },
            GATE_COMMERCIAL,
            _lc_discrepancy,
        ),
        AgentTool(
            "search_inventory_docs",
            "Find inventory documents by code: GRN, delivery challan, gate pass, warehouse transfer.",
            _query_schema(
                "Document code, e.g. GRN-001.",
                {
                    "kind": {
                        "type": "string",
                        "enum": ["goods_receiving", "delivery_challan", "gate_pass", "warehouse_transfer"],
                    }
                },
            ),
            GATE_INVENTORY,
            _search_inventory_docs,
        ),
        AgentTool(
            "get_inventory_doc_summary",
            "Headline facts for one inventory document by kind and id.",
            {
                "type": "object",
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": ["goods_receiving", "delivery_challan", "gate_pass", "warehouse_transfer"],
                    },
                    "record_id": {"type": "integer", "minimum": 1},
                },
                "required": ["kind", "record_id"],
                "additionalProperties": False,
            },
            GATE_INVENTORY,
            _get_inventory_doc_summary,
        ),
        AgentTool(
            "get_employee_ops_summary",
            "Leave and attendance style summary for one employee (salary only if the user may see payroll).",
            {
                "type": "object",
                "properties": {"employee_id": {"type": "integer", "minimum": 1}},
                "required": ["employee_id"],
                "additionalProperties": False,
            },
            GATE_HR,
            _get_employee_ops_summary,
        ),
        AgentTool(
            "stock_aging_summary",
            "Stock aging by receipt date: bucket totals and oldest open batches (trimmed).",
            {
                "type": "object",
                "properties": {
                    "item_id": {"type": "integer", "minimum": 1},
                    "warehouse_id": {"type": "integer", "minimum": 1},
                    "bucket": {
                        "type": "string",
                        "enum": ["0-30", "31-60", "61-90", "91-180", "181-365", "365+"],
                    },
                },
                "additionalProperties": False,
            },
            GATE_INVENTORY,
            _stock_aging_summary,
        ),
        AgentTool(
            "mfg_cost_at_completion",
            "Estimated cost, revenue and margin at completion for one sales order (needs cost intelligence flag and finance view).",
            {
                "type": "object",
                "properties": {
                    "order_id": {"type": "integer", "minimum": 1},
                    "order_code": {"type": "string"},
                },
                "additionalProperties": False,
            },
            GATE_FINANCE,
            _mfg_cost_at_completion,
        ),
        AgentTool(
            "mfg_cash_requirement",
            "Cash requirement forecast for the next weeks (needs financial readiness flag and finance view).",
            {
                "type": "object",
                "properties": {"horizon_days": {"type": "integer", "minimum": 7, "maximum": 180}},
                "additionalProperties": False,
            },
            GATE_FINANCE,
            _mfg_cash_requirement,
        ),
        AgentTool(
            "mgmt_performance_summary",
            "Management Performance overview for a month/quarter/FY (needs mgmt_performance_v1 and view permission).",
            {
                "type": "object",
                "properties": {
                    "period": {
                        "type": "string",
                        "description": "Optional, e.g. 2026-11, 2026-Q2, FY2026. Default = current month.",
                    }
                },
                "additionalProperties": False,
            },
            GATE_FINANCE,
            _mgmt_performance_summary,
        ),
        AgentTool(
            "mfg_delivery_forecast",
            "Predicted ex-factory finish of one confirmed order: likely, safe and worst-case dates, on-time chance and "
            "the main drivers (deterministic forecast).",
            {
                "type": "object",
                "properties": {
                    "order_code": {"type": "string", "description": "Order code, e.g. 'ORD-1023'."},
                    "order_id": {"type": "integer", "minimum": 1},
                },
                "additionalProperties": False,
            },
            GATE_MFG_PRED,
            _mfg_delivery_forecast,
        ),
        AgentTool(
            "mfg_bottlenecks",
            "Open production bottlenecks found by the daily check (delivery risk, late material, overloaded or idle "
            "lines, output drops, quality spikes) with the recommended action.",
            {
                "type": "object",
                "properties": {"kind": {"type": "string", "enum": [
                    "DELIVERY_RISK", "LATE_MATERIAL", "CAPACITY_OVERLOAD", "LINE_IDLE", "OUTPUT_DROP", "QUALITY_SPIKE",
                ]}},
                "additionalProperties": False,
            },
            GATE_MFG_PRED,
            _mfg_bottlenecks,
        ),
        AgentTool(
            "mfg_supplier_lateness",
            "How late suppliers deliver purchase orders compared with the promised date (median and 90th percentile "
            "days, on-time rate), company-wide and per vendor.",
            _NO_ARGS,
            GATE_MFG_PRED,
            _mfg_supplier_lateness,
        ),
    ]
}


# Enterprise AI Phases 2-4: flag-gated read-only tools (definitions in ``enterprise_tools.py``).
from app.modules.ai_tool.agent import enterprise_tools as _enterprise_tools  # noqa: E402

_ENTERPRISE_GATES: dict[str, Gate] = {
    "dashboard": GATE_DASHBOARD,
    "finance": GATE_FINANCE,
    "production": GATE_PRODUCTION,
}
for _n, _d, _p, _g, _h in _enterprise_tools.ENTERPRISE_TOOL_DEFS:
    AGENT_TOOLS[_n] = AgentTool(_n, _d, _p, _ENTERPRISE_GATES[_g], _h)


def openai_tool_specs(tenant: Tenant | None = None) -> list[dict[str, Any]]:
    """Tools offered to the model. Phase 4 reads when ``mfg_predictive_intelligence_v1`` is on."""
    show_mfg = tenant is not None and mfg_predictive_tools_enabled(tenant)
    return [
        {"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.parameters}}
        for t in AGENT_TOOLS.values()
        if show_mfg or t.name not in MFG_PREDICTIVE_TOOL_NAMES
        if t.name not in _enterprise_tools.ENTERPRISE_TOOL_FLAGS
        or (tenant is not None and _enterprise_tools.enterprise_tool_enabled(t.name, tenant))
    ]


def parse_tool_arguments(raw: Any) -> tuple[dict[str, Any] | None, str | None]:
    """Model arguments as a dict without ``tenant_id``; (None, error) when they are not a JSON object."""
    if raw is None or raw == "":
        args: Any = {}
    elif isinstance(raw, str):
        try:
            args = json.loads(raw)
        except (TypeError, ValueError):
            return None, "Arguments were not valid JSON."
    else:
        args = raw
    if not isinstance(args, dict):
        return None, "Arguments must be a JSON object."
    args.pop("tenant_id", None)
    return args, None

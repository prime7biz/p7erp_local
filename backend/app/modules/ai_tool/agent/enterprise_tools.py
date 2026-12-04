"""Enterprise AI Phases 2-4 agent tools (all read-only, each behind its own strict-OFF tenant flag).

``run_analytical_query``  (ai_analytical_query_v1; optional ai_spec_cache_v1 / ai_diagnostic_advisor_v1)
``get_cash_ladder``       (ai_predictive_forecast_v1)
``run_whatif_scenario``   (ai_whatif_v1)       in-memory, no ERP writes
``run_bounded_optimize``  (ai_ortools_v1)      advice only, no ERP writes

Tool results use ``data.llm_summary`` (short text for the model) and ``data.ui_blocks`` (for the screen).
No tool accepts SQL. ``tenant_id`` from the model is already dropped by ``parse_tool_arguments``.
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from pydantic import ValidationError

from app.common.business_date import today_local
from app.common.tenant_feature_keys import (
    is_ai_analytical_query_v1_enabled,
    is_ai_diagnostic_advisor_v1_enabled,
    is_ai_ortools_v1_enabled,
    is_ai_predictive_forecast_v1_enabled,
    is_ai_spec_cache_v1_enabled,
    is_ai_whatif_v1_enabled,
)

logger = logging.getLogger(__name__)

# tool name -> flag checker. Used by tool listing (hide) and by each handler (refuse).
ENTERPRISE_TOOL_FLAGS: dict[str, Callable[[Any], bool]] = {
    "run_analytical_query": is_ai_analytical_query_v1_enabled,
    "get_cash_ladder": is_ai_predictive_forecast_v1_enabled,
    "run_whatif_scenario": is_ai_whatif_v1_enabled,
    "run_bounded_optimize": is_ai_ortools_v1_enabled,
}


def enterprise_tool_enabled(name: str, tenant: Any) -> bool:
    check = ENTERPRISE_TOOL_FLAGS.get(name)
    if check is None:
        return True
    return bool(check(getattr(tenant, "feature_flags", None)))


def _off(name: str) -> dict[str, Any]:
    return {"summary": f"{name} is off for this company.", "data": {"enabled": False}, "blocked": True}


def _result(summary: str, ui_blocks: list[dict[str, Any]], extra: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"summary": summary, "data": {"llm_summary": summary, "ui_blocks": ui_blocks, **(extra or {})}}


async def run_analytical_query(ctx: Any, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.agent.catalog import _metric_tool_payload, check_gate
    from app.modules.ai_tool.semantic import spec_cache
    from app.modules.ai_tool.semantic.analytical_query_spec import (
        AnalyticalQuerySpec,
        bind_tenant,
        permission_fingerprint_for,
        resolve_relative_dates,
    )
    from app.modules.ai_tool.semantic.diagnostic_advisor import build_diagnostic_blocks
    from app.modules.ai_tool.semantic.metric_registry import METRIC_REGISTRY

    if not enterprise_tool_enabled("run_analytical_query", ctx.tenant):
        return _off("run_analytical_query")
    try:
        spec = AnalyticalQuerySpec.model_validate(args)
    except ValidationError as exc:
        first = exc.errors()[0] if exc.errors() else {}
        return {"summary": f"Invalid query: {first.get('msg', 'bad arguments')}.", "data": {}, "blocked": True}

    registry = {m.metric_id: m for m in METRIC_REGISTRY}
    metric = registry.get(spec.metric_id)
    if metric is None:
        return {"summary": "That metric is not in the allowed list.", "data": {}, "blocked": True}
    allowed, reason = await check_gate(ctx, metric.tool_name, metric.gate)
    if not allowed:
        return {"summary": f"Blocked: {reason or 'no permission'}", "data": {}, "blocked": True}

    spec = resolve_relative_dates(spec, today_local(ctx.tenant))
    fingerprint = permission_fingerprint_for(ctx.tenant.id, ctx.user.id, {metric.tool_name: True})
    spec = bind_tenant(spec, ctx.tenant.id, fingerprint)

    async def _compute(_spec: AnalyticalQuerySpec) -> dict[str, Any]:
        # Metric compute functions are fixed ERP services; the spec's dates/filters are echoed, not turned into SQL.
        return await _metric_tool_payload(ctx, metric.metric_id)

    use_cache = is_ai_spec_cache_v1_enabled(ctx.tenant.feature_flags)
    result, hit = await spec_cache.get_or_compute(
        spec, _compute, allowed_metric_ids=frozenset(registry), use_cache=use_cache
    )
    data = result.get("data") if isinstance(result.get("data"), dict) else {}
    ui_blocks = list(data.get("ui_blocks") or [])
    summary = str(result.get("summary") or f"{metric.label}: ready.")
    extra: dict[str, Any] = {
        "metric_id": metric.metric_id,
        "cache_hit": hit,
        "date_from": spec.date_from.isoformat() if spec.date_from else None,
        "date_to": spec.date_to.isoformat() if spec.date_to else None,
    }
    if is_ai_diagnostic_advisor_v1_enabled(ctx.tenant.feature_flags):
        kpis = [
            {"metric_id": metric.metric_id, "label": k.get("label"), "value": k.get("value"),
             "previous": k.get("previous"), "unit": k.get("unit")}
            for k in (data.get("kpis") or [])
            if isinstance(k, dict)
        ]
        extra["diagnostics"] = build_diagnostic_blocks(kpis)
    out = _result(summary, ui_blocks, extra)
    if result.get("blocked"):
        out["blocked"] = True
    if result.get("citations"):
        out["citations"] = result["citations"]
    return out


async def get_cash_ladder(ctx: Any, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.predictive.cash_ladder import load_cash_ladder
    from app.modules.mfg_intelligence.finance_gate import may_view_mfg_finance

    if not enterprise_tool_enabled("get_cash_ladder", ctx.tenant):
        return _off("get_cash_ladder")
    if not await may_view_mfg_finance(ctx.db, ctx.user, ctx.tenant):
        return {"summary": "Blocked: cash figures are not available to you.", "data": {}, "blocked": True}
    horizon = args.get("horizon_days")
    payload = await load_cash_ladder(ctx.db, ctx.tenant, int(horizon) if horizon is not None else None)
    if not payload.get("enabled"):
        return _result(str(payload.get("note") or "Cash ladder is unavailable."), [], {"enabled": False})
    ladder = payload["ladder"]
    summary = f"Cash ladder for {payload['horizon_days']} days: {len(ladder)} weekly bucket(s) labelled committed / scheduled / statistical."
    block = {
        "type": "table",
        "title": "Cash ladder",
        "columns": ["week_start", "committed", "scheduled", "statistical", "closing"],
        "rows": [[r["week_start"], r["committed"], r["scheduled"], r["statistical"], r["closing"]] for r in ladder],
    }
    return _result(summary, [block], {"ladder": ladder, "base_currency": payload.get("base_currency")})


async def run_whatif_scenario(ctx: Any, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.decision.whatif_simulator import PROVENANCE, WhatIfError, run_whatif

    if not enterprise_tool_enabled("run_whatif_scenario", ctx.tenant):
        return _off("run_whatif_scenario")
    baseline = args.get("baseline") if isinstance(args.get("baseline"), dict) else {}
    scenario = args.get("scenario") if isinstance(args.get("scenario"), dict) else {}
    try:
        out = run_whatif(baseline, scenario)
    except WhatIfError as exc:
        return {"summary": f"Invalid scenario: {exc}", "data": {}, "blocked": True}
    s, b = out["scenario"], out["baseline"]
    summary = (
        f"{PROVENANCE}: margin {b['margin']} -> {s['margin']}, total cost {b['total_cost']} -> {s['total_cost']}. "
        "Nothing was saved."
    )
    return _result(summary, [{"type": "note", "title": PROVENANCE, "text": summary}], {"scenario_result": out})


async def run_bounded_optimize(ctx: Any, args: dict[str, Any]) -> dict[str, Any]:
    from app.modules.ai_tool.decision.ortools_optimizer import run_bounded_optimize as _opt

    if not enterprise_tool_enabled("run_bounded_optimize", ctx.tenant):
        return _off("run_bounded_optimize")
    out = _opt(args.get("lines"), args.get("total_quantity"))
    if out["kind"] == "Recommendation":
        summary = f"Recommendation: allocate {out['allocated_quantity']} units. {out['method_note']} Advice only; nothing was saved."
    else:
        summary = f"{out['kind']}: {out.get('reason', '')}"
    return _result(summary, [], {"optimizer_result": out})


_SPEC_PROPS: dict[str, Any] = {
    "metric_id": {"type": "string", "description": "A Metric Registry id, e.g. open_orders, cash_runway."},
    "intent": {"type": "string"},
    "period": {
        "type": "string",
        "enum": ["today", "yesterday", "last_7_days", "last_30_days", "this_week", "this_month", "last_month", "ytd"],
    },
    "date_from": {"type": "string", "format": "date"},
    "date_to": {"type": "string", "format": "date"},
    "entity_ids": {"type": "array", "items": {"type": "integer", "minimum": 1}, "maxItems": 50},
    "currency": {"type": "string"},
    "units": {"type": "string"},
    "filters": {"type": "object"},
    "group_by": {"type": "array", "items": {"type": "string"}},
    "aggregations": {"type": "array", "items": {"type": "string", "enum": ["sum", "avg", "min", "max", "count"]}},
}

ENTERPRISE_TOOL_DEFS: list[tuple[str, str, dict[str, Any], str, Any]] = [
    (
        "run_analytical_query",
        "Run one validated analytical query on a known company metric (no SQL). Optional period / dates.",
        {"type": "object", "properties": _SPEC_PROPS, "required": ["metric_id"], "additionalProperties": False},
        "dashboard",
        run_analytical_query,
    ),
    (
        "get_cash_ladder",
        "Weekly cash buckets labelled committed / scheduled / statistical (needs finance view).",
        {"type": "object", "properties": {"horizon_days": {"type": "integer", "minimum": 7, "maximum": 180}},
         "additionalProperties": False},
        "finance",
        get_cash_ladder,
    ),
    (
        "run_whatif_scenario",
        "Hypothetical what-if on numbers you supply (salary %, fabric cost %, efficiency %, delay days). Saves nothing.",
        {
            "type": "object",
            "properties": {
                "baseline": {"type": "object", "description": "revenue, salary_cost, fabric_cost, other_cost, efficiency_pct"},
                "scenario": {"type": "object", "description": "salary_pct, fabric_cost_pct, efficiency_pct, delay_days"},
            },
            "required": ["baseline", "scenario"],
            "additionalProperties": False,
        },
        "dashboard",
        run_whatif_scenario,
    ),
    (
        "run_bounded_optimize",
        "Advice-only allocation of a quantity across lines with capacity limits. Saves nothing.",
        {
            "type": "object",
            "properties": {
                "lines": {"type": "array", "maxItems": 50, "items": {"type": "object"}},
                "total_quantity": {"type": "number"},
            },
            "required": ["lines", "total_quantity"],
            "additionalProperties": False,
        },
        "production",
        run_bounded_optimize,
    ),
]

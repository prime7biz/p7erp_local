"""Enterprise AI R1-3: read-only metric wrappers around existing ERP services.

Each ``compute_*`` function takes the agent context, reads only the signed-in tenant's data, and returns the
Metric Registry payload shape (``summary``, ``kpis``, ``rows``, ``data``, optional ``blocked``). They never
write. Permission checks (AI policy + ERP module access) happen before these run, in ``catalog.check_gate``.

Shipped (all five service paths exist):
- ``compute_budget_vs_actual``   -> ``finance/budget_vs_actual_service.compute_budget_vs_actual``
- ``compute_cash_runway``        -> ``finance/enhanced_cash_flow_service.cash_runway``
- ``compute_finance_health``     -> ``finance/health_score_service.build_health_score``
- ``compute_stock_availability`` -> ``inventory/stock_availability_service.compute_items_availability``
- ``compute_order_tna_heatmap``  -> ``merch/order_risk_service.build_tna_heatmap`` (needs ``order_risk_score_enabled``)

Expansion (R1-3 completion, 21 more thin wrappers): see the second half of this file. Every wrapper is read-only,\ntenant-scoped (`ctx.tenant.id`), and returns `blocked=True` when a flag, permission or required id is missing.\n\nSkipped: none (`get_line_loading` wraps `line_loading_service.line_loading_payload`, the serialisable form of\n`build_line_loading`).

This module must not import ``agent.catalog`` at import time (catalog registers tools that call these).
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import or_, select

from app.common.business_date import today_local

if TYPE_CHECKING:  # pragma: no cover - typing only, avoids a circular import with catalog.py
    from app.modules.ai_tool.agent.catalog import AgentContext

MAX_STOCK_ITEMS = 200
MAX_STOCK_LOOKUP_ITEMS = 5
MAX_BUDGET_ROWS = 8
MAX_QUERY_CHARS = 80


def _money(value: Any) -> str:
    try:
        return str(Decimal(str(value if value is not None else 0)).quantize(Decimal("0.0001")))
    except Exception:  # noqa: BLE001
        return "0.0000"


def _blocked(summary: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"summary": summary, "kpis": [], "data": data or {}, "blocked": True}


def _like_pattern(text: str) -> str:
    """Escape SQL LIKE wildcards in user text so it only matches literally."""
    cleaned = text.strip()[:MAX_QUERY_CHARS]
    escaped = re.sub(r"([\\%_])", r"\\\1", cleaned)
    return f"%{escaped}%"


# ---------------------------------------------------------------------------------------------------------------------
async def compute_budget_vs_actual(ctx: AgentContext) -> dict[str, Any]:
    from app.models import Budget
    from app.modules.finance.budget_vs_actual_service import compute_budget_vs_actual as _bva

    # Tenant-scoped: prefer a FINAL budget, newest first.
    budget = (
        await ctx.db.execute(
            select(Budget)
            .where(Budget.tenant_id == ctx.tenant.id)
            .order_by((Budget.status == "FINAL").desc(), Budget.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if budget is None:
        return _blocked("No budget has been set up yet.", {"has_budget": False})
    result = await _bva(ctx.db, ctx.tenant, budget)
    ccy = (ctx.tenant.base_currency or "BDT").upper()
    total_budget = _money(result.get("total_budget"))
    total_actual = _money(result.get("total_actual"))
    variance = _money(result.get("total_variance"))
    rows = [
        {
            "line": r.get("line_id"),
            "budget": r.get("budget_amount"),
            "actual": r.get("actual_amount"),
            "variance_pct": r.get("variance_pct"),
        }
        for r in list(result.get("rows") or [])[:MAX_BUDGET_ROWS]
    ]
    return {
        "summary": (
            f"Budget '{result.get('budget_name')}' ({result.get('fiscal_year')}): budget {total_budget} {ccy}, "
            f"actual {total_actual} {ccy}, variance {variance} {ccy}."
        ),
        "kpis": [
            {"label": "Budget", "value": total_budget, "unit": ccy},
            {"label": "Actual", "value": total_actual, "unit": ccy},
            {"label": "Variance", "value": variance, "unit": ccy},
        ],
        "rows": rows,
        "data": {
            "budget_id": result.get("budget_id"),
            "budget_name": result.get("budget_name"),
            "fiscal_year": result.get("fiscal_year"),
            "total_budget": total_budget,
            "total_actual": total_actual,
            "total_variance": variance,
            "currency": ccy,
        },
    }


async def compute_cash_runway(ctx: AgentContext) -> dict[str, Any]:
    from app.modules.finance.enhanced_cash_flow_service import cash_runway

    out = await cash_runway(ctx.db, ctx.tenant.id)
    ccy = (ctx.tenant.base_currency or "BDT").upper()
    runway = out.get("runway_months")
    label = str(out.get("runway_label") or (f"{runway} months" if runway is not None else "unknown"))
    return {
        "summary": f"Cash runway: {label}. Current cash {_money(out.get('current_cash'))} {ccy}.",
        "kpis": [
            {"label": "Current cash", "value": _money(out.get("current_cash")), "unit": ccy},
            {"label": "Net per month", "value": _money(out.get("net_monthly")), "unit": ccy},
            {"label": "Runway", "value": label, "unit": ""},
        ],
        "data": {
            "current_cash": _money(out.get("current_cash")),
            "net_monthly": _money(out.get("net_monthly")),
            "runway_months": runway,
            "runway_label": label,
            "narrative": str(out.get("narrative") or "")[:500],
            "currency": ccy,
        },
    }


async def compute_finance_health(ctx: AgentContext) -> dict[str, Any]:
    from app.modules.finance.health_score_service import build_health_score

    out = await build_health_score(ctx.db, tenant_id=ctx.tenant.id)
    score = out.get("score")
    subs = [
        {"component": s.get("label"), "score": s.get("value"), "weight": s.get("weight")}
        for s in list(out.get("sub_scores") or [])[:8]
        if isinstance(s, dict)
    ]
    return {
        "summary": f"Finance health score is {score} out of 100.",
        "kpis": [{"label": "Health score", "value": str(score), "unit": "/100"}],
        "rows": subs,
        "data": {
            "score": score,
            "debt_to_asset_ratio": out.get("debt_to_asset_ratio"),
            "sub_scores": subs,
        },
    }


async def compute_stock_availability(ctx: AgentContext, query: str | None = None) -> dict[str, Any]:
    """On-hand / in-transit / reserved / available. ``query`` narrows to items by code or name (max 5 items)."""
    from app.models import Item
    from app.modules.inventory.stock_availability_service import compute_items_availability

    stmt = select(Item.id, Item.item_code, Item.name).where(Item.tenant_id == ctx.tenant.id)
    q = (query or "").strip()
    if q:
        pattern = _like_pattern(q)
        stmt = stmt.where(or_(Item.item_code.ilike(pattern, escape="\\"), Item.name.ilike(pattern, escape="\\")))
        limit = MAX_STOCK_LOOKUP_ITEMS
    else:
        limit = MAX_STOCK_ITEMS
    items = (await ctx.db.execute(stmt.order_by(Item.id).limit(limit))).all()
    if not items:
        return _blocked("No matching items found.", {"items_checked": 0})
    avail = await compute_items_availability(ctx.db, ctx.tenant.id, [row.id for row in items])
    on_hand = in_transit = reserved = available = 0.0
    rows: list[dict[str, Any]] = []
    for row in items:
        a = avail.get(row.id)
        if a is None:
            continue
        on_hand += a.on_hand
        in_transit += a.in_transit
        reserved += a.reserved
        available += a.available
        if q:
            rows.append(
                {
                    "item": f"{row.item_code} {row.name}"[:60],
                    "on_hand": round(a.on_hand, 4),
                    "in_transit": round(a.in_transit, 4),
                    "reserved": round(a.reserved, 4),
                    "available": round(a.available, 4),
                }
            )
    scope = f"for {len(items)} matching item(s)" if q else f"across the first {len(items)} item(s)"
    return {
        "summary": (
            f"Stock availability {scope}: on hand {on_hand:.2f}, in transit {in_transit:.2f}, "
            f"reserved {reserved:.2f}, available {available:.2f}."
        ),
        "kpis": [
            {"label": "On hand", "value": f"{on_hand:.2f}", "unit": "qty"},
            {"label": "In transit", "value": f"{in_transit:.2f}", "unit": "qty"},
            {"label": "Reserved", "value": f"{reserved:.2f}", "unit": "qty"},
            {"label": "Available", "value": f"{available:.2f}", "unit": "qty"},
        ],
        "rows": rows,
        "data": {
            "items_checked": len(items),
            "on_hand": round(on_hand, 4),
            "in_transit": round(in_transit, 4),
            "reserved": round(reserved, 4),
            "available": round(available, 4),
            "scoped_by_query": bool(q),
        },
    }


async def compute_order_tna_heatmap(ctx: AgentContext, weeks: int = 8) -> dict[str, Any]:
    from app.common.tenant_feature_keys import is_order_risk_score_enabled
    from app.modules.merch.order_risk_service import MAX_HEATMAP_WEEKS, build_tna_heatmap

    if not is_order_risk_score_enabled(ctx.tenant.feature_flags):
        return _blocked("Order risk / TNA heatmap is off for this company (order_risk_score_enabled).", {"enabled": False})
    weeks = max(1, min(int(weeks or 8), MAX_HEATMAP_WEEKS))
    heat = await build_tna_heatmap(ctx.db, tenant_id=ctx.tenant.id, weeks=weeks)
    columns = [c.label for c in heat.columns]
    overdue = 0
    rows: list[dict[str, Any]] = []
    for r in heat.rows:
        if r.counts:
            overdue += int(r.counts[0])
        row: dict[str, Any] = {"phase": r.phase, "total": r.total}
        for label, count in zip(columns[:4], r.counts[:4]):
            row[label] = count
        rows.append(row)
    return {
        "summary": f"{overdue} open TNA milestone(s) are overdue; heatmap covers the next {weeks} week(s).",
        "kpis": [{"label": "Overdue milestones", "value": str(overdue), "unit": "count"}],
        "rows": rows[:12],
        "data": {"enabled": True, "weeks": weeks, "overdue_milestones": overdue, "phases": len(heat.rows)},
    }


# =====================================================================================================================
# R1-3 completion: 21 more thin read-only wrappers. Lazy service imports keep startup safe and avoid import cycles.
# =====================================================================================================================
MAX_ROWS = 10
MAX_CELL_CHARS = 80
ENTITY_PROFIT_KINDS = ("order", "style", "buyer", "master_contract")


def _jsonable(value: Any) -> Any:
    """Plain JSON-safe copy: pydantic / dataclass -> dict, Decimal -> decimal string, dates -> ISO text."""
    import dataclasses
    import datetime as _dt

    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Decimal):
        return _money(value)
    if isinstance(value, (_dt.datetime, _dt.date)):
        return value.isoformat()
    if hasattr(value, "model_dump"):
        return _jsonable(value.model_dump(mode="json"))
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return _jsonable(dataclasses.asdict(value))
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v) for v in value]
    return str(value)[:MAX_CELL_CHARS]


def _slim_row(row: Any) -> dict[str, Any]:
    """Keep only scalar cells of a row (short text), so tool output stays small and flat."""
    if not isinstance(row, dict):
        return {"value": str(row)[:MAX_CELL_CHARS]}
    out: dict[str, Any] = {}
    for k, v in row.items():
        if isinstance(v, str):
            out[k] = v[:MAX_CELL_CHARS]
        elif v is None or isinstance(v, (bool, int, float)):
            out[k] = v
    return out


def _scalar_kpis(payload: dict[str, Any], keys: tuple[str, ...] | None = None, limit: int = 6) -> list[dict[str, Any]]:
    """KPI chips from top-level scalar values (named keys first, else the first scalars)."""
    items = [(k, payload.get(k)) for k in keys if k in payload] if keys else list(payload.items())
    kpis: list[dict[str, Any]] = []
    for k, v in items:
        if isinstance(v, bool) or not isinstance(v, (int, float, str)) or v == "":
            continue
        kpis.append({"label": str(k).replace("_", " ").capitalize(), "value": str(v)[:MAX_CELL_CHARS], "unit": ""})
        if len(kpis) >= limit:
            break
    return kpis


def _first_rows(payload: dict[str, Any], keys: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    """First list of objects found under ``keys`` (or any key), trimmed to MAX_ROWS slim rows."""
    candidates = [payload.get(k) for k in keys] if keys else list(payload.values())
    for cand in candidates:
        if isinstance(cand, list) and cand and isinstance(cand[0], dict):
            return [_slim_row(r) for r in cand[:MAX_ROWS]]
    return []


def _pack(
    summary: str,
    payload: dict[str, Any],
    *,
    kpi_keys: tuple[str, ...] | None = None,
    row_keys: tuple[str, ...] = (),
) -> dict[str, Any]:
    clean = _jsonable(payload)
    clean = clean if isinstance(clean, dict) else {"value": clean}
    rows = _first_rows(clean, row_keys)
    return {
        "summary": summary,
        "kpis": _scalar_kpis(clean, kpi_keys),
        "rows": rows,
        "data": {k: v for k, v in clean.items() if isinstance(v, (str, int, float, bool)) or v is None},
    }


def _need(name: str, value: Any) -> int | None:
    """Positive integer id from a tool argument, else None."""
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def _id_blocked(label: str) -> dict[str, Any]:
    return _blocked(f"Tell me which {label} to check (a numeric id is required).", {"missing": label})


async def _http_gate_blocked(awaitable: Any, label: str) -> dict[str, Any] | None:
    """Run a router-style permission check; map its HTTPException to a blocked payload (fail closed)."""
    from fastapi import HTTPException

    try:
        await awaitable
    except HTTPException:
        return _blocked(f"{label} is not available to you.", {"enabled": False})
    return None


# ---- Finance ----------------------------------------------------------------------------------------------------
async def compute_party_aging(ctx: AgentContext, party_type: str | None = None) -> dict[str, Any]:
    from app.modules.finance.party_ledger_service import get_party_aging_report

    ptype = (party_type or "").strip().upper() or None
    if ptype and ptype not in ("CUSTOMER", "VENDOR", "BUYER", "SUPPLIER", "LENDER", "OTHER"):
        ptype = None
    out = await get_party_aging_report(ctx.db, ctx.tenant.id, party_type=ptype)
    ccy = (ctx.tenant.base_currency or "BDT").upper()
    parties = [p for p in out.get("parties") or [] if isinstance(p, dict)]
    parties.sort(key=lambda p: Decimal(str(p.get("total_overdue") or 0)), reverse=True)
    grand = out.get("grand_total") or {}
    rows = [
        {
            "party": str(p.get("party_name"))[:60],
            "type": p.get("party_type"),
            "total_overdue": _money(p.get("total_overdue")),
            "days_91_plus": _money(p.get("days_91_plus")),
        }
        for p in parties[:MAX_ROWS]
    ]
    return {
        "summary": (
            f"Party aging as of {out.get('as_of_date')}: {len(parties)} active part(ies), total overdue "
            f"{_money(grand.get('total_overdue'))} {ccy}; 91+ days {_money(grand.get('days_91_plus'))} {ccy}."
        ),
        "kpis": [
            {"label": label, "value": _money(grand.get(key)), "unit": ccy}
            for label, key in (
                ("Not due", "not_due"),
                ("1-30 days", "days_1_30"),
                ("31-60 days", "days_31_60"),
                ("61-90 days", "days_61_90"),
                ("91+ days", "days_91_plus"),
                ("Total overdue", "total_overdue"),
            )
        ],
        "rows": rows,
        "data": {
            "as_of_date": out.get("as_of_date"),
            "parties": len(parties),
            "grand_total": {k: _money(v) for k, v in grand.items()},
            "currency": ccy,
        },
    }


async def compute_overdue_amounts(ctx: AgentContext) -> dict[str, Any]:
    from app.models import PartyLedger
    from app.modules.finance.party_ledger_service import get_overdue_amounts, get_party_names

    ledgers = list(
        (
            await ctx.db.execute(
                select(PartyLedger)
                .where(PartyLedger.tenant_id == ctx.tenant.id, PartyLedger.is_active.is_(True))
                .order_by(PartyLedger.id)
                .limit(2000)
            )
        )
        .scalars()
        .all()
    )
    overdue = await get_overdue_amounts(ctx.db, [pl.id for pl in ledgers])
    ccy = (ctx.tenant.base_currency or "BDT").upper()
    total = sum((Decimal(str(v)) for v in overdue.values()), Decimal("0"))
    top = sorted(overdue.items(), key=lambda kv: Decimal(str(kv[1])), reverse=True)[:MAX_ROWS]
    names = await get_party_names(ctx.db, [pl for pl in ledgers if pl.id in {i for i, _ in top}]) if top else {}
    rows = [{"party": str(names.get(i, f"Ledger {i}"))[:60], "overdue": _money(v)} for i, v in top]
    return {
        "summary": f"{len(overdue)} part(ies) have overdue bills totalling {_money(total)} {ccy}.",
        "kpis": [
            {"label": "Parties overdue", "value": str(len(overdue)), "unit": "count"},
            {"label": "Total overdue", "value": _money(total), "unit": ccy},
        ],
        "rows": rows,
        "data": {"parties_overdue": len(overdue), "total_overdue": _money(total), "currency": ccy},
    }


async def compute_lc_exposure(ctx: AgentContext, master_contract_id: int | None = None) -> dict[str, Any]:
    """One master contract's LC exposure when an id is given, else the BTB maturity ladder for the company."""
    from app.modules.finance import exposure_service

    mc_id = _need("master_contract_id", master_contract_id)
    if mc_id:
        out = await exposure_service.compute_master_lc_exposure(ctx.db, tenant_id=ctx.tenant.id, master_contract_id=mc_id)
        if out is None:
            return _blocked("Master contract not found.", {"found": False})
        return _pack(f"LC exposure for master contract {mc_id}.", out, row_keys=("btbs", "btb_lcs", "rows"))
    ladder = await exposure_service.build_maturity_ladder(ctx.db, tenant_id=ctx.tenant.id)
    rows = [_slim_row(_jsonable(r)) for r in list(ladder or [])[:MAX_ROWS]]
    return {
        "summary": f"BTB maturity ladder has {len(ladder or [])} tranche(s).",
        "kpis": [{"label": "Maturity tranches", "value": str(len(ladder or [])), "unit": "count"}],
        "rows": rows,
        "data": {"tranches": len(ladder or [])},
    }


async def compute_period_close_readiness(ctx: AgentContext, period_id: int | None = None) -> dict[str, Any]:
    from app.modules.finance.period_close_readiness_service import build_period_close_readiness

    pid = _need("period_id", period_id)
    if not pid:
        return _id_blocked("accounting period")
    out = await build_period_close_readiness(ctx.db, tenant_id=ctx.tenant.id, period_id=pid)
    if out is None:
        return _blocked("Accounting period not found.", {"found": False})
    return _pack(f"Close readiness for accounting period {pid}.", out, row_keys=("checks", "items", "rows"))


async def compute_entity_profit(
    ctx: AgentContext,
    kind: str | None = None,
    entity_id: int | None = None,
    from_date: str | None = None,
    to_date: str | None = None,
) -> dict[str, Any]:
    from datetime import date

    from app.common.permissions import PERMISSION_MIS_REPORT_VIEW, assert_soft_permission_allowed
    from app.common.tenant_feature_keys import is_finance_control_tower_v2_enabled
    from app.modules.finance.control.profitability_service import build_entity_profit

    k = (kind or "").strip().lower()
    eid = _need("entity_id", entity_id)
    if k not in ENTITY_PROFIT_KINDS or not eid:
        return _blocked(
            f"Profit needs a kind ({', '.join(ENTITY_PROFIT_KINDS)}) and a numeric entity id.", {"missing": "kind/entity_id"}
        )
    if not is_finance_control_tower_v2_enabled(ctx.tenant.feature_flags):
        return _blocked("Profitability is off for this company (finance control tower).", {"enabled": False})
    denied = await _http_gate_blocked(
        assert_soft_permission_allowed(ctx.db, ctx.user, ctx.tenant.id, permission_key=PERMISSION_MIS_REPORT_VIEW),
        "Profitability",
    )
    if denied:
        return denied
    try:
        d_from = date.fromisoformat(from_date) if from_date else None
        d_to = date.fromisoformat(to_date) if to_date else None
    except ValueError:
        return _blocked("Dates must be YYYY-MM-DD.", {"invalid": "date"})
    try:
        out = await build_entity_profit(ctx.db, ctx.tenant, kind=k, entity_id=eid, from_date=d_from, to_date=d_to)
    except LookupError:
        return _blocked("That record was not found.", {"found": False})
    data = _jsonable(out)
    ccy = str(data.get("base_currency") or ctx.tenant.base_currency or "BDT")
    return {
        "summary": (
            f"{k} {eid}: gross profit {_money(data.get('gross_profit'))} {ccy}, nett profit "
            f"{_money(data.get('nett_profit'))} {ccy}, margin {data.get('margin_percent')}%."
        ),
        "kpis": [
            {"label": "Gross profit", "value": _money(data.get("gross_profit")), "unit": ccy},
            {"label": "Nett profit", "value": _money(data.get("nett_profit")), "unit": ccy},
        ],
        "rows": [],
        "data": {
            "kind": k,
            "entity_id": eid,
            "gross_profit": _money(data.get("gross_profit")),
            "nett_profit": _money(data.get("nett_profit")),
            "margin_percent": data.get("margin_percent"),
            "currency": ccy,
            "warnings": len(data.get("warnings") or []),
        },
    }


# ---- Inventory --------------------------------------------------------------------------------------------------
async def compute_abc_analysis(ctx: AgentContext, abc_class: str | None = None) -> dict[str, Any]:
    """Reads the stored ABC class per item (``get_abc_report``); never recomputes or writes item classes."""
    from app.modules.inventory.abc_analysis_service import get_abc_report

    cls = (abc_class or "").strip().upper()
    out = await get_abc_report(ctx.db, ctx.tenant.id, abc_class=cls if cls in ("A", "B", "C") else None)
    classes = out.get("classes") or {}
    rows = [
        {"class": c, "items": (classes.get(c) or {}).get("item_count", 0), "value": _money((classes.get(c) or {}).get("total_value"))}
        for c in ("A", "B", "C")
    ]
    top = [_slim_row(r) for r in list(out.get("items") or [])[:MAX_ROWS]] if cls in ("A", "B", "C") else []
    return {
        "summary": f"ABC report: {out.get('total_items')} item(s), total stock value {_money(out.get('total_value'))}.",
        "kpis": [
            {"label": f"Class {r['class']} items", "value": str(r["items"]), "unit": "count"} for r in rows
        ],
        "rows": top or rows,
        "data": {"total_items": out.get("total_items"), "total_value": _money(out.get("total_value")), "classes": rows},
    }


async def compute_low_stock(ctx: AgentContext) -> dict[str, Any]:
    from app.modules.inventory.stock_batch_service import get_low_stock_items

    items = await get_low_stock_items(ctx.db, ctx.tenant.id)
    rows = [_slim_row(_jsonable(r)) for r in items[:MAX_ROWS]]
    return {
        "summary": f"{len(items)} active item(s) are at or below their reorder level.",
        "kpis": [{"label": "Low-stock items", "value": str(len(items)), "unit": "count"}],
        "rows": rows,
        "data": {"low_stock_items": len(items)},
    }


async def compute_style_control(ctx: AgentContext, style_id: int | None = None) -> dict[str, Any]:
    from app.common.tenant_feature_keys import is_material_control_hub_v1_enabled
    from app.modules.material_control.style_control_service import build_style_control_sheet

    if not is_material_control_hub_v1_enabled(ctx.tenant.feature_flags):
        return _blocked("Material control is off for this company (material_control_hub_v1).", {"enabled": False})
    sid = _need("style_id", style_id)
    if not sid:
        return _id_blocked("style")
    out = await build_style_control_sheet(ctx.db, tenant_id=ctx.tenant.id, style_id=sid)
    if out is None:
        return _blocked("Style not found.", {"found": False})
    data = _jsonable(out)
    return _pack(
        f"Style control sheet for {data.get('style_code')}: {len(data.get('orders') or [])} order(s).",
        data,
        row_keys=("orders",),
    )


async def compute_budget_watchlist(ctx: AgentContext) -> dict[str, Any]:
    from app.common.tenant_feature_keys import is_material_budget_plan_v1_enabled
    from app.modules.material_control.budget_watchlist_service import build_leak_watchlist

    if not is_material_budget_plan_v1_enabled(ctx.tenant.feature_flags):
        return _blocked("Material budget watchlist is off for this company (material_budget_plan_v1).", {"enabled": False})
    out = _jsonable(await build_leak_watchlist(ctx.db, tenant_id=ctx.tenant.id, as_of=today_local(ctx.tenant)))
    rows = []
    for name, block in out.items():
        if isinstance(block, dict):
            rows.append({"leak": name, **{k: v for k, v in block.items() if isinstance(v, (str, int, float))}})
    return {
        "summary": f"Material leak watchlist: {len(rows)} bucket(s) checked.",
        "kpis": [{"label": "Leak buckets", "value": str(len(rows)), "unit": "count"}],
        "rows": rows[:MAX_ROWS],
        "data": {"buckets": len(rows)},
    }


async def compute_material_variance(ctx: AgentContext, order_id: int | None = None) -> dict[str, Any]:
    from fastapi import HTTPException

    from app.modules.inventory.material_control_variance_service import build_order_material_variance

    oid = _need("order_id", order_id)
    if not oid:
        return _id_blocked("order")
    try:
        out = await build_order_material_variance(ctx.db, tenant_id=ctx.tenant.id, order_id=oid)
    except HTTPException:
        return _blocked("Order not found.", {"found": False})
    if not out:
        return _blocked("Order not found.", {"found": False})
    return _pack(f"Material variance for order {oid}.", out, row_keys=("lines", "items", "rows"))


# ---- Merch / Commercial -----------------------------------------------------------------------------------------
async def compute_customer_360(ctx: AgentContext, customer_id: int | None = None) -> dict[str, Any]:
    from app.modules.customers.customer_360_service import get_customer_360

    cid = _need("customer_id", customer_id)
    if not cid:
        return _id_blocked("customer")
    if ctx.user is None or ctx.user.tenant_id != ctx.tenant.id:
        return _blocked("Customer 360 is not available to you.", {})
    out = await get_customer_360(
        ctx.db, tenant=ctx.tenant, user=ctx.user, customer_id=cid, sections=["summary"], limit=5
    )
    if out is None:
        return _blocked("Customer not found.", {"found": False})
    data = _jsonable(out)
    summary_section = (data.get("sections") or {}).get("summary")
    flat = summary_section if isinstance(summary_section, dict) else {}
    return {
        "summary": f"Customer 360 summary for customer {cid}.",
        "kpis": _scalar_kpis(_jsonable(flat)),
        "rows": [],
        "data": {"customer_id": cid, **{k: v for k, v in _jsonable(flat).items() if isinstance(v, (str, int, float, bool))}},
    }


async def compute_merch_control_tower(ctx: AgentContext) -> dict[str, Any]:
    from app.modules.merch.merch_control_tower_service import build_merch_control_tower_summary

    out = _jsonable(await build_merch_control_tower_summary(ctx.db, tenant_id=ctx.tenant.id))
    kpis = []
    for key in ("orders_with_drift", "pending_change_requests", "planning_risk", "sample_pending", "sample_overdue_target"):
        if isinstance(out.get(key), (int, float)):
            kpis.append({"label": key.replace("_", " ").capitalize(), "value": str(out[key]), "unit": "count"})
    return {
        "summary": (
            f"Merch control tower: {out.get('orders_with_drift', 0)} order(s) with drift, "
            f"{out.get('pending_change_requests', 0)} pending change request(s), "
            f"{out.get('planning_risk', 0)} planning risk(s)."
        ),
        "kpis": kpis,
        "rows": [],
        "data": {k: v for k, v in out.items() if isinstance(v, (int, float, str)) and k != "generated_at"},
    }


async def compute_costing_variance(ctx: AgentContext, order_id: int | None = None) -> dict[str, Any]:
    from app.modules.merch.costing_variance_service import build_order_cost_variance
    from app.modules.mfg_intelligence.finance_gate import may_view_mfg_finance

    oid = _need("order_id", order_id)
    if not oid:
        return _id_blocked("order")
    # Cost data is money: same strict gate as the cost-at-completion page (fails closed).
    if not await may_view_mfg_finance(ctx.db, ctx.user, ctx.tenant):
        return _blocked("Costing variance is not available to you.", {"enabled": False})
    out = await build_order_cost_variance(ctx.db, tenant_id=ctx.tenant.id, order_id=oid)
    if not out:
        return _blocked("Order not found.", {"found": False})
    return _pack(f"Costing variance for order {oid}.", out, row_keys=("lines", "items", "rows"))


async def compute_pi_outstanding(ctx: AgentContext, pi_id: int | None = None) -> dict[str, Any]:
    from app.models import ProformaInvoice
    from app.modules.commercial.proforma_receipt_service import get_proforma_outstanding

    pid = _need("pi_id", pi_id)
    if not pid:
        return _id_blocked("proforma invoice")
    pi = await ctx.db.get(ProformaInvoice, pid)
    if pi is None or pi.tenant_id != ctx.tenant.id:
        return _blocked("Proforma invoice not found.", {"found": False})
    data = _jsonable(await get_proforma_outstanding(ctx.db, tenant_id=ctx.tenant.id, pi=pi))
    ccy = str(data.get("currency") or "")
    return {
        "summary": (
            f"PI {pid}: amount {data.get('pi_amount')} {ccy}, outstanding for new receipts "
            f"{data.get('outstanding_for_new')} {ccy}, outstanding after posted receipts {data.get('outstanding_posted')} {ccy}."
        ),
        "kpis": [
            {"label": "PI amount", "value": str(data.get("pi_amount")), "unit": ccy},
            {"label": "Outstanding (new)", "value": str(data.get("outstanding_for_new")), "unit": ccy},
            {"label": "Outstanding (posted)", "value": str(data.get("outstanding_posted")), "unit": ccy},
        ],
        "rows": [],
        "data": data,
    }


async def compute_ci_outstanding(ctx: AgentContext, invoice_id: int | None = None) -> dict[str, Any]:
    from app.models import CommercialInvoice
    from app.modules.commercial.commercial_invoice_service import get_ci_outstanding

    iid = _need("invoice_id", invoice_id)
    if not iid:
        return _id_blocked("commercial invoice")
    inv = await ctx.db.get(CommercialInvoice, iid)
    if inv is None or inv.tenant_id != ctx.tenant.id:
        return _blocked("Commercial invoice not found.", {"found": False})
    data = _jsonable(await get_ci_outstanding(ctx.db, tenant_id=ctx.tenant.id, invoice=inv))
    ccy = str(data.get("currency") or "")
    return {
        "summary": (
            f"Commercial invoice {iid}: total {data.get('total_amount')} {ccy}, outstanding for new receipts "
            f"{data.get('outstanding_for_new')} {ccy}, outstanding after posted receipts {data.get('outstanding_posted')} {ccy}."
        ),
        "kpis": [
            {"label": "Invoice total", "value": str(data.get("total_amount")), "unit": ccy},
            {"label": "Outstanding (new)", "value": str(data.get("outstanding_for_new")), "unit": ccy},
            {"label": "Outstanding (posted)", "value": str(data.get("outstanding_posted")), "unit": ccy},
        ],
        "rows": [],
        "data": data,
    }


# ---- Production / HR --------------------------------------------------------------------------------------------
def _mfg_intel_off() -> dict[str, Any]:
    return _blocked("Manufacturing Intelligence is off for this company (manufacturing_intelligence_v1).", {"enabled": False})


def _mfg_on(ctx: AgentContext) -> bool:
    from app.common.tenant_feature_keys import is_manufacturing_intelligence_v1_enabled

    return bool(is_manufacturing_intelligence_v1_enabled(ctx.tenant.feature_flags))


def _predictive_on(ctx: AgentContext) -> bool:
    from app.modules.mfg_intelligence.flags import predictive_on

    return bool(predictive_on(ctx.tenant))


async def compute_line_loading(ctx: AgentContext, days: int = 14) -> dict[str, Any]:
    from datetime import timedelta

    from app.modules.mfg_intelligence.flags import integrated_planning_on
    from app.modules.mfg_intelligence.line_loading_service import line_loading_payload

    if not _mfg_on(ctx):
        return _mfg_intel_off()
    days = max(1, min(int(days or 14), 31))
    start = today_local(ctx.tenant)
    integrated = integrated_planning_on(ctx.tenant)
    out = _jsonable(
        await line_loading_payload(
            ctx.db,
            ctx.tenant.id,
            window_start=start,
            window_end=start + timedelta(days=days - 1),
            include_tentative=integrated,
            style_standard_smv=integrated,
        )
    )
    return {
        "summary": (
            f"Line loading for the next {days} day(s): {len(out.get('rows') or [])} plan row(s), "
            f"{len(out.get('unresolved_rows') or [])} unresolved."
        ),
        "kpis": [
            {"label": "Plan rows", "value": str(len(out.get("rows") or [])), "unit": "count"},
            {"label": "Unresolved rows", "value": str(len(out.get("unresolved_rows") or [])), "unit": "count"},
        ],
        "rows": _first_rows(out, ("line_days",)),
        "data": {"days": days, "truncated": bool(out.get("truncated")), "notices": list(out.get("notices") or [])[:5]},
    }


async def compute_order_readiness(ctx: AgentContext, order_id: int | None = None) -> dict[str, Any]:
    from app.models import Order
    from app.modules.mfg_intelligence.flags import allocation_v1_on, order_bom_readiness_v2_on
    from app.modules.mfg_intelligence.readiness_service import build_order_readiness

    if not _mfg_on(ctx):
        return _mfg_intel_off()
    oid = _need("order_id", order_id)
    if not oid:
        return _id_blocked("order")
    order = await ctx.db.get(Order, oid)
    if order is None or order.tenant_id != ctx.tenant.id:
        return _blocked("Order not found.", {"found": False})
    out = await build_order_readiness(
        ctx.db,
        ctx.tenant.id,
        order,
        today=today_local(ctx.tenant),
        order_bom_v2=order_bom_readiness_v2_on(ctx.tenant),
        allocation_v1=allocation_v1_on(ctx.tenant),
    )
    data = _jsonable(out)
    return _pack(
        f"Readiness for order {oid}: overall {data.get('overall') or data.get('status') or 'see dimensions'}.",
        data,
        row_keys=("dimensions",),
    )


async def compute_empirical_efficiency(ctx: AgentContext) -> dict[str, Any]:
    from datetime import timedelta

    from app.modules.mfg_intelligence.empirical_efficiency_service import line_efficiency_payload, load_efficiency_history
    from app.modules.mfg_intelligence.flags import integrated_planning_on

    if not _predictive_on(ctx):
        return _blocked("Predictive intelligence is off for this company (mfg_predictive_intelligence_v1).", {"enabled": False})
    end = today_local(ctx.tenant) - timedelta(days=1)
    history = await load_efficiency_history(
        ctx.db, ctx.tenant.id, date_to=end, integrated_planning=integrated_planning_on(ctx.tenant)
    )
    out = _jsonable(line_efficiency_payload(history))
    lines = out.get("lines") or []
    return {
        "summary": f"Empirical efficiency is available for {len(lines)} line(s) up to {end.isoformat()}.",
        "kpis": [{"label": "Lines", "value": str(len(lines)), "unit": "count"}],
        "rows": [_slim_row(r) for r in lines[:MAX_ROWS]],
        "data": {"lines": len(lines), "date_to": end.isoformat()},
    }


async def compute_mfg_anomalies(ctx: AgentContext, days: int = 7) -> dict[str, Any]:
    from datetime import timedelta

    from app.modules.mfg_intelligence.anomaly_service import anomalies_payload
    from app.modules.mfg_intelligence.flags import integrated_planning_on

    if not _predictive_on(ctx):
        return _blocked("Predictive intelligence is off for this company (mfg_predictive_intelligence_v1).", {"enabled": False})
    days = max(1, min(int(days or 7), 31))
    end = today_local(ctx.tenant)
    out = _jsonable(
        await anomalies_payload(
            ctx.db,
            ctx.tenant.id,
            date_from=end - timedelta(days=days - 1),
            date_to=end,
            integrated_planning=integrated_planning_on(ctx.tenant),
        )
    )
    anomalies = out.get("anomalies") or []
    return {
        "summary": f"{len(anomalies)} production anomal(ies) found in the last {days} day(s).",
        "kpis": [{"label": "Anomalies", "value": str(len(anomalies)), "unit": "count"}],
        "rows": [_slim_row(r) for r in anomalies[:MAX_ROWS]],
        "data": {"anomalies": len(anomalies), "days": days},
    }


async def compute_crew_gap_ot(ctx: AgentContext) -> dict[str, Any]:
    from app.common.tenant_feature_keys import is_crew_gap_ot_v1_enabled
    from app.modules.production.crew_gap_ot_service import build_crew_gap_ot_report
    from app.modules.production.manpower_floor_router import _require_manpower_or_planning_read

    if not is_crew_gap_ot_v1_enabled(ctx.tenant.feature_flags):
        return _blocked("Crew gap / OT advisory is off for this company (crew_gap_ot_v1).", {"enabled": False})
    denied = await _http_gate_blocked(_require_manpower_or_planning_read(ctx.db, ctx.user, ctx.tenant), "Crew gap / OT")
    if denied:
        return denied
    out = await build_crew_gap_ot_report(ctx.db, ctx.tenant, limit=MAX_ROWS * 5)
    return _pack("Crew gap and advisory overtime hours for today.", out, row_keys=("rows", "lines", "items"))


async def compute_daily_attendance_manpower(ctx: AgentContext, group_by: str = "department") -> dict[str, Any]:
    from app.common.permissions import PERMISSION_HR_MANPOWER_READ, assert_soft_permission_allowed
    from app.common.tenant_feature_keys import is_manpower_control_v1_enabled
    from app.modules.hr_manpower.daily_attendance_service import build_daily_attendance

    if not is_manpower_control_v1_enabled(ctx.tenant.feature_flags):
        return _blocked("Manpower control is off for this company (manpower_control_v1).", {"enabled": False})
    denied = await _http_gate_blocked(
        assert_soft_permission_allowed(ctx.db, ctx.user, ctx.tenant.id, permission_key=PERMISSION_HR_MANPOWER_READ),
        "Manpower attendance",
    )
    if denied:
        return denied
    gb = group_by if group_by in ("department", "section", "line", "category") else "department"
    out = await build_daily_attendance(ctx.db, ctx.tenant.id, on=today_local(ctx.tenant), group_by=gb)  # type: ignore[arg-type]
    return _pack(f"Today's attendance by {gb}.", out, row_keys=("rows", "groups", "items"))


async def compute_smv_ratios(ctx: AgentContext) -> dict[str, Any]:
    from app.common.permissions import PERMISSION_HR_MANPOWER_READ, assert_soft_permission_allowed
    from app.common.tenant_feature_keys import is_manpower_control_v1_enabled, is_manpower_smv_panel_v1_enabled
    from app.modules.hr_manpower.smv_ratios_service import build_ratios

    flags = ctx.tenant.feature_flags
    if not (is_manpower_control_v1_enabled(flags) and is_manpower_smv_panel_v1_enabled(flags)):
        return _blocked("Manpower SMV panel is off for this company (manpower_smv_panel_v1).", {"enabled": False})
    denied = await _http_gate_blocked(
        assert_soft_permission_allowed(ctx.db, ctx.user, ctx.tenant.id, permission_key=PERMISSION_HR_MANPOWER_READ),
        "Manpower ratios",
    )
    if denied:
        return denied
    out = await build_ratios(ctx.db, ctx.tenant.id)
    return _pack("Manpower and SMV ratios against targets.", out, row_keys=("ratios", "rows", "items"))

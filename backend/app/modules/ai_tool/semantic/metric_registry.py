"""Canonical Metric Registry v1 for Instant Answer Box (Enterprise AI Phase 1).

Each metric points at an existing ERP service (or a thin read-only count). Chat, dashboards and
reports should reuse the same compute path so numbers stay consistent. No LLM and no raw SQL from
the model.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Any, Awaitable, Callable

from sqlalchemy import func, select

from app.common.business_date import today_local
from app.modules.ai_tool.agent.catalog import (
    GATE_DASHBOARD,
    GATE_FINANCE,
    GATE_HR,
    GATE_INVENTORY,
    GATE_MFG_PRED,
    GATE_ORDERS,
    GATE_PAYROLL,
    GATE_PRODUCTION,
    AgentContext,
    Gate,
    check_gate,
)
from app.modules.ai_tool.agent.erp_metric_tools import (
    compute_abc_analysis,
    compute_budget_watchlist,
    compute_ci_outstanding,
    compute_costing_variance,
    compute_crew_gap_ot,
    compute_customer_360,
    compute_daily_attendance_manpower,
    compute_empirical_efficiency,
    compute_entity_profit,
    compute_lc_exposure,
    compute_line_loading,
    compute_low_stock,
    compute_material_variance,
    compute_merch_control_tower,
    compute_mfg_anomalies,
    compute_order_readiness,
    compute_overdue_amounts,
    compute_party_aging,
    compute_period_close_readiness,
    compute_pi_outstanding,
    compute_smv_ratios,
    compute_style_control,
    compute_budget_vs_actual,
    compute_cash_runway,
    compute_finance_health,
    compute_order_tna_heatmap,
    compute_stock_availability,
)

ComputeFn = Callable[[AgentContext], Awaitable[dict[str, Any]]]

_OPEN_ORDER_EXCLUDED = ("COMPLETED", "CANCELLED", "CLOSED", "SHIPPED", "DELIVERED")


@dataclass(frozen=True)
class MetricDef:
    metric_id: str
    label: str
    description: str
    aliases: tuple[str, ...]  # English + Bangla / Banglish phrases (lowercase)
    gate: Gate
    href: str
    unit: str
    provenance: str  # Actual | Calculated
    compute: ComputeFn
    tool_name: str  # used for gate cache + audit naming


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _money(value: Any) -> str:
    try:
        return str(Decimal(str(value or 0)).quantize(Decimal("0.0001")))
    except Exception:
        return "0.0000"


async def _open_orders(ctx: AgentContext) -> dict[str, Any]:
    from app.models.merch import Order

    n = int(
        (
            await ctx.db.execute(
                select(func.count(Order.id)).where(
                    Order.tenant_id == ctx.tenant.id,
                    func.upper(Order.status).notin_(_OPEN_ORDER_EXCLUDED),
                )
            )
        ).scalar_one()
        or 0
    )
    return {
        "summary": f"There are {n} open sales order(s).",
        "kpis": [{"label": "Open orders", "value": str(n), "unit": "count"}],
        "data": {"open_orders": n},
    }


async def _pending_approvals(ctx: AgentContext) -> dict[str, Any]:
    from app.modules.ai_tool.tools import get_pending_approvals

    flags = {
        "include_finance": (await check_gate(ctx, "get_ar_ap_due", GATE_FINANCE))[0],
        "include_hr": (await check_gate(ctx, "get_salary_cost", GATE_HR))[0],
        "include_inventory": (await check_gate(ctx, "get_stock_valuation", GATE_INVENTORY))[0],
    }
    raw = await get_pending_approvals(ctx.db, tenant_id=ctx.tenant.id, **flags)
    data = raw.get("data") if isinstance(raw.get("data"), dict) else {}
    total = int(data.get("total_pending") or 0)
    return {
        "summary": raw.get("summary") or f"Total pending approvals: {total}.",
        "kpis": [{"label": "Pending approvals", "value": str(total), "unit": "count"}],
        "data": data,
        "rows": [{"queue": k, "count": v} for k, v in data.items() if k != "total_pending"],
    }


async def _ar_ap_due(ctx: AgentContext) -> dict[str, Any]:
    from app.modules.finance.statements.ar_ap_due_service import ar_ap_due_totals

    as_of = today_local()
    due = await ar_ap_due_totals(ctx.db, ctx.tenant, as_of=as_of)
    ccy = (ctx.tenant.base_currency or "BDT").upper()
    return {
        "summary": (
            f"As of {as_of.isoformat()}: debtors due {_money(due.debtors_due)} {ccy}, "
            f"creditors due {_money(due.creditors_due)} {ccy}."
        ),
        "kpis": [
            {"label": "Debtors due", "value": _money(due.debtors_due), "unit": ccy},
            {"label": "Debtors open", "value": _money(due.debtors_open), "unit": ccy},
            {"label": "Creditors due", "value": _money(due.creditors_due), "unit": ccy},
            {"label": "Creditors open", "value": _money(due.creditors_open), "unit": ccy},
        ],
        "data": {
            "as_of": as_of.isoformat(),
            "source": due.source,
            "debtors_due": _money(due.debtors_due),
            "debtors_open": _money(due.debtors_open),
            "creditors_due": _money(due.creditors_due),
            "creditors_open": _money(due.creditors_open),
            "note": due.note,
        },
    }


async def _stock_valuation(ctx: AgentContext) -> dict[str, Any]:
    from app.modules.inventory.stock_report_queries import stock_valuation_totals

    flags = ctx.tenant.feature_flags if isinstance(ctx.tenant.feature_flags, dict) else {}
    total_value, line_count = await stock_valuation_totals(ctx.db, ctx.tenant.id, flags)
    ccy = (ctx.tenant.base_currency or "BDT").upper()
    value = _money(total_value)
    return {
        "summary": f"Total inventory stock value is {value} {ccy} across {int(line_count or 0)} line(s).",
        "kpis": [
            {"label": "Stock value", "value": value, "unit": ccy},
            {"label": "Valued lines", "value": str(int(line_count or 0)), "unit": "count"},
        ],
        "data": {"total_value": value, "line_count": int(line_count or 0), "currency": ccy},
    }


async def _salary_cost(ctx: AgentContext) -> dict[str, Any]:
    from app.common.permissions import explicit_permission_granted, get_user_role_for_tenant
    from app.modules.hr.salary_cost_service import build_salary_cost

    role = await get_user_role_for_tenant(ctx.db, ctx.user, ctx.tenant.id)
    if not explicit_permission_granted(role=role, permission_key="hr.payroll.manage"):
        return {
            "summary": "Salary cost is hidden for this role (needs hr.payroll.manage).",
            "kpis": [],
            "data": {"allowed": False},
            "blocked": True,
        }
    as_of = today_local()
    payload = await build_salary_cost(ctx.db, ctx.tenant, as_of)
    totals = payload.get("totals") or {}
    bill = str(totals.get("monthly_salary_bill") or "0")
    return {
        "summary": (payload.get("narration") or {}).get("summary")
        or f"Monthly salary bill is {bill} as of {as_of.isoformat()}.",
        "kpis": [
            {"label": "Monthly salary bill", "value": bill, "unit": ctx.tenant.base_currency or "BDT"},
            {
                "label": "Costed employees",
                "value": str(int(payload.get("headcount_costed") or 0)),
                "unit": "count",
            },
        ],
        "data": {
            "as_of": as_of.isoformat(),
            "allowed": True,
            "totals": totals,
            "headcount_costed": payload.get("headcount_costed"),
            "headcount_without_salary": payload.get("headcount_without_salary"),
        },
        "rows": list(payload.get("by_department") or [])[:8],
    }


async def _mfg_capacity_week(ctx: AgentContext) -> dict[str, Any]:
    from app.common.tenant_feature_keys import is_manufacturing_intelligence_v1_enabled
    from app.modules.mfg_intelligence.capacity_service import compute_capacity

    flags = ctx.tenant.feature_flags if isinstance(ctx.tenant.feature_flags, dict) else {}
    if not is_manufacturing_intelligence_v1_enabled(flags):
        return {
            "summary": "Manufacturing Intelligence is off for this company (manufacturing_intelligence_v1).",
            "kpis": [],
            "data": {"enabled": False},
            "blocked": True,
        }
    start = today_local()
    end = start + timedelta(days=6)
    result = await compute_capacity(ctx.db, ctx.tenant.id, window_start=start, window_end=end)
    available = Decimal("0")
    firm_load = Decimal("0")
    known_days = 0
    for line in result.lines or []:
        for day in line.days or []:
            if day.practical_minutes is None:
                continue
            known_days += 1
            available += day.practical_minutes
            firm_load += day.load.firm if day.load is not None else Decimal("0")
    util = None
    if available > 0:
        util = (firm_load / available * Decimal("100")).quantize(Decimal("0.01"))
    kpis = [
        {"label": "Available minutes (7d)", "value": str(available), "unit": "min"},
        {"label": "Firm load minutes (7d)", "value": str(firm_load), "unit": "min"},
    ]
    if util is not None:
        kpis.append({"label": "Utilization", "value": str(util), "unit": "%"})
    return {
        "summary": (
            f"Corrected capacity for {start.isoformat()} to {end.isoformat()}: "
            f"available={available} min, firm load={firm_load} min"
            + (f", utilization={util}%" if util is not None else "")
            + f" across {known_days} line-day(s) with known minutes."
        ),
        "kpis": kpis,
        "data": {
            "window_start": start.isoformat(),
            "window_end": end.isoformat(),
            "available_minutes": str(available),
            "firm_load_minutes": str(firm_load),
            "utilization_pct": str(util) if util is not None else None,
            "known_line_days": known_days,
            "line_count": len(result.lines or []),
            "enabled": True,
        },
    }


METRIC_REGISTRY: tuple[MetricDef, ...] = (
    MetricDef(
        metric_id="open_orders",
        label="Open sales orders",
        description="Count of open (not completed/cancelled/shipped) sales orders.",
        aliases=(
            "open orders",
            "how many orders",
            "running orders",
            "current orders",
            "order count",
            "কতগুলো অর্ডার",
            "অর্ডার কত",
            "চলমান অর্ডার",
        ),
        gate=GATE_ORDERS,
        href="/app/orders",
        unit="count",
        provenance="Actual",
        compute=_open_orders,
        tool_name="metric_open_orders",
    ),
    MetricDef(
        metric_id="pending_approvals",
        label="Pending approvals",
        description="Items waiting for approval across queues the user may see.",
        aliases=(
            "pending approvals",
            "waiting approvals",
            "approval queue",
            "অনুমোদন বাকি",
            "পেন্ডিং অ্যাপ্রুভাল",
        ),
        gate=GATE_DASHBOARD,
        href="/app/approvals",
        unit="count",
        provenance="Actual",
        compute=_pending_approvals,
        tool_name="metric_pending_approvals",
    ),
    MetricDef(
        metric_id="ar_ap_due",
        label="AR / AP due totals",
        description="Debtors and creditors due/open from the tenant AR/AP due source.",
        aliases=(
            "receivables",
            "payables",
            "ar due",
            "ap due",
            "debtors",
            "creditors",
            "outstanding from buyers",
            "money outstanding",
            "বাকি টাকা",
            "পাওনা",
            "দেনা",
            "রিসিভেবল",
            "পেয়েবল",
        ),
        gate=GATE_FINANCE,
        href="/app/accounts/reports",
        unit="money",
        provenance="Calculated",
        compute=_ar_ap_due,
        tool_name="get_ar_ap_due",
    ),
    MetricDef(
        metric_id="stock_valuation",
        label="Inventory stock value",
        description="Total stock valuation across all valued lines (FIFO when available).",
        aliases=(
            "inventory value",
            "stock value",
            "total inventory",
            "stock valuation",
            "স্টক ভ্যালু",
            "ইনভেন্টরি মূল্য",
            "মজুদের মূল্য",
        ),
        gate=GATE_INVENTORY,
        href="/app/inventory/stock-valuation",
        unit="money",
        provenance="Calculated",
        compute=_stock_valuation,
        tool_name="get_stock_valuation",
    ),
    MetricDef(
        metric_id="salary_cost",
        label="Monthly salary cost",
        description="Active employee monthly salary bill (needs hr.payroll.manage).",
        aliases=(
            "salary cost",
            "payroll cost",
            "monthly salary",
            "how much salary",
            "salary this month",
            "বেতন কত",
            "স্যালারি কস্ট",
            "পে রোল",
        ),
        gate=GATE_PAYROLL,
        href="/app/hr",
        unit="money",
        provenance="Calculated",
        compute=_salary_cost,
        tool_name="get_salary_cost",
    ),
    MetricDef(
        metric_id="mfg_capacity_7d",
        label="7-day production capacity",
        description="Corrected capacity for the next 7 days (Manufacturing Intelligence).",
        aliases=(
            "production capacity",
            "capacity next week",
            "line capacity",
            "ক্যাপাসিটি",
            "উৎপাদন ক্ষমতা",
        ),
        gate=GATE_PRODUCTION,
        href="/app/control-tower",
        unit="minutes",
        provenance="Calculated",
        compute=_mfg_capacity_week,
        tool_name="get_mfg_capacity",
    ),
    # Enterprise AI R1-3: computes live in agent/erp_metric_tools.py (read-only, tenant-scoped).
    MetricDef(
        metric_id="budget_vs_actual",
        label="Budget versus actual",
        description="Latest budget total, actual spend and variance.",
        aliases=(
            "budget variance",
            "budget performance",
            "budget status",
            "over budget",
            "budget overrun",
            "বাজেট ভ্যারিয়েন্স",
            "বাজেট বনাম বাস্তব",
        ),
        gate=GATE_FINANCE,
        href="/app/finance/management-performance",
        unit="money",
        provenance="Calculated",
        compute=compute_budget_vs_actual,
        tool_name="get_budget_vs_actual",
    ),
    MetricDef(
        metric_id="cash_runway",
        label="Cash runway",
        description="Months of cash left at the expected net monthly cash flow.",
        aliases=(
            "cash runway",
            "runway months",
            "how long will cash last",
            "cash last",
            "ক্যাশ রানওয়ে",
            "নগদ কতদিন চলবে",
        ),
        gate=GATE_FINANCE,
        href="/app/finance/cash-forecast",
        unit="months",
        provenance="Forecast",
        compute=compute_cash_runway,
        tool_name="get_cash_runway",
    ),
    MetricDef(
        metric_id="finance_health_score",
        label="Finance health score",
        description="Composite finance health score (0-100) with sub-scores.",
        aliases=(
            "finance health",
            "health score",
            "financial health",
            "company health score",
            "আর্থিক স্বাস্থ্য",
            "হেলথ স্কোর",
        ),
        gate=GATE_FINANCE,
        href="/app/finance/cash-forecast",
        unit="score",
        provenance="Calculated",
        compute=compute_finance_health,
        tool_name="get_finance_health_score",
    ),
    MetricDef(
        metric_id="stock_availability",
        label="Stock availability",
        description="On hand, in transit, reserved and available stock (first items).",
        aliases=(
            "stock availability",
            "available stock",
            "stock available",
            "atp stock",
            "মজুদ পাওয়া যাবে",
            "স্টক আছে কি",
        ),
        gate=GATE_INVENTORY,
        href="/app/inventory",
        unit="qty",
        provenance="Calculated",
        compute=compute_stock_availability,
        tool_name="get_stock_availability",
    ),
    MetricDef(
        metric_id="order_tna_heatmap",
        label="Order TNA heatmap",
        description="Open TNA milestones that are overdue or due soon, per phase.",
        aliases=(
            "tna heatmap",
            "overdue tna",
            "tna overdue",
            "late milestones",
            "টিএনএ হিটম্যাপ",
            "টিএনএ দেরি",
        ),
        gate=GATE_ORDERS,
        href="/app/orders",
        unit="count",
        provenance="Calculated",
        compute=compute_order_tna_heatmap,
        tool_name="get_order_tna_heatmap",
    ),
    MetricDef(
        metric_id='party_aging',
        label='Party aging',
        description='Overdue receivables / payables by age bucket and top overdue parties.',
        aliases=('party aging', 'debtor aging', 'creditor aging', 'ageing report', 'receivable aging'),
        gate=GATE_FINANCE,
        href='/app/accounts/reports',
        unit='BDT',
        provenance='Calculated',
        compute=compute_party_aging,
        tool_name='get_party_aging',
    ),
    MetricDef(
        metric_id='overdue_amounts',
        label='Overdue amounts',
        description='Total overdue party bills and the parties with the most overdue.',
        aliases=('overdue amounts', 'overdue bills', 'total overdue', 'who is overdue'),
        gate=GATE_FINANCE,
        href='/app/accounts/reports',
        unit='BDT',
        provenance='Actual',
        compute=compute_overdue_amounts,
        tool_name='get_overdue_amounts',
    ),
    MetricDef(
        metric_id='lc_exposure',
        label='LC exposure',
        description='LC exposure for a master contract or the BTB maturity ladder.',
        aliases=('lc exposure', 'btb maturity ladder', 'maturity ladder'),
        gate=GATE_FINANCE,
        href='/app/finance/cash-forecast',
        unit='BDT',
        provenance='Calculated',
        compute=compute_lc_exposure,
        tool_name='get_lc_exposure',
    ),
    MetricDef(
        metric_id='period_close_readiness',
        label='Period close readiness',
        description='Checklist of what blocks closing an accounting period.',
        aliases=("period close readiness", "close readiness",),
        gate=GATE_FINANCE,
        href='/app/accounts/reports',
        unit='',
        provenance='Calculated',
        compute=compute_period_close_readiness,
        tool_name='get_period_close_readiness',
    ),
    MetricDef(
        metric_id='entity_profit',
        label='Entity profit',
        description='Gross / nett profit for an order, style, buyer or master contract.',
        aliases=("entity profit", "profit by order", "profit by style",),
        gate=GATE_FINANCE,
        href='/app/finance/management-performance',
        unit='BDT',
        provenance='Calculated',
        compute=compute_entity_profit,
        tool_name='get_entity_profit',
    ),
    MetricDef(
        metric_id='abc_analysis',
        label='ABC analysis',
        description='Stock items by ABC class (stored classes).',
        aliases=('abc analysis', 'abc classification', 'abc report'),
        gate=GATE_INVENTORY,
        href='/app/inventory',
        unit='count',
        provenance='Calculated',
        compute=compute_abc_analysis,
        tool_name='get_abc_analysis',
    ),
    MetricDef(
        metric_id='low_stock',
        label='Low stock items',
        description='Active items at or below their reorder level.',
        aliases=('low stock', 'below reorder level', 'reorder level items', 'কম স্টক'),
        gate=GATE_INVENTORY,
        href='/app/inventory',
        unit='count',
        provenance='Actual',
        compute=compute_low_stock,
        tool_name='get_low_stock',
    ),
    MetricDef(
        metric_id='style_control',
        label='Style control sheet',
        description='Orders and chain health for one style.',
        aliases=("style control sheet", "style control",),
        gate=GATE_INVENTORY,
        href='/app/inventory/material-control',
        unit='',
        provenance='Calculated',
        compute=compute_style_control,
        tool_name='get_style_control',
    ),
    MetricDef(
        metric_id='budget_watchlist',
        label='Material leak watchlist',
        description='Five material cost-leak buckets (remnants, unbilled GRN, overbuy, QC, loss).',
        aliases=('leak watchlist', 'material leak', 'cost leak watchlist'),
        gate=GATE_INVENTORY,
        href='/app/inventory/material-control',
        unit='count',
        provenance='Calculated',
        compute=compute_budget_watchlist,
        tool_name='get_budget_watchlist',
    ),
    MetricDef(
        metric_id='material_variance',
        label='Material variance',
        description='Quoted vs BOM vs actual material variance for one order.',
        aliases=("material variance", "bom variance",),
        gate=GATE_INVENTORY,
        href='/app/inventory/material-control',
        unit='',
        provenance='Calculated',
        compute=compute_material_variance,
        tool_name='get_material_variance',
    ),
    MetricDef(
        metric_id='customer_360',
        label='Customer 360',
        description='Customer summary across merch, commercial and finance.',
        aliases=("customer 360", "customer360",),
        gate=GATE_ORDERS,
        href='/app/customers',
        unit='',
        provenance='Calculated',
        compute=compute_customer_360,
        tool_name='get_customer_360',
    ),
    MetricDef(
        metric_id='merch_control_tower',
        label='Merch control tower',
        description='Merchandising counts: drift, change requests, BOM status, TNA, samples.',
        aliases=('merch control tower', 'merchandising control tower', 'merch dashboard'),
        gate=GATE_ORDERS,
        href='/app/orders',
        unit='count',
        provenance='Calculated',
        compute=compute_merch_control_tower,
        tool_name='get_merch_control_tower',
    ),
    MetricDef(
        metric_id='costing_variance',
        label='Costing variance',
        description='Quoted vs actual material cost variance for one order.',
        aliases=("costing variance", "cost variance",),
        gate=GATE_ORDERS,
        href='/app/orders',
        unit='BDT',
        provenance='Calculated',
        compute=compute_costing_variance,
        tool_name='get_costing_variance',
    ),
    MetricDef(
        metric_id='pi_outstanding',
        label='PI outstanding',
        description='Proforma invoice amount still outstanding.',
        aliases=("pi outstanding", "proforma outstanding",),
        gate=GATE_ORDERS,
        href='/app/orders',
        unit='',
        provenance='Calculated',
        compute=compute_pi_outstanding,
        tool_name='get_pi_outstanding',
    ),
    MetricDef(
        metric_id='ci_outstanding',
        label='CI outstanding',
        description='Commercial invoice amount still outstanding.',
        aliases=("ci outstanding", "commercial invoice outstanding",),
        gate=GATE_ORDERS,
        href='/app/orders',
        unit='',
        provenance='Calculated',
        compute=compute_ci_outstanding,
        tool_name='get_ci_outstanding',
    ),
    MetricDef(
        metric_id='line_loading',
        label='Line loading',
        description='Sewing line loading for the next 14 days.',
        aliases=('line loading', 'sewing line load', 'line load next'),
        gate=GATE_MFG_PRED,
        href='/app/control-tower',
        unit='count',
        provenance='Calculated',
        compute=compute_line_loading,
        tool_name='get_line_loading',
    ),
    MetricDef(
        metric_id='order_readiness',
        label='Order readiness',
        description='Production readiness dimensions for one order.',
        aliases=("order readiness", "production readiness",),
        gate=GATE_MFG_PRED,
        href='/app/control-tower',
        unit='',
        provenance='Calculated',
        compute=compute_order_readiness,
        tool_name='get_order_readiness',
    ),
    MetricDef(
        metric_id='empirical_efficiency',
        label='Empirical line efficiency',
        description='Observed sewing line efficiency from recent production.',
        aliases=('empirical efficiency', 'observed line efficiency', 'actual line efficiency'),
        gate=GATE_MFG_PRED,
        href='/app/control-tower',
        unit='count',
        provenance='Calculated',
        compute=compute_empirical_efficiency,
        tool_name='get_empirical_efficiency',
    ),
    MetricDef(
        metric_id='mfg_anomalies',
        label='Production anomalies',
        description='Unusual efficiency, rejection or output in recent days.',
        aliases=('production anomalies', 'mfg anomalies', 'unusual efficiency'),
        gate=GATE_MFG_PRED,
        href='/app/control-tower',
        unit='count',
        provenance='Calculated',
        compute=compute_mfg_anomalies,
        tool_name='get_mfg_anomalies',
    ),
    MetricDef(
        metric_id='crew_gap_ot',
        label='Crew gap and OT',
        description='Daily crew shortfall and advisory overtime hours.',
        aliases=('crew gap', 'overtime advisory', 'crew shortfall'),
        gate=GATE_PRODUCTION,
        href='/app/control-tower',
        unit='count',
        provenance='Calculated',
        compute=compute_crew_gap_ot,
        tool_name='get_crew_gap_ot',
    ),
    MetricDef(
        metric_id='daily_attendance_manpower',
        label='Daily attendance vs manpower',
        description="Today's attendance versus sanctioned manpower.",
        aliases=('daily attendance manpower', 'attendance vs manpower', 'manpower attendance'),
        gate=GATE_HR,
        href='/app/hr',
        unit='count',
        provenance='Actual',
        compute=compute_daily_attendance_manpower,
        tool_name='get_daily_attendance_manpower',
    ),
    MetricDef(
        metric_id='smv_ratios',
        label='SMV and manpower ratios',
        description='Manpower and SMV ratios against targets.',
        aliases=('smv ratios', 'manpower ratios', 'machine to operator ratio'),
        gate=GATE_HR,
        href='/app/hr',
        unit='count',
        provenance='Calculated',
        compute=compute_smv_ratios,
        tool_name='get_smv_ratios',
    ),
)


def match_metric(prompt: str) -> MetricDef | None:
    """Return the best single metric when the prompt clearly asks for one KPI.

    Requires a phrase match of at least 2 significant characters and prefers the longest alias hit
    so overlapping phrases resolve deterministically.
    """
    text = _norm(prompt)
    if len(text) < 3 or len(text) > 160:
        return None
    # Avoid open-ended diagnostic / multi-module questions.
    if any(w in text for w in ("why", "compare", "versus", " vs ", "forecast", "what if", "কেন", "তুলনা")):
        return None
    best: MetricDef | None = None
    best_len = 0
    for metric in METRIC_REGISTRY:
        for alias in metric.aliases:
            a = _norm(alias)
            if len(a) < 2:
                continue
            if a in text and len(a) > best_len:
                best = metric
                best_len = len(a)
    return best

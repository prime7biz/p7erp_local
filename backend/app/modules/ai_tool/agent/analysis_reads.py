"""Phase 2 analysis wrappers for the AI agent (trimmed payloads, strict gates applied by catalog)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.business_date import today_local
from app.models import Order, Tenant, User

_MAX_AGING_ROWS = 15
_MAX_CASH_WEEKS = 8


async def stock_aging_summary(
    db: AsyncSession,
    *,
    tenant_id: int,
    item_id: int | None = None,
    warehouse_id: int | None = None,
    bucket: str | None = None,
) -> dict[str, Any]:
    from app.modules.inventory.stock_aging_service import get_stock_aging

    raw = await get_stock_aging(
        db, tenant_id, item_id=item_id, warehouse_id=warehouse_id, bucket=bucket
    )
    lines = list(raw.get("lines") or [])[:_MAX_AGING_ROWS]
    return {
        "summary": (
            f"Stock aging as of {raw.get('as_of')}: {raw.get('line_count', len(lines))} batch(es); "
            f"slow-moving (180+) value {raw.get('slow_moving_value_180_plus')}. "
            f"Showing {len(lines)} oldest rows."
        ),
        "data": {
            "as_of": raw.get("as_of"),
            "total_value": raw.get("total_value"),
            "slow_moving_value_180_plus": raw.get("slow_moving_value_180_plus"),
            "over_365_value": raw.get("over_365_value"),
            "alert": raw.get("alert"),
            "buckets": raw.get("buckets"),
            "lines": lines,
            "trimmed": True,
        },
        "citations": [{"label": "Stock aging", "href": "/app/inventory/stock-aging"}],
    }


async def mfg_cost_at_completion(
    db: AsyncSession,
    *,
    tenant: Tenant,
    order_id: int | None = None,
    order_code: str | None = None,
) -> dict[str, Any]:
    from fastapi import HTTPException

    from app.modules.mfg_intelligence.cost_at_completion_service import build_order_cost, load_batch
    from app.modules.mfg_intelligence.flags import integrated_planning_on, require_cost_intelligence_enabled

    try:
        require_cost_intelligence_enabled(tenant)
    except HTTPException:
        return {
            "summary": "Cost at completion is off for this company (mfg_cost_intelligence_v1).",
            "data": {"enabled": False},
        }

    q = select(Order).where(Order.tenant_id == tenant.id)
    if order_id is not None:
        q = q.where(Order.id == order_id)
    elif order_code:
        q = q.where(Order.order_code == order_code.strip())
    else:
        return {"summary": "Provide order_id or order_code.", "data": {}}
    order = (await db.execute(q)).scalar_one_or_none()
    if order is None:
        return {"summary": "Record not found.", "data": {}}

    data = await load_batch(
        db,
        tenant,
        [order],
        today=today_local(tenant),
        use_style_standard=integrated_planning_on(tenant),
    )
    payload = build_order_cost(order, data, tenant)
    # Trim: drop large nested PO line lists
    material = dict(payload.get("material") or {})
    material.pop("po_lines", None)
    slim = {
        "order_id": payload.get("order_id"),
        "order_code": payload.get("order_code"),
        "order_status": payload.get("order_status"),
        "status": payload.get("status"),
        "base_currency": payload.get("base_currency"),
        "revenue": payload.get("revenue"),
        "material": material,
        "conversion": payload.get("conversion"),
        "other": payload.get("other"),
        "eac": payload.get("eac"),
        "margin": payload.get("margin"),
        "progress": payload.get("progress"),
        "missing_inputs": payload.get("missing_inputs"),
        "trimmed": True,
    }
    href = f"/app/orders/{order.id}"
    code = order.order_code or str(order.id)
    return {
        "summary": f"Cost at completion for order {code} ({payload.get('status')}).",
        "data": slim,
        "citations": [{"label": f"Order {code}", "href": href, "record_type": "order"}],
    }


async def mfg_cash_requirement(
    db: AsyncSession,
    *,
    tenant: Tenant,
    horizon_days: int | None = None,
) -> dict[str, Any]:
    from fastapi import HTTPException

    from app.modules.mfg_intelligence.cash_requirement_service import (
        DEFAULT_HORIZON_DAYS,
        MAX_HORIZON_DAYS,
        build_cash_requirement,
    )
    from app.modules.mfg_intelligence.flags import (
        integrated_planning_on,
        planning_math_v2_on,
        require_financial_readiness_enabled,
    )

    try:
        require_financial_readiness_enabled(tenant)
    except HTTPException:
        return {
            "summary": "Cash requirement is off for this company (mfg_financial_readiness_v1).",
            "data": {"enabled": False},
        }

    today = today_local(tenant)
    days = int(horizon_days or DEFAULT_HORIZON_DAYS)
    days = max(7, min(days, MAX_HORIZON_DAYS))
    payload = await build_cash_requirement(
        db,
        tenant,
        date_from=today,
        horizon_days=days,
        today=today,
        planning_math_v2=planning_math_v2_on(tenant),
        integrated_planning=integrated_planning_on(tenant),
    )
    rows = list(payload.get("rows") or [])[:_MAX_CASH_WEEKS]
    slim = {
        "horizon_days": days,
        "date_from": today.isoformat(),
        "totals": payload.get("totals") or payload.get("summary"),
        "opening": payload.get("opening"),
        "rows": rows,
        "notes": (payload.get("notes") or [])[:5],
        "trimmed": True,
    }
    return {
        "summary": f"Cash requirement for the next {days} days (trimmed).",
        "data": slim,
        "citations": [{"label": "Control Tower", "href": "/app/control-tower"}],
    }


async def mgmt_performance_summary(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    period_text: str | None = None,
) -> dict[str, Any]:
    from fastapi import HTTPException

    from app.common.tenant_feature_keys import is_mgmt_performance_v1_enabled
    from app.modules.finance.mgmt_performance.access import viewer_scope
    from app.modules.finance.mgmt_performance.periods import parse_period
    from app.modules.finance.mgmt_performance.summary_service import build_summary

    if not is_mgmt_performance_v1_enabled(tenant.feature_flags):
        return {
            "summary": "Management Performance is off for this company (mgmt_performance_v1).",
            "data": {"enabled": False},
        }
    try:
        scope = await viewer_scope(db, user, tenant)
        period = parse_period(period_text, tenant)
        summary = await build_summary(db, tenant, period, scope)
    except HTTPException as exc:
        if exc.status_code in (403, 404):
            return {"summary": "Not available for your role.", "data": {"allowed": False}}
        raise
    except ValueError as exc:
        return {"summary": str(exc), "data": {}}

    # Mask payroll-heavy opex detail when scope says so
    if not scope.payroll_visible and isinstance(summary.get("opex"), dict):
        summary = {**summary, "opex": {**summary["opex"], "payroll": "restricted"}}

    slim = {
        "period": summary.get("period"),
        "base_currency": summary.get("base_currency"),
        "accounting_profit": summary.get("accounting_profit"),
        "fg_contribution": summary.get("fg_contribution"),
        "opex": summary.get("opex"),
        "status_counts": summary.get("status_counts") or summary.get("counts"),
        "trimmed": True,
    }
    return {
        "summary": f"Management performance for {period.label}.",
        "data": slim,
        "citations": [
            {"label": "Management performance", "href": "/app/finance/management-performance"}
        ],
    }

"""Enterprise AI Phase 3: cash ladder.

Wraps the existing Manufacturing Intelligence cash requirement (read-only; finance/** is untouched) and
labels every weekly bucket's categories as one of:

- ``committed``    : documents that already oblige cash (BTB LC, supplier bills, POs, receivable invoices)
- ``scheduled``    : dated plans (payroll, facility repayments, other dated rows)
- ``statistical``  : model forecast (StatsForecast); empty unless a statistical series is supplied

The classification is by category name and is conservative: an unknown category is ``scheduled``.
Amounts stay 4-decimal strings (never float).
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

LABEL_COMMITTED = "committed"
LABEL_SCHEDULED = "scheduled"
LABEL_STATISTICAL = "statistical"
LABELS = (LABEL_COMMITTED, LABEL_SCHEDULED, LABEL_STATISTICAL)

_COMMITTED_HINTS = ("BTB", "LC", "AP", "BILL", "GRN", "PURCHASE", "PO_", "INVOICE", "ORDER_REMAINING", "SUPPLIER")


def classify_category(category: str) -> str:
    up = (category or "").upper()
    if any(h in up for h in _COMMITTED_HINTS):
        return LABEL_COMMITTED
    return LABEL_SCHEDULED


def _dec(v: Any) -> Decimal:
    try:
        return Decimal(str(v))
    except (InvalidOperation, ValueError, TypeError):
        return Decimal("0")


def _q4(v: Decimal) -> str:
    return str(v.quantize(Decimal("0.0001")))


def build_cash_ladder(
    weeks: list[dict[str, Any]],
    statistical_by_week: dict[int, Any] | None = None,
) -> list[dict[str, Any]]:
    """Pure: label each week's ``by_category`` amounts. No database, no network."""
    stats = statistical_by_week or {}
    ladder: list[dict[str, Any]] = []
    for w in weeks or []:
        totals = {label: Decimal("0") for label in LABELS}
        for cat, amount in (w.get("by_category") or {}).items():
            totals[classify_category(str(cat))] += _dec(amount)
        idx = w.get("week_index")
        if idx in stats:
            totals[LABEL_STATISTICAL] += _dec(stats[idx])
        ladder.append(
            {
                "week_index": idx,
                "week_start": str(w.get("week_start")) if w.get("week_start") is not None else None,
                "week_end": str(w.get("week_end")) if w.get("week_end") is not None else None,
                "closing": w.get("closing"),
                "below_zero": bool(w.get("below_zero")),
                **{label: _q4(totals[label]) for label in LABELS},
            }
        )
    return ladder


async def load_cash_ladder(db: Any, tenant: Any, horizon_days: int | None = None) -> dict[str, Any]:
    """Read the existing cash requirement and label it. Caller must already have finance permission."""
    from fastapi import HTTPException

    from app.common.business_date import today_local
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
        return {"enabled": False, "ladder": [], "note": "Cash requirement is off for this company (mfg_financial_readiness_v1)."}
    today = today_local(tenant)
    days = max(7, min(int(horizon_days or DEFAULT_HORIZON_DAYS), MAX_HORIZON_DAYS))
    payload = await build_cash_requirement(
        db,
        tenant,
        date_from=today,
        horizon_days=days,
        today=today,
        planning_math_v2=planning_math_v2_on(tenant),
        integrated_planning=integrated_planning_on(tenant),
    )
    return {
        "enabled": True,
        "horizon_days": days,
        "base_currency": payload.get("base_currency"),
        "ladder": build_cash_ladder(list(payload.get("weeks") or [])[:26]),
        "notes": list(payload.get("notes") or [])[:5],
    }

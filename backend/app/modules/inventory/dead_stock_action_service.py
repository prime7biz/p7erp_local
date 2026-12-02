"""P1-7 dead-stock action list (flag `dead_stock_actions_v1`, strict OFF). Read-only: no stock, GL or PO writes.

Builds on the stock aging report (`stock_aging_service.get_stock_aging`) and adds two facts:
- the last outflow date per item (StockMovement with movement_type OUT, tenant filtered);
- open hard demand per item (`reservation_service.load_effective_holds`, category "hard").

A batch is listed when:
- it is at least `aging_days` old;
- its item has had no outflow for `idle_days` (or never);
- open hard demand does not already cover the item's total on-hand.

Action per listed batch:
- days in stock >= 180 -> REVIEW_WRITE_DOWN_OR_RETURN (high);
- otherwise -> PLAN_USE_OR_TRANSFER (medium).

Known limits (also shown to users as plain notes in the docs):
- demand is compared with the item's total on-hand, not matched to specific batches;
- only OUT movements count as outflow; ADJUST-out and scrap rows do not reset the idle clock;
- the last-outflow lookup reads every OUT row of the aged items (not time-bounded), because the true last issue
  date is shown to users; keep an eye on it if stock history grows large;
- the action is a suggestion for a person to decide. Nothing is written, moved, written off or posted.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.inventory import StockBatch, StockMovement
from app.modules.inventory.reservation_service import load_effective_holds
from app.modules.inventory.stock_aging_service import get_stock_aging

ZERO = Decimal("0")
DEFAULT_AGING_DAYS = 90
DEFAULT_IDLE_DAYS = 90
MIN_DAYS = 30
MAX_DAYS = 365
SEVERE_DAYS = 180
MAX_ROWS = 500
LINK = "/app/inventory/stock-aging"

ACTION_REVIEW = "REVIEW_WRITE_DOWN_OR_RETURN"
ACTION_PLAN = "PLAN_USE_OR_TRANSFER"
ACTION_META = {
    ACTION_REVIEW: {
        "label": "Review: write down, return to supplier or dispose",
        "severity": "high",
    },
    ACTION_PLAN: {
        "label": "Plan: use in the next order, transfer or markdown",
        "severity": "medium",
    },
}


def clamp_days(value: Any, default: int) -> int:
    """Whole days inside [MIN_DAYS, MAX_DAYS]; anything unusable falls back to `default`."""
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    return max(MIN_DAYS, min(MAX_DAYS, n))


async def _last_outflow_by_item(db: AsyncSession, tenant_id: int, item_ids: list[int]) -> dict[int, date]:
    if not item_ids:
        return {}
    day = func.coalesce(StockMovement.movement_date, func.date(StockMovement.created_at))
    rows = (
        await db.execute(
            select(StockMovement.item_id, func.max(day))
            .where(
                StockMovement.tenant_id == tenant_id,
                StockMovement.item_id.in_(item_ids),
                StockMovement.movement_type == "OUT",
            )
            .group_by(StockMovement.item_id)
        )
    ).all()
    return {int(item_id): d for item_id, d in rows if d is not None}


async def _on_hand_by_item(db: AsyncSession, tenant_id: int, item_ids: list[int]) -> dict[int, Decimal]:
    if not item_ids:
        return {}
    rows = (
        await db.execute(
            select(StockBatch.stock_item_id, func.sum(StockBatch.current_qty))
            .where(
                StockBatch.tenant_id == tenant_id,
                StockBatch.stock_item_id.in_(item_ids),
                StockBatch.status.in_(("ACTIVE", "PARTIAL")),
                StockBatch.current_qty > 0,  # same filter as the aging report
            )
            .group_by(StockBatch.stock_item_id)
        )
    ).all()
    return {int(item_id): Decimal(str(total or 0)) for item_id, total in rows}


async def _hard_demand_by_item(db: AsyncSession, tenant_id: int, item_ids: list[int]) -> dict[int, Decimal]:
    if not item_ids:
        return {}
    holds = await load_effective_holds(db, tenant_id, item_ids)
    out: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for h in holds:
        if h.category == "hard":
            out[int(h.item_id)] += Decimal(str(h.effective_qty or 0))
    return dict(out)


def _empty_payload(as_of: str, aging_days: int, idle_days: int) -> dict[str, Any]:
    return {
        "as_of": as_of,
        "aging_days": aging_days,
        "idle_days": idle_days,
        "row_count": 0,
        "truncated": False,
        "total_value": "0.0000",
        "items_covered_by_demand": 0,
        "by_action": [
            {"action_code": code, "label": meta["label"], "severity": meta["severity"], "row_count": 0, "value": "0.0000"}
            for code, meta in ACTION_META.items()
        ],
        "rows": [],
    }


async def build_dead_stock_actions(
    db: AsyncSession,
    tenant_id: int,
    *,
    aging_days: int = DEFAULT_AGING_DAYS,
    idle_days: int = DEFAULT_IDLE_DAYS,
) -> dict[str, Any]:
    """Read-only action list for one tenant. Every query filters tenant_id."""
    aging_days = clamp_days(aging_days, DEFAULT_AGING_DAYS)
    idle_days = clamp_days(idle_days, DEFAULT_IDLE_DAYS)
    aging = await get_stock_aging(db, tenant_id)
    as_of_text = str(aging["as_of"])
    as_of = date.fromisoformat(as_of_text)
    aged = [r for r in aging["lines"] if int(r["days_in_stock"]) >= aging_days]
    item_ids = sorted({int(r["item_id"]) for r in aged})
    if not item_ids:
        return _empty_payload(as_of_text, aging_days, idle_days)

    last_out = await _last_outflow_by_item(db, tenant_id, item_ids)
    on_hand = await _on_hand_by_item(db, tenant_id, item_ids)
    demand = await _hard_demand_by_item(db, tenant_id, item_ids)

    rows: list[dict[str, Any]] = []
    covered: set[int] = set()
    for r in aged:
        item_id = int(r["item_id"])
        lo = last_out.get(item_id)
        days_since = (as_of - lo).days if lo is not None else None
        if days_since is not None and days_since < idle_days:
            continue  # still moving: not dead stock
        d = demand.get(item_id, ZERO)
        total_on_hand = on_hand.get(item_id, ZERO)
        if d > ZERO and d >= total_on_hand:
            covered.add(item_id)  # open order demand already needs all of this item
            continue
        days = int(r["days_in_stock"])
        action = ACTION_REVIEW if days >= SEVERE_DAYS else ACTION_PLAN
        meta = ACTION_META[action]
        rows.append(
            {
                "batch_id": r["batch_id"],
                "item_id": item_id,
                "item_code": r["item_code"],
                "item_name": r["item_name"],
                "warehouse_id": r["warehouse_id"],
                "warehouse_name": r["warehouse_name"],
                "batch_number": r["batch_number"],
                "receipt_date": r["receipt_date"],
                "days_in_stock": days,
                "qty": r["qty"],
                "value": r["value"],
                "last_outflow_date": lo.isoformat() if lo is not None else None,
                "days_since_outflow": days_since,
                "never_issued": lo is None,
                "open_hard_demand_qty": str(d.quantize(Decimal("0.0001"))),
                "action_code": action,
                "action_label": meta["label"],
                "severity": meta["severity"],
                "link": LINK,
            }
        )

    rows.sort(key=lambda x: Decimal(x["value"]), reverse=True)
    by_action = []
    for code, meta in ACTION_META.items():
        subset = [x for x in rows if x["action_code"] == code]
        value = sum((Decimal(x["value"]) for x in subset), ZERO)
        by_action.append(
            {
                "action_code": code,
                "label": meta["label"],
                "severity": meta["severity"],
                "row_count": len(subset),
                "value": str(value.quantize(Decimal("0.0001"))),
            }
        )
    total_value = sum((Decimal(x["value"]) for x in rows), ZERO)
    return {
        "as_of": as_of_text,
        "aging_days": aging_days,
        "idle_days": idle_days,
        "row_count": len(rows),
        "truncated": len(rows) > MAX_ROWS,
        "total_value": str(total_value.quantize(Decimal("0.0001"))),
        "items_covered_by_demand": len(covered),
        "by_action": by_action,
        "rows": rows[:MAX_ROWS],
    }

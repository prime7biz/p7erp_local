"""P1-5 start readiness: will each line plan's materials be there on its start date? (read-only, start_readiness_v1)

For every active line plan (SewingLineStyleConfig with an order) that starts within the window:
- Requirement = the order's BOM explosion scaled to the line plan's planned quantity.
- Hard holds are backed by physical on-hand stock first (in reservation order). A backed hold belongs to its
  order only: it is DEDICATED to that order, and its line plans take it before anything else.
- Hard PO pegs are backed by PO supply when the PO line arrives (ETA on or before the line start). A line's
  supply goes to its pegs in creation order, and the rest is FREE. A peg belongs to its order only.
- The FREE pool per item = on-hand stock left after holds, plus the free part of arrived PO supply (QC-pending
  quantity excluded, unknown ETA excluded, zero-supply lines ignored). Line plans are processed in start-date
  order, so an earlier line plan takes free stock before a later one.
- Shortage = requirement - dedicated - free (never below zero).

Known limits (shown in the docs, not hidden):
- On-hand is not split by warehouse or quality status.
- The pool is not simulated day by day: a PO that arrives between two line starts counts for the later one.
- The requirement is the gross BOM for the planned quantity. Material already issued to the order reduces
  on-hand stock, so a partly issued order can look short. Netting issues per order is a later slice.
- Line plans that already started (start date before today) do not draw from the pool.
- Ties on start date break by line plan id. PO lines with ETA equal to the start count as available.
- "PO before start" flags only PO supply that is free to other lines (not supply that is fully pegged).
- A PO line whose expected date is already past is not counted as cover (it is late and has no new date).
  This is conservative: the line shows AT_RISK until the PO date is refreshed.

Nothing is written. Alerts and the GET endpoint use this same calculation; alert evidence carries no quantities.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Order
from app.models.costing import Item
from app.models.mfg_planning import PEG_HARD
from app.models.production import SewingLine, SewingLineStyleConfig
from app.modules.inventory.mrp_engine_service import explode_bom_for_order
from app.modules.inventory.open_po_supply_service import OpenPoLine, inbound_by_item
from app.modules.inventory.pegging_service import load_effective_pegs
from app.modules.inventory.reservation_service import load_effective_holds

MODEL_VERSION = "start_readiness_v1"
DEFAULT_WINDOW_DAYS = 14
MAX_WINDOW_DAYS = 60
MAX_LINE_PLANS = 50
MAX_PO_REFS = 5
URGENT_DAYS = 3

ZERO = Decimal("0")
Q4 = Decimal("0.0001")

STATUS_READY = "READY"
STATUS_AT_RISK = "AT_RISK"
STATUS_NOT_ASSESSED = "NOT_ASSESSED"

_CLOSED_LINE_STATUSES = ("completed", "cancelled", "canceled")
_CLOSED_RESERVATION_STATUSES = ("CANCELLED", "COMPLETED")


def clamp_window_days(value: Any) -> int:
    """Defensive parse: bools and junk fall back to the default; the range is clamped."""
    if isinstance(value, bool):
        return DEFAULT_WINDOW_DAYS
    try:
        days = int(value)
    except (TypeError, ValueError, OverflowError):
        return DEFAULT_WINDOW_DAYS
    return max(1, min(days, MAX_WINDOW_DAYS))


def urgency_severity(days_to_start: int) -> str:
    return "high" if days_to_start <= URGENT_DAYS else "medium"


@dataclass
class ShortItem:
    item_id: int
    item_code: str
    item_name: str
    required: Decimal
    available: Decimal
    shortfall: Decimal
    po_before_start: bool
    po_refs_before_start: list[str] = field(default_factory=list)
    earliest_po_after_start: date | None = None


@dataclass
class LinePlanReadiness:
    config_id: int
    line_id: int
    line_code: str
    line_name: str
    order_id: int
    order_code: str
    start_date: date
    days_to_start: int
    status: str
    reason: str | None = None
    short_items: list[ShortItem] = field(default_factory=list)


async def _item_master(db: AsyncSession, tenant_id: int, item_ids: list[int]) -> dict[int, tuple[str, str]]:
    if not item_ids:
        return {}
    rows = (
        await db.execute(
            select(Item.id, Item.item_code, Item.name).where(Item.tenant_id == tenant_id, Item.id.in_(item_ids))
        )
    ).all()
    return {int(i): (code or "", name or "") for i, code, name in rows}


async def _scaled_requirements(
    db: AsyncSession, tenant_id: int, order: Order, planned_qty: Decimal
) -> tuple[str | None, dict[int, Decimal]]:
    """(reason when not assessable, item_id -> required qty for the line plan quantity)."""
    order_qty = Decimal(str(order.quantity or 0))
    if order_qty <= ZERO:
        return "NO_ORDER_QUANTITY", {}
    lines = await explode_bom_for_order(db, tenant_id, order.id)
    if not lines:
        return "NO_ACTIVE_BOM", {}
    scale = planned_qty / order_qty
    required: dict[int, Decimal] = {}
    for line in lines:
        required[int(line.item_id)] = required.get(int(line.item_id), ZERO) + Decimal(str(line.required_qty)) * scale
    return None, {item_id: qty.quantize(Q4) for item_id, qty in required.items()}


class _ItemPool:
    """Free pool and PO arrivals of one item, moved forward in start-date order (never backwards)."""

    def __init__(self, free: Decimal, po_lines: list[OpenPoLine], pegs_by_line: dict[int, list[tuple[int, Decimal]]]):
        self.free = free
        self.po_lines = po_lines  # known-ETA lines with usable supply, earliest first
        self.pegs_by_line = pegs_by_line  # po_line_id -> [(order_id, hard peg qty)] in creation order
        self.ptr = 0
        self.arrived_free = ZERO
        self.arrived_refs: list[str] = []
        self.line_supply: dict[int, Decimal] = {}
        self.line_free: dict[int, Decimal] = {}
        for pl in po_lines:
            supply = max(ZERO, pl.on_order_net - pl.pending_qc)
            self.line_supply[pl.po_line_id] = supply
            pegged = sum((q for _o, q in pegs_by_line.get(pl.po_line_id, [])), ZERO)
            self.line_free[pl.po_line_id] = max(ZERO, supply - pegged)

    def advance(self, start: date, dedicated: dict[tuple[int, int], Decimal]) -> None:
        """Move every PO line whose ETA is on or before `start` into the pool (once)."""
        while self.ptr < len(self.po_lines) and self.po_lines[self.ptr].expected_date <= start:
            pl = self.po_lines[self.ptr]
            self.ptr += 1
            free_part = self.line_free[pl.po_line_id]
            self.free += free_part
            if free_part > ZERO:
                self.arrived_free += free_part
                self.arrived_refs.append(pl.po_code)
            # Pegs get the line's supply in creation order; the total never exceeds the line supply.
            remaining = self.line_supply[pl.po_line_id]
            for order_id, qty in self.pegs_by_line.get(pl.po_line_id, []):
                credit = min(qty, remaining)
                if credit <= ZERO:
                    continue
                remaining -= credit
                key = (order_id, pl.item_id)
                dedicated[key] = dedicated.get(key, ZERO) + credit

    def next_eta_after(self) -> date | None:
        return self.po_lines[self.ptr].expected_date if self.ptr < len(self.po_lines) else None


async def assess_start_readiness(
    db: AsyncSession, tenant_id: int, *, window_days: int, today: date
) -> list[LinePlanReadiness]:
    """Line plans starting in [today, today + window_days], earliest start first, tenant-scoped."""
    window_end = today + timedelta(days=window_days)
    rows = (
        await db.execute(
            select(SewingLineStyleConfig, SewingLine.line_code, SewingLine.name, Order)
            .join(
                SewingLine,
                and_(SewingLine.id == SewingLineStyleConfig.line_id, SewingLine.tenant_id == tenant_id),
            )
            .join(Order, and_(Order.id == SewingLineStyleConfig.order_id, Order.tenant_id == tenant_id))
            .where(
                SewingLineStyleConfig.tenant_id == tenant_id,
                SewingLineStyleConfig.order_id.isnot(None),
                SewingLineStyleConfig.start_date >= today,
                SewingLineStyleConfig.start_date <= window_end,
                SewingLineStyleConfig.planned_qty > 0,
                func.lower(func.trim(SewingLineStyleConfig.status)).notin_(_CLOSED_LINE_STATUSES),
                func.upper(func.trim(SewingLineStyleConfig.reservation_status)).notin_(
                    _CLOSED_RESERVATION_STATUSES
                ),
            )
            .order_by(SewingLineStyleConfig.start_date.asc(), SewingLineStyleConfig.id.asc())
            .limit(MAX_LINE_PLANS)
        )
    ).all()

    # Pass 1: requirements per line plan (one BOM explosion per line plan, at most MAX_LINE_PLANS).
    planned: list[tuple[dict[str, Any], SewingLineStyleConfig, Order, str | None, dict[int, Decimal]]] = []
    for config, line_code, line_name, order in rows:
        base = dict(
            config_id=int(config.id),
            line_id=int(config.line_id),
            line_code=line_code or "",
            line_name=line_name or "",
            order_id=int(order.id),
            order_code=order.order_code or "",
            start_date=config.start_date,
            days_to_start=(config.start_date - today).days,
        )
        reason, required = await _scaled_requirements(db, tenant_id, order, Decimal(str(config.planned_qty)))
        planned.append((base, config, order, reason, required))

    all_items = sorted({item_id for _b, _c, _o, reason, req in planned if reason is None for item_id in req})
    if not all_items:
        return [LinePlanReadiness(**b, status=STATUS_NOT_ASSESSED, reason=r) for b, _c, _o, r, _q in planned]

    # Pass 2: tenant-wide reads, once per request.
    master = await _item_master(db, tenant_id, all_items)
    on_hand = {
        int(i): Decimal(str(v))
        for i, v in (
            await db.execute(
                select(Item.id, Item.current_stock).where(Item.tenant_id == tenant_id, Item.id.in_(all_items))
            )
        ).all()
    }
    inbound = await inbound_by_item(db, tenant_id, all_items, with_eta=True)
    pegs, _views = await load_effective_pegs(db, tenant_id, all_items, inbound=inbound)

    # Holds: back each hard hold from on-hand stock in reservation order. A hold larger than the stock left
    # is not backed (it is not real stock), so it cannot create a READY line plan.
    left: dict[int, Decimal] = {i: max(ZERO, on_hand.get(i, ZERO)) for i in all_items}
    dedicated: dict[tuple[int, int], Decimal] = {}  # (order_id, item_id) -> dedicated qty still unused
    holds = sorted(
        (h for h in await load_effective_holds(db, tenant_id, all_items) if h.category == "hard"),
        key=lambda h: h.reservation_id,
    )
    for hold in holds:
        backed = min(Decimal(str(hold.effective_qty)), left.get(hold.item_id, ZERO))
        if backed <= ZERO:
            continue
        left[hold.item_id] = left[hold.item_id] - backed
        if hold.order_id is not None:
            key = (int(hold.order_id), int(hold.item_id))
            dedicated[key] = dedicated.get(key, ZERO) + backed

    # Hard pegs per PO line, in creation order (load_effective_pegs returns them that way).
    pegs_by_line: dict[int, list[tuple[int, Decimal]]] = {}
    for peg in pegs:
        if peg.kind != PEG_HARD or peg.po_line_id is None:
            continue
        pegs_by_line.setdefault(peg.po_line_id, []).append((int(peg.order_id), Decimal(str(peg.effective_qty))))

    lines_by_item: dict[int, list[OpenPoLine]] = {}
    for slot in inbound.values():
        for pl in slot.lines:
            if pl.expected_date is None:
                continue  # unknown ETA never counts as supply before a start
            if pl.expected_date < today:
                continue  # overdue PO: not yet received and no new date, so it is not cover (conservative)
            if max(ZERO, pl.on_order_net - pl.pending_qc) <= ZERO:
                continue  # nothing usable on this line
            lines_by_item.setdefault(pl.item_id, []).append(pl)
    for item_lines in lines_by_item.values():
        item_lines.sort(key=lambda pl: (pl.expected_date, pl.po_line_id))

    pools: dict[int, _ItemPool] = {
        item_id: _ItemPool(left.get(item_id, ZERO), lines_by_item.get(item_id, []), pegs_by_line)
        for item_id in all_items
    }

    # Pass 3: process line plans earliest first. Dedicated stock first, then the free pool.
    results: list[LinePlanReadiness] = []
    for base, config, order, reason, required in planned:
        if reason is not None:
            results.append(LinePlanReadiness(**base, status=STATUS_NOT_ASSESSED, reason=reason))
            continue
        order_id = int(order.id)
        shorts: list[ShortItem] = []
        for item_id in sorted(required):
            need = required[item_id]
            pool = pools[item_id]
            pool.advance(config.start_date, dedicated)
            own = dedicated.get((order_id, item_id), ZERO)
            free_avail = max(ZERO, pool.free)
            from_own = min(need, own)
            from_free = min(need - from_own, free_avail)
            dedicated[(order_id, item_id)] = own - from_own
            pool.free = pool.free - from_free
            shortfall = need - from_own - from_free
            if shortfall > ZERO:
                code, name = master.get(item_id, ("", ""))
                shorts.append(
                    ShortItem(
                        item_id=item_id,
                        item_code=code,
                        item_name=name,
                        required=need,
                        available=(own + free_avail).quantize(Q4),
                        shortfall=shortfall.quantize(Q4),
                        po_before_start=pool.arrived_free > ZERO,
                        po_refs_before_start=sorted(set(pool.arrived_refs))[:MAX_PO_REFS],
                        earliest_po_after_start=pool.next_eta_after(),
                    )
                )
        status = STATUS_AT_RISK if shorts else STATUS_READY
        results.append(LinePlanReadiness(**base, status=status, short_items=shorts))
    return results


def readiness_payload(items: list[LinePlanReadiness]) -> list[dict[str, Any]]:
    """Plain dicts for the GET endpoint (quantities allowed: the route needs inventory + production read)."""
    out: list[dict[str, Any]] = []
    for r in items:
        out.append(
            {
                "config_id": r.config_id,
                "line_code": r.line_code,
                "line_name": r.line_name,
                "order_id": r.order_id,
                "order_code": r.order_code,
                "start_date": r.start_date.isoformat(),
                "days_to_start": r.days_to_start,
                "status": r.status,
                "reason": r.reason,
                "short_items": [
                    {
                        "item_id": s.item_id,
                        "item_code": s.item_code,
                        "item_name": s.item_name,
                        "required": str(s.required),
                        "available": str(s.available),
                        "shortfall": str(s.shortfall),
                        "po_before_start": s.po_before_start,
                        "po_refs_before_start": s.po_refs_before_start,
                        "earliest_po_after_start": s.earliest_po_after_start.isoformat()
                        if s.earliest_po_after_start
                        else None,
                    }
                    for s in r.short_items
                ],
            }
        )
    return out

"""Merch Critical Alert rules: evaluate conditions and return raw alert payloads for upsert."""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.business_date import tenant_today
from app.common.db_datetime import utc_naive_plus
from app.models import (
    Bom,
    BomItem,
    CmCostActual,
    ConsumptionPlan,
    Followup,
    ManufacturingTnaPlan,
    Order,
    OrderFollowupAction,
    Quotation,
    StockMovement,
    TradeCase,
    Shipment,
    TradeDocument,
    MasterContract,
    BtbLc,
    BtbLcAccounting,
)
from app.models.commercial import ProformaInvoice
from app.models.merch import ConsumptionPlanItem
from app.models.costing import Item, ItemCategory, ItemUnit


logger = logging.getLogger(__name__)

ACTIVE_ORDER_STATUSES = ("NEW", "IN_PROGRESS", "CONFIRMED")
QUOTATION_PENDING_DAYS = 7

TRADE_RULE_KEYS = frozenset({
    "trade_lc_expiry_soon",
    "trade_docs_missing_before_etd",
    "trade_shipment_delayed",
    "trade_case_stuck",
    "master_contract_btb_utilization_risk",
    "btb_lc_maturity_due_or_overdue",
    "master_contract_expiry_soon",
})
FOLLOWUP_CRITICAL_DAYS = 7
WASTAGE_THRESHOLD_PCT = 15.0
TRIM_WASTAGE_THRESHOLD_PCT = 10.0
MASTER_CONTRACT_EXPIRY_DAYS = 14
PI_PENDING_DAYS = 7
MATERIAL_COST_OVERRUN_PCT = 5.0
MATERIAL_COST_SCAN_LIMIT = 50


def _to_float(value: str | int | float | Decimal | None) -> float:
    if value is None:
        return 0.0
    if isinstance(value, Decimal):
        return float(value)
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _is_trim_category(category: ItemCategory | None) -> bool:
    """True if item category is trim (TRIM, PACK, ACCESSORY in category_code)."""
    if not category:
        return False
    code = (category.category_code or "").upper()
    return "TRIM" in code or "PACK" in code or "ACCESSORY" in code


def _evidence_schema_v1(
    rule_key: str,
    *,
    thresholds: dict[str, Any] | None = None,
    facts: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Structured facts + thresholds for API/UI (schema_version 1)."""
    return {
        "schema_version": 1,
        "rule_key": rule_key,
        "evaluated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "thresholds": thresholds or {},
        "facts": facts or {},
    }


def _d(val: date | datetime | None) -> str | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date().isoformat()
    return val.isoformat()


async def rule_followup_overdue(
    db: AsyncSession, tenant_id: int, config: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """Follow-up overdue: due_date < today, status != DONE."""
    today = await tenant_today(db, tenant_id)
    critical_days = (config or {}).get("followup_overdue_critical_days", FOLLOWUP_CRITICAL_DAYS)
    stmt = select(Followup).where(
        and_(
            Followup.tenant_id == tenant_id,
            Followup.status != "DONE",
            Followup.due_date.isnot(None),
            Followup.due_date < today,
        )
    )
    result = await db.execute(stmt)
    rows = result.scalars().all()
    out: list[dict[str, Any]] = []
    for r in rows:
        days_overdue = (today - r.due_date).days
        severity = "critical" if days_overdue > critical_days else "high"
        out.append({
            "natural_key": f"followup_overdue:followup:{r.id}",
            "title": r.title,
            "description": f"Order #{r.order_id} follow-up overdue by {days_overdue} day(s).",
            "severity": severity,
            "reason_text": f"Due date {r.due_date}, {days_overdue} days overdue.",
            "recommended_action": "Complete follow-up or reschedule with note.",
            "entity_type": "followup",
            "entity_id": r.id,
            "order_id": r.order_id,
            "evidence_json": _evidence_schema_v1(
                "followup_overdue",
                thresholds={"critical_after_days": critical_days},
                facts={
                    "followup_id": r.id,
                    "order_id": r.order_id,
                    "due_date": _d(r.due_date),
                    "days_overdue": days_overdue,
                    "followup_status": r.status,
                },
            ),
        })
    return out


async def rule_order_missing_delivery_date(
    db: AsyncSession, tenant_id: int, config: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """Order status is CONFIRMED or beyond but delivery_date is null."""
    stmt = select(Order).where(
        and_(
            Order.tenant_id == tenant_id,
            Order.status.in_(ACTIVE_ORDER_STATUSES),
            Order.delivery_date.is_(None),
        )
    )
    result = await db.execute(stmt)
    rows = result.scalars().all()
    out: list[dict[str, Any]] = []
    for r in rows:
        out.append({
            "natural_key": f"order_missing_delivery_date:order:{r.id}",
            "title": f"Order {r.order_code} missing delivery date",
            "description": f"Order {r.order_code} has status {r.status} but no delivery date set.",
            "severity": "high",
            "reason_text": "Delivery date is required for planning and TNA.",
            "recommended_action": "Set delivery date (and trigger TNA if applicable).",
            "entity_type": "order",
            "entity_id": r.id,
            "order_id": r.id,
            "evidence_json": _evidence_schema_v1(
                "order_missing_delivery_date",
                facts={
                    "order_id": r.id,
                    "order_code": r.order_code,
                    "order_status": r.status,
                },
            ),
        })
    return out


async def rule_quotation_pending_too_long(
    db: AsyncSession, tenant_id: int, config: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """Quotation status DRAFT/NEW/SENT and (quotation_date or created_at) older than threshold days."""
    days = (config or {}).get("quotation_pending_days", QUOTATION_PENDING_DAYS)
    today = await tenant_today(db, tenant_id)
    cutoff = today - timedelta(days=days)
    stmt = select(Quotation).where(
        and_(
            Quotation.tenant_id == tenant_id,
            Quotation.status.in_(("DRAFT", "NEW", "SENT")),
        )
    )
    result = await db.execute(stmt)
    rows = result.scalars().all()
    out: list[dict[str, Any]] = []
    for r in rows:
        ref_date = r.quotation_date if r.quotation_date else (r.created_at.date() if r.created_at else None)
        if ref_date is None:
            ref_date = r.created_at.date() if r.created_at else today
        if ref_date <= cutoff:
            out.append({
                "natural_key": f"quotation_pending_too_long:quotation:{r.id}",
                "title": f"Quotation {r.quotation_code} pending too long",
                "description": f"Quotation {r.quotation_code} has been pending for more than {days} days.",
                "severity": "medium",
                "reason_text": f"Quotation date/created {ref_date}, threshold {days} days.",
                "recommended_action": "Send or revise quotation; set valid_until.",
                "entity_type": "quotation",
                "entity_id": r.id,
                "order_id": None,
                "evidence_json": _evidence_schema_v1(
                    "quotation_pending_too_long",
                    thresholds={"quotation_pending_days": days},
                    facts={
                        "quotation_id": r.id,
                        "quotation_code": r.quotation_code,
                        "quotation_status": r.status,
                        "reference_date": ref_date.isoformat(),
                        "cutoff_date": cutoff.isoformat(),
                    },
                ),
            })
    return out


async def rule_order_missing_tna(
    db: AsyncSession, tenant_id: int, config: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """Order has delivery_date set, status not DRAFT/CANCELLED, but no TNA plan linked."""
    stmt = select(Order).where(
        and_(
            Order.tenant_id == tenant_id,
            Order.delivery_date.isnot(None),
            Order.status.notin_(("DRAFT", "CANCELLED")),
        )
    )
    result = await db.execute(stmt)
    orders = result.scalars().all()
    if not orders:
        return []
    order_ids = [o.id for o in orders]
    plan_stmt = select(ManufacturingTnaPlan.order_id).where(
        and_(
            ManufacturingTnaPlan.tenant_id == tenant_id,
            ManufacturingTnaPlan.order_id.in_(order_ids),
        )
    )
    plan_result = await db.execute(plan_stmt)
    orders_with_tna = {r[0] for r in plan_result.all() if r[0] is not None}
    today = await tenant_today(db, tenant_id)
    out: list[dict[str, Any]] = []
    for o in orders:
        if o.id in orders_with_tna:
            continue
        days_to_delivery = (o.delivery_date - today).days if o.delivery_date else 999
        severity = "critical" if days_to_delivery <= 14 else "high"
        out.append({
            "natural_key": f"order_missing_tna:order:{o.id}",
            "title": f"Order {o.order_code} has no TNA plan",
            "description": f"Order {o.order_code} (delivery {o.delivery_date}) has no Time & Action plan.",
            "severity": severity,
            "reason_text": f"Delivery date {o.delivery_date}; TNA plan not created.",
            "recommended_action": "Create TNA plan from template and link to order.",
            "entity_type": "order",
            "entity_id": o.id,
            "order_id": o.id,
            "evidence_json": _evidence_schema_v1(
                "order_missing_tna",
                thresholds={"critical_if_delivery_within_days": 14},
                facts={
                    "order_id": o.id,
                    "order_code": o.order_code,
                    "delivery_date": _d(o.delivery_date),
                    "days_to_delivery": days_to_delivery,
                    "order_status": o.status,
                },
            ),
        })
    return out


class _ConsumptionLine:
    """One BOM line of an order that has consumption issues (all lookups pre-loaded)."""

    __slots__ = ("order", "style_id", "order_qty", "bom", "line", "item", "category", "actual")

    def __init__(self, order, style_id, order_qty, bom, line, item, category, actual):
        self.order = order
        self.style_id = style_id
        self.order_qty = order_qty
        self.bom = bom
        self.line = line
        self.item = item
        self.category = category
        self.actual = actual


async def _consumption_lines(db: AsyncSession, tenant_id: int, *, with_categories: bool) -> list[_ConsumptionLine]:
    """Orders with consumption issues x their style's latest BOM lines, in a fixed number of queries
    (no per-order / per-line lookups, so scans stay fast as orders grow)."""
    ref_ids = [
        r
        for r in (
            await db.execute(
                select(StockMovement.reference_id).where(
                    StockMovement.tenant_id == tenant_id,
                    StockMovement.reference_type == "CONSUMPTION_ISSUE",
                    StockMovement.reference_id.isnot(None),
                ).distinct()
            )
        ).scalars().all()
        if r is not None
    ]
    if not ref_ids:
        return []
    orders = list(
        (
            await db.execute(
                select(Order).where(
                    Order.tenant_id == tenant_id,
                    Order.id.in_(ref_ids),
                    Order.quotation_id.isnot(None),
                )
            )
        ).scalars().all()
    )
    if not orders:
        return []
    quotation_ids = {o.quotation_id for o in orders if o.quotation_id}
    style_by_quotation = dict(
        (
            await db.execute(
                select(Quotation.id, Quotation.style_id).where(
                    Quotation.tenant_id == tenant_id, Quotation.id.in_(quotation_ids)
                )
            )
        ).all()
    )
    style_ids = {s for s in style_by_quotation.values() if s}
    if not style_ids:
        return []
    latest_bom: dict[int, Bom] = {}
    for bom in (
        await db.execute(
            select(Bom)
            .where(Bom.tenant_id == tenant_id, Bom.style_id.in_(style_ids))
            .order_by(Bom.style_id, Bom.version_no.desc())
        )
    ).scalars().all():
        latest_bom.setdefault(bom.style_id, bom)
    if not latest_bom:
        return []
    lines_by_bom: dict[int, list[BomItem]] = {}
    for line in (
        await db.execute(
            select(BomItem).where(
                BomItem.tenant_id == tenant_id,
                BomItem.bom_id.in_([b.id for b in latest_bom.values()]),
                BomItem.item_id.isnot(None),
            )
        )
    ).scalars().all():
        lines_by_bom.setdefault(line.bom_id, []).append(line)
    item_ids = {ln.item_id for lines in lines_by_bom.values() for ln in lines}
    if not item_ids:
        return []
    items = {
        it.id: it
        for it in (
            await db.execute(select(Item).where(Item.tenant_id == tenant_id, Item.id.in_(item_ids)))
        ).scalars().all()
    }
    categories: dict[int, ItemCategory] = {}
    if with_categories:
        cat_ids = {it.category_id for it in items.values() if it.category_id}
        if cat_ids:
            categories = {
                c.id: c
                for c in (
                    await db.execute(
                        select(ItemCategory).where(ItemCategory.tenant_id == tenant_id, ItemCategory.id.in_(cat_ids))
                    )
                ).scalars().all()
            }
    actual: dict[tuple[int, int], float] = {}
    for ref_id, item_id, qty, mtype in (
        await db.execute(
            select(StockMovement.reference_id, StockMovement.item_id, StockMovement.quantity, StockMovement.movement_type)
            .where(
                StockMovement.tenant_id == tenant_id,
                StockMovement.reference_type == "CONSUMPTION_ISSUE",
                StockMovement.reference_id.in_([o.id for o in orders]),
                StockMovement.item_id.in_(item_ids),
            )
        )
    ).all():
        if (mtype or "").upper() == "OUT":
            actual[(ref_id, item_id)] = actual.get((ref_id, item_id), 0.0) + _to_float(qty)

    out: list[_ConsumptionLine] = []
    for order in orders:
        style_id = style_by_quotation.get(order.quotation_id)
        if not style_id:
            continue
        order_qty = _to_float(str(order.quantity)) if order.quantity is not None else 0.0
        if order_qty <= 0:
            continue
        bom = latest_bom.get(style_id)
        if not bom:
            continue
        for line in lines_by_bom.get(bom.id, []):
            item = items.get(line.item_id)
            if not item:
                continue
            cat = categories.get(item.category_id) if item.category_id else None
            out.append(
                _ConsumptionLine(order, style_id, order_qty, bom, line, item, cat, actual.get((order.id, line.item_id), 0.0))
            )
    return out


async def rule_wastage_vs_bom(
    db: AsyncSession, tenant_id: int, config: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """Orders with actual consumption vs BOM above threshold (reuse wastage report logic)."""
    threshold = (config or {}).get("wastage_threshold_pct", WASTAGE_THRESHOLD_PCT)
    out: list[dict[str, Any]] = []
    for c in await _consumption_lines(db, tenant_id, with_categories=False):
        order, line = c.order, c.line
        base = _to_float(line.base_consumption)
        wastage = _to_float(line.wastage_pct) / 100.0
        expected = c.order_qty * base * (1.0 + wastage)
        actual = c.actual
        if expected <= 0:
            continue
        wastage_pct = (actual - expected) / expected * 100.0
        if wastage_pct < threshold:
            continue
        severity = "high" if wastage_pct >= 25 else "medium"
        item_code = c.item.item_code or str(line.item_id)
        out.append({
            "natural_key": f"wastage_vs_bom:order:{order.id}:item:{line.item_id}",
            "title": f"Order {order.order_code} · {item_code} wastage vs BOM",
            "description": f"Wastage vs BOM: {wastage_pct:+.1f}% (expected {expected:.2f}, actual {actual:.2f}).",
            "severity": severity,
            "reason_text": f"Expected {expected:.2f}, actual {actual:.2f}; {wastage_pct:+.1f}%.",
            "recommended_action": "Investigate cause; log variance; adjust BOM or process.",
            "entity_type": "order",
            "entity_id": order.id,
            "order_id": order.id,
            "evidence_json": _evidence_schema_v1(
                "wastage_vs_bom",
                thresholds={"wastage_threshold_pct": threshold},
                facts={
                    "order_id": order.id,
                    "order_code": order.order_code,
                    "style_id": c.style_id,
                    "bom_id": c.bom.id,
                    "item_id": line.item_id,
                    "item_code": item_code,
                    "expected_qty": round(expected, 4),
                    "actual_qty": round(actual, 4),
                    "wastage_pct_vs_bom": round(wastage_pct, 2),
                },
            ),
        })
    return out


async def rule_trim_overconsumption_above(
    db: AsyncSession, tenant_id: int, config: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """Trim items with actual consumption vs BOM above threshold (e.g. 10%)."""
    threshold = (config or {}).get("trim_wastage_threshold_pct", TRIM_WASTAGE_THRESHOLD_PCT)
    out: list[dict[str, Any]] = []
    for c in await _consumption_lines(db, tenant_id, with_categories=True):
        if not _is_trim_category(c.category):
            continue
        order, line = c.order, c.line
        base = _to_float(line.base_consumption)
        wastage = _to_float(line.wastage_pct) / 100.0
        expected = c.order_qty * base * (1.0 + wastage)
        actual = c.actual
        if expected <= 0:
            continue
        wastage_pct = (actual - expected) / expected * 100.0
        if wastage_pct < threshold:
            continue
        severity = "high" if wastage_pct >= 20 else "medium"
        item_code = c.item.item_code or str(line.item_id)
        out.append({
            "natural_key": f"trim_overconsumption:order:{order.id}:item:{line.item_id}",
            "title": f"Order {order.order_code} · {item_code} trim overconsumption",
            "description": f"Trim wastage vs BOM: {wastage_pct:+.1f}% (expected {expected:.2f}, actual {actual:.2f}).",
            "severity": severity,
            "reason_text": f"Trim item; expected {expected:.2f}, actual {actual:.2f}; {wastage_pct:+.1f}%.",
            "recommended_action": "Review trim issue policy and consumption; adjust BOM if needed.",
            "entity_type": "order",
            "entity_id": order.id,
            "order_id": order.id,
            "evidence_json": _evidence_schema_v1(
                "trim_overconsumption_above",
                thresholds={"trim_wastage_threshold_pct": threshold},
                facts={
                    "order_id": order.id,
                    "order_code": order.order_code,
                    "style_id": c.style_id,
                    "bom_id": c.bom.id,
                    "item_id": line.item_id,
                    "item_code": item_code,
                    "expected_qty": round(expected, 4),
                    "actual_qty": round(actual, 4),
                    "wastage_pct_vs_bom": round(wastage_pct, 2),
                },
            ),
        })
    return out


CLOSED_TNA_ACTION_STATUSES = ("completed", "approved", "cancelled")
TNA_DUE_SOON_DAYS = 7


async def rule_tna_action_overdue(
    db: AsyncSession, tenant_id: int, config: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """TNA action overdue: planned_date < today, status not completed/approved/cancelled, is_active."""
    today = await tenant_today(db, tenant_id)
    stmt = select(OrderFollowupAction).where(
        and_(
            OrderFollowupAction.tenant_id == tenant_id,
            OrderFollowupAction.is_active == True,
            OrderFollowupAction.planned_date.isnot(None),
            OrderFollowupAction.planned_date < today,
            OrderFollowupAction.status.notin_(CLOSED_TNA_ACTION_STATUSES),
        )
    )
    result = await db.execute(stmt)
    rows = result.scalars().all()
    out: list[dict[str, Any]] = []
    for r in rows:
        days_overdue = (today - r.planned_date).days
        severity = "critical" if days_overdue > 7 else "high"
        out.append({
            "natural_key": f"tna_action_overdue:action:{r.id}",
            "title": r.title or f"TNA action #{r.id}",
            "description": f"TNA action overdue by {days_overdue} day(s). Planned {r.planned_date}.",
            "severity": severity,
            "reason_text": f"Planned date {r.planned_date}, {days_overdue} days overdue.",
            "recommended_action": "Complete or reschedule the action.",
            "entity_type": "followup_action",
            "entity_id": r.id,
            "order_id": r.order_id,
            "evidence_json": _evidence_schema_v1(
                "tna_action_overdue",
                thresholds={"critical_after_days": 7},
                facts={
                    "action_id": r.id,
                    "order_id": r.order_id,
                    "planned_date": _d(r.planned_date),
                    "days_overdue": days_overdue,
                    "action_status": r.status,
                },
            ),
        })
    return out


async def rule_tna_action_due_soon(
    db: AsyncSession, tenant_id: int, config: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """TNA action due soon: planned_date in [today, today+N], status open, is_active. Config: tna_due_soon_days (default 7)."""
    today = await tenant_today(db, tenant_id)
    n_days = (config or {}).get("tna_due_soon_days", TNA_DUE_SOON_DAYS)
    due_end = today + timedelta(days=n_days)
    stmt = select(OrderFollowupAction).where(
        and_(
            OrderFollowupAction.tenant_id == tenant_id,
            OrderFollowupAction.is_active == True,
            OrderFollowupAction.planned_date.isnot(None),
            OrderFollowupAction.planned_date >= today,
            OrderFollowupAction.planned_date <= due_end,
            OrderFollowupAction.status.notin_(CLOSED_TNA_ACTION_STATUSES),
        )
    )
    result = await db.execute(stmt)
    rows = result.scalars().all()
    out: list[dict[str, Any]] = []
    for r in rows:
        days_until = (r.planned_date - today).days
        out.append({
            "natural_key": f"tna_action_due_soon:action:{r.id}",
            "title": r.title or f"TNA action #{r.id}",
            "description": f"TNA action due in {days_until} day(s). Planned {r.planned_date}.",
            "severity": "medium",
            "reason_text": f"Planned date {r.planned_date}, due in {days_until} days.",
            "recommended_action": "Review and complete before due date.",
            "entity_type": "followup_action",
            "entity_id": r.id,
            "order_id": r.order_id,
            "evidence_json": _evidence_schema_v1(
                "tna_action_due_soon",
                thresholds={"tna_due_soon_days": n_days},
                facts={
                    "action_id": r.id,
                    "order_id": r.order_id,
                    "planned_date": _d(r.planned_date),
                    "days_until_due": days_until,
                },
            ),
        })
    return out


async def rule_trade_lc_expiry_soon(
    db: AsyncSession, tenant_id: int, config: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """Trade case with linked LC expiring soon."""
    days = int((config or {}).get("trade_lc_expiry_days", 14))
    today = await tenant_today(db, tenant_id)
    cutoff = today + timedelta(days=days)
    cases = (
        await db.execute(
            select(TradeCase).where(
                TradeCase.tenant_id == tenant_id,
                TradeCase.current_stage.notin_(("SETTLED",)),
            )
        )
    ).scalars().all()
    out: list[dict[str, Any]] = []
    for c in cases:
        expiry_date: date | None = None
        if c.master_contract_id:
            contract = await db.get(MasterContract, c.master_contract_id)
            if contract and contract.tenant_id == tenant_id:
                expiry_date = contract.expiry_date
        if not expiry_date and c.btb_lc_id:
            btb = await db.get(BtbLc, c.btb_lc_id)
            if btb and btb.tenant_id == tenant_id:
                expiry_date = btb.expiry_date
        if not expiry_date:
            continue
        if expiry_date <= cutoff:
            days_left = (expiry_date - today).days
            severity = "critical" if days_left <= 3 else "high"
            out.append(
                {
                    "natural_key": f"trade_lc_expiry_soon:trade_case:{c.id}",
                    "title": f"Trade case {c.reference} LC expiry soon",
                    "description": f"Linked LC/contract expires in {days_left} day(s).",
                    "severity": severity,
                    "reason_text": f"Expiry date {expiry_date}.",
                    "recommended_action": "Review LC extension or expedite shipment and docs.",
                    "entity_type": "trade_case",
                    "entity_id": c.id,
                    "order_id": c.order_id,
                    "evidence_json": _evidence_schema_v1(
                        "trade_lc_expiry_soon",
                        thresholds={"trade_lc_expiry_days": days},
                        facts={
                            "trade_case_id": c.id,
                            "reference": c.reference,
                            "expiry_date": expiry_date.isoformat(),
                            "days_until_expiry": days_left,
                            "master_contract_id": c.master_contract_id,
                            "btb_lc_id": c.btb_lc_id,
                        },
                    ),
                }
            )
    return out


async def rule_trade_docs_missing_before_etd(
    db: AsyncSession, tenant_id: int, config: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """Trade case near ETD with missing core docs."""
    days = int((config or {}).get("trade_docs_before_etd_days", 5))
    required_docs = {str(x).upper() for x in ((config or {}).get("trade_required_docs") or ["PI", "INVOICE", "PACKING_LIST"])}
    today = await tenant_today(db, tenant_id)
    cutoff = today + timedelta(days=days)
    cases = (
        await db.execute(
            select(TradeCase).where(
                TradeCase.tenant_id == tenant_id,
                TradeCase.current_stage.notin_(("SETTLED",)),
                TradeCase.etd.isnot(None),
                TradeCase.etd <= cutoff,
            )
        )
    ).scalars().all()
    out: list[dict[str, Any]] = []
    for c in cases:
        docs = (
            await db.execute(
                select(TradeDocument.document_type).where(
                    TradeDocument.tenant_id == tenant_id,
                    TradeDocument.trade_case_id == c.id,
                )
            )
        ).scalars().all()
        have = {str(d).upper() for d in docs}
        missing = sorted(required_docs - have)
        if not missing:
            continue
        days_left = (c.etd - today).days if c.etd else 999
        severity = "critical" if days_left <= 2 else "high"
        out.append(
            {
                "natural_key": f"trade_docs_missing_before_etd:trade_case:{c.id}",
                "title": f"Trade case {c.reference} missing docs before ETD",
                "description": f"Missing documents before ETD: {', '.join(missing)}.",
                "severity": severity,
                "reason_text": f"ETD {c.etd}; missing {', '.join(missing)}.",
                "recommended_action": "Upload missing shipping/commercial documents immediately.",
                "entity_type": "trade_case",
                "entity_id": c.id,
                "order_id": c.order_id,
                "evidence_json": _evidence_schema_v1(
                    "trade_docs_missing_before_etd",
                    thresholds={
                        "trade_docs_before_etd_days": days,
                        "trade_required_docs": sorted(required_docs),
                    },
                    facts={
                        "trade_case_id": c.id,
                        "reference": c.reference,
                        "etd": _d(c.etd),
                        "days_to_etd": days_left,
                        "missing_doc_types": missing,
                    },
                ),
            }
        )
    return out


async def rule_trade_shipment_delayed(
    db: AsyncSession, tenant_id: int, config: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """Shipment has ETA in the past and not delivered/closed."""
    delayed_status_block = {"DELIVERED", "CLOSED"}
    today = await tenant_today(db, tenant_id)
    rows = (
        await db.execute(
            select(Shipment).where(
                Shipment.tenant_id == tenant_id,
                Shipment.eta.isnot(None),
                Shipment.eta < today,
            )
        )
    ).scalars().all()
    out: list[dict[str, Any]] = []
    for s in rows:
        if (s.status or "").upper() in delayed_status_block:
            continue
        days_over = (today - s.eta).days if s.eta else 0
        case = await db.get(TradeCase, s.trade_case_id)
        if not case or case.tenant_id != tenant_id:
            continue
        out.append(
            {
                "natural_key": f"trade_shipment_delayed:shipment:{s.id}",
                "title": f"Shipment {s.reference} delayed",
                "description": f"Shipment ETA passed by {days_over} day(s).",
                "severity": "high" if days_over < 5 else "critical",
                "reason_text": f"ETA {s.eta}, status {s.status}.",
                "recommended_action": "Follow up with carrier and update ETA/status.",
                "entity_type": "shipment",
                "entity_id": s.id,
                "order_id": case.order_id,
                "evidence_json": _evidence_schema_v1(
                    "trade_shipment_delayed",
                    facts={
                        "shipment_id": s.id,
                        "trade_case_id": case.id,
                        "reference": s.reference,
                        "eta": _d(s.eta),
                        "days_past_eta": days_over,
                        "shipment_status": s.status,
                    },
                ),
            }
        )
    return out


async def rule_trade_case_stuck(
    db: AsyncSession, tenant_id: int, config: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """Trade case not updated for configured days and not settled."""
    days = int((config or {}).get("trade_case_stuck_days", 10))
    cutoff = utc_naive_plus(days=-days)
    rows = (
        await db.execute(
            select(TradeCase).where(
                TradeCase.tenant_id == tenant_id,
                TradeCase.current_stage.notin_(("SETTLED",)),
                TradeCase.updated_at < cutoff,
            )
        )
    ).scalars().all()
    out: list[dict[str, Any]] = []
    for c in rows:
        out.append(
            {
                "natural_key": f"trade_case_stuck:trade_case:{c.id}",
                "title": f"Trade case {c.reference} stuck in {c.current_stage}",
                "description": f"No updates in the last {days} day(s).",
                "severity": "medium",
                "reason_text": f"Last update at {c.updated_at.isoformat()}.",
                "recommended_action": "Review blockers and move case to next stage.",
                "entity_type": "trade_case",
                "entity_id": c.id,
                "order_id": c.order_id,
                "evidence_json": _evidence_schema_v1(
                    "trade_case_stuck",
                    thresholds={"trade_case_stuck_days": days},
                    facts={
                        "trade_case_id": c.id,
                        "reference": c.reference,
                        "current_stage": c.current_stage,
                        "last_updated_at": c.updated_at.isoformat() if c.updated_at else None,
                    },
                ),
            }
        )
    return out


def _utilization_band(percent: float) -> str:
    if percent < 50:
        return "VERY_GOOD"
    if percent < 60:
        return "GOOD"
    if percent < 65:
        return "SATISFACTORY"
    if percent <= 70:
        return "NO_CREDIT"
    return "RED_FLAG"


async def rule_master_contract_expiry_soon(
    db: AsyncSession, tenant_id: int, config: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """Active/open Master Contract / Export LC with expiry_date within the horizon (direct MSC, not only via trade case)."""
    days = int((config or {}).get("master_contract_expiry_days", MASTER_CONTRACT_EXPIRY_DAYS))
    today = await tenant_today(db, tenant_id)
    cutoff = today + timedelta(days=days)
    rows = (
        await db.execute(
            select(MasterContract).where(
                MasterContract.tenant_id == tenant_id,
                MasterContract.expiry_date.is_not(None),
                MasterContract.expiry_date <= cutoff,
                MasterContract.status.notin_(("CLOSED", "CANCELLED", "CANCEL")),
            )
        )
    ).scalars().all()
    out: list[dict[str, Any]] = []
    for c in rows:
        expiry = c.expiry_date
        if expiry is None:
            continue
        days_left = (expiry - today).days
        severity = "critical" if days_left <= 3 else "high"
        out.append(
            {
                "natural_key": f"master_contract_expiry_soon:master_contract:{c.id}",
                "title": f"Master contract {c.reference} expires soon",
                "description": f"MSC/LC expires in {days_left} day(s).",
                "severity": severity,
                "reason_text": f"Expiry date {expiry}.",
                "recommended_action": "Extend the LC/contract or finish shipment and documents before expiry.",
                "entity_type": "master_contract",
                "entity_id": c.id,
                "order_id": None,
                "evidence_json": _evidence_schema_v1(
                    "master_contract_expiry_soon",
                    thresholds={"master_contract_expiry_days": days},
                    facts={
                        "master_contract_id": c.id,
                        "reference": c.reference,
                        "status": c.status,
                        "expiry_date": expiry.isoformat(),
                        "days_until_expiry": days_left,
                    },
                ),
            }
        )
    return out


async def rule_proforma_invoice_pending_too_long(
    db: AsyncSession, tenant_id: int, config: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """PI still DRAFT (not issued/confirmed) older than threshold days."""
    days = int((config or {}).get("pi_pending_days", PI_PENDING_DAYS))
    today = await tenant_today(db, tenant_id)
    cutoff = today - timedelta(days=days)
    rows = (
        await db.execute(
            select(ProformaInvoice).where(
                ProformaInvoice.tenant_id == tenant_id,
                ProformaInvoice.status.in_(("DRAFT",)),
            )
        )
    ).scalars().all()
    out: list[dict[str, Any]] = []
    for pi in rows:
        ref_date = pi.invoice_date or (pi.created_at.date() if pi.created_at else None)
        if ref_date is None or ref_date > cutoff:
            continue
        out.append(
            {
                "natural_key": f"proforma_invoice_pending_too_long:proforma_invoice:{pi.id}",
                "title": f"Proforma invoice {pi.reference} still draft",
                "description": f"PI has stayed DRAFT for more than {days} day(s).",
                "severity": "medium",
                "reason_text": f"Reference date {ref_date}, threshold {days} days.",
                "recommended_action": "Issue or cancel the PI; link to MSC/orders if ready.",
                "entity_type": "proforma_invoice",
                "entity_id": pi.id,
                "order_id": None,
                "evidence_json": _evidence_schema_v1(
                    "proforma_invoice_pending_too_long",
                    thresholds={"pi_pending_days": days},
                    facts={
                        "proforma_invoice_id": pi.id,
                        "reference": pi.reference,
                        "status": pi.status,
                        "reference_date": ref_date.isoformat(),
                        "cutoff_date": cutoff.isoformat(),
                    },
                ),
            }
        )
    return out


async def rule_master_contract_btb_utilization_risk(
    db: AsyncSession, tenant_id: int, config: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """Alert when master contract BTB utilization reaches risk zone.

    Defaults:
    - minimum_alert_pct = 65
    - red_flag_pct = 70
    """
    minimum_alert_pct = float((config or {}).get("minimum_alert_pct", 65))
    red_flag_pct = float((config or {}).get("red_flag_pct", 70))
    rows = (
        await db.execute(
            select(MasterContract).where(
                MasterContract.tenant_id == tenant_id,
                MasterContract.amount.isnot(None),
                MasterContract.amount > 0,
            )
        )
    ).scalars().all()
    out: list[dict[str, Any]] = []
    for contract in rows:
        amount = float(contract.amount or 0)
        utilized = float(contract.btb_utilized_amount or 0)
        if amount <= 0:
            continue
        pct = (utilized / amount) * 100
        if pct < minimum_alert_pct:
            continue
        band = _utilization_band(pct)
        if pct > red_flag_pct:
            severity = "critical"
        elif pct >= red_flag_pct:
            severity = "high"
        else:
            severity = "medium"
        out.append(
            {
                "natural_key": f"master_contract_btb_utilization_risk:master_contract:{contract.id}",
                "title": f"Master contract {contract.reference} BTB utilization at {pct:.1f}%",
                "description": (
                    f"BTB utilization is {pct:.1f}% ({utilized:.2f} of {amount:.2f}), "
                    f"band: {band.replace('_', ' ')}."
                ),
                "severity": severity,
                "reason_text": (
                    f"Utilized {utilized:.2f} against amount {amount:.2f}; threshold {minimum_alert_pct:.1f}%."
                ),
                "recommended_action": (
                    "Review BTB opening approvals and raw material costing to stay within policy."
                ),
                "entity_type": "master_contract",
                "entity_id": contract.id,
                "order_id": None,
                "evidence_json": _evidence_schema_v1(
                    "master_contract_btb_utilization_risk",
                    thresholds={
                        "minimum_alert_pct": minimum_alert_pct,
                        "red_flag_pct": red_flag_pct,
                    },
                    facts={
                        "master_contract_id": contract.id,
                        "reference": contract.reference,
                        "contract_amount": amount,
                        "btb_utilized_amount": utilized,
                        "utilization_pct": round(pct, 2),
                        "band": band,
                    },
                ),
            }
        )
    return out


async def rule_btb_lc_maturity_due_or_overdue(
    db: AsyncSession, tenant_id: int, config: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """Alert when BTB LC maturity is near or overdue and not realized.

    Defaults:
    - due_soon_days = 7
    """
    due_soon_days = int((config or {}).get("due_soon_days", 7))
    today = await tenant_today(db, tenant_id)
    due_cutoff = today + timedelta(days=due_soon_days)
    rows = (
        await db.execute(
            select(BtbLcAccounting, BtbLc)
            .join(BtbLc, BtbLc.id == BtbLcAccounting.btb_lc_id)
            .where(
                BtbLcAccounting.tenant_id == tenant_id,
                BtbLc.tenant_id == tenant_id,
                BtbLcAccounting.status != "REALIZED",
                BtbLcAccounting.maturity_date.isnot(None),
            )
        )
    ).all()
    out: list[dict[str, Any]] = []
    for acc, lc in rows:
        maturity = acc.maturity_date
        if maturity is None:
            continue
        if maturity > due_cutoff:
            continue
        days_delta = (maturity - today).days
        if days_delta < 0:
            severity = "critical"
            description = f"Maturity overdue by {abs(days_delta)} day(s)."
        elif days_delta <= 2:
            severity = "high"
            description = f"Maturity due in {days_delta} day(s)."
        else:
            severity = "medium"
            description = f"Maturity due in {days_delta} day(s)."
        out.append(
            {
                "natural_key": f"btb_lc_maturity_due_or_overdue:btb_lc:{lc.id}",
                "title": f"BTB LC {lc.reference} maturity risk",
                "description": description,
                "severity": severity,
                "reason_text": (
                    f"Maturity date {maturity.isoformat()}, status {acc.status}, due soon window {due_soon_days} days."
                ),
                "recommended_action": (
                    "Complete documents acceptance/realization and ensure payment readiness before maturity."
                ),
                "entity_type": "btb_lc",
                "entity_id": lc.id,
                "order_id": None,
                "evidence_json": _evidence_schema_v1(
                    "btb_lc_maturity_due_or_overdue",
                    thresholds={"due_soon_days": due_soon_days},
                    facts={
                        "btb_lc_id": lc.id,
                        "lc_reference": lc.reference,
                        "accounting_id": acc.id,
                        "maturity_date": maturity.isoformat(),
                        "days_to_maturity": days_delta,
                        "accounting_status": acc.status,
                    },
                ),
            }
        )
    return out


async def rule_order_material_cost_overrun(
    db: AsyncSession, tenant_id: int, config: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """P1-8: active orders whose material actual vs quoted/BOM exceeds threshold_pct (default 5)."""
    from app.modules.merch.costing_variance_service import build_order_cost_variance

    threshold = float((config or {}).get("threshold_pct", MATERIAL_COST_OVERRUN_PCT))
    limit = int((config or {}).get("scan_limit", MATERIAL_COST_SCAN_LIMIT))
    limit = max(1, min(limit, 100))
    orders = list(
        (
            await db.execute(
                select(Order)
                .where(
                    Order.tenant_id == tenant_id,
                    Order.status.in_(ACTIVE_ORDER_STATUSES),
                )
                .order_by(Order.id.desc())
                .limit(limit)
            )
        ).scalars().all()
    )
    out: list[dict[str, Any]] = []
    for order in orders:
        payload = await build_order_cost_variance(db, tenant_id=tenant_id, order_id=int(order.id))
        if not payload:
            continue
        totals = payload.get("totals") or {}
        variance_pct = totals.get("variance_pct")
        if variance_pct is None:
            continue
        try:
            pct = float(variance_pct)
        except (TypeError, ValueError):
            continue
        # Only overruns (actual above tentative), not underspend.
        if pct < threshold:
            continue
        tentative = totals.get("tentative_cost")
        actual = totals.get("actual_cost")
        severity = "high" if pct >= 15 else "medium"
        out.append(
            {
                "natural_key": f"order_material_cost_overrun:order:{order.id}",
                "title": f"Material cost overrun: order {order.order_code}",
                "description": (
                    f"Material actual vs quote/BOM is {pct:+.1f}% "
                    f"(tentative {tentative}, actual {actual})."
                ),
                "severity": severity,
                "reason_text": f"Cost variance {pct:+.1f}% exceeds {threshold:g}% threshold.",
                "recommended_action": "Review PO/GRN prices vs quote; adjust BOM or recover variance before shipment.",
                "entity_type": "order",
                "entity_id": int(order.id),
                "order_id": int(order.id),
                "evidence_json": _evidence_schema_v1(
                    "order_material_cost_overrun",
                    thresholds={"threshold_pct": threshold},
                    facts={
                        "order_id": int(order.id),
                        "order_code": order.order_code,
                        "variance_pct": round(pct, 2),
                        "tentative_cost": tentative,
                        "actual_cost": actual,
                        "status": totals.get("status"),
                    },
                ),
            }
        )
    return out


BTB_COVERAGE_HORIZON_DAYS = 60
BTB_COVERAGE_MAX_ALERTS = 50


async def rule_btb_maturity_cash_shortfall(
    db: AsyncSession, tenant_id: int, config: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """P1-2: BTB maturities that fall in a week where projected net cash goes below zero.

    Reuses the audited MFG cash-requirement forecast (Decimal, FX-unknown rows excluded). Returns [] unless
    ``btb_cash_coverage_v1`` AND ``manufacturing_intelligence_v1`` + ``mfg_financial_readiness_v1`` are strictly true.
    Evidence carries no cash amounts (merch viewers see alerts); amounts stay on the finance-gated
    ``/mfg-intelligence/cash-requirement`` endpoint. Read-only; never writes vouchers or bank rows.
    """
    from app.common.business_date import today_local
    from app.common.tenant_feature_keys import (
        is_btb_cash_coverage_v1_enabled,
        is_manufacturing_intelligence_v1_enabled,
    )
    from app.models import Tenant
    from app.modules.mfg_intelligence.cash_requirement_service import MAX_HORIZON_DAYS, build_cash_requirement
    from app.modules.mfg_intelligence.flags import financial_readiness_on, integrated_planning_on, planning_math_v2_on

    tenant = await db.get(Tenant, tenant_id)
    if tenant is None or tenant.id != tenant_id:
        return []
    flags = tenant.feature_flags
    if not (
        is_btb_cash_coverage_v1_enabled(flags)
        and is_manufacturing_intelligence_v1_enabled(flags)
        and financial_readiness_on(tenant)
    ):
        return []
    # Cheap pre-check (superset of the forecast's BTB rows): no candidate BTB LC means no maturity rows,
    # so skip the full forecast. Limits DoS on tenants with no BTB and on repeated manual scans.
    from sqlalchemy import func, select
    from app.models.commercial import BtbLc
    from app.modules.mfg_intelligence.cash_requirement_service import BTB_EXCLUDED_STATUSES

    has_candidate = (
        await db.execute(
            select(BtbLc.id)
            .where(
                BtbLc.tenant_id == tenant_id,
                func.upper(func.trim(BtbLc.status)).notin_(BTB_EXCLUDED_STATUSES),
            )
            .limit(1)
        )
    ).first()
    if has_candidate is None:
        return []

    # Defensive parse: config_json is user-editable. Reject bools and non-integers; clamp the range.
    raw_horizon = (config or {}).get("horizon_days", BTB_COVERAGE_HORIZON_DAYS)
    if isinstance(raw_horizon, bool):
        raw_horizon = BTB_COVERAGE_HORIZON_DAYS
    try:
        horizon = int(raw_horizon)
    except (TypeError, ValueError):
        horizon = BTB_COVERAGE_HORIZON_DAYS
    horizon = max(7, min(horizon, MAX_HORIZON_DAYS))
    today = today_local(tenant)
    # Savepoint only: a failure rolls back this forecast alone. A full session rollback would discard the
    # alert scan's outer work and the tenant binding for the rest of the scan.
    try:
        async with db.begin_nested():
            payload = await build_cash_requirement(
                db,
                tenant,
                date_from=today,
                horizon_days=horizon,
                today=today,
                planning_math_v2=planning_math_v2_on(tenant),
                integrated_planning=integrated_planning_on(tenant),
            )
    except Exception:
        logger.exception("btb_cash_coverage_forecast_failed tenant=%s", tenant_id)
        return []
    weeks = payload.get("weeks") or []
    below = {int(w["week_index"]) for w in weeks if w.get("below_zero")}
    if not below:
        return []
    out: list[dict[str, Any]] = []
    for row in payload.get("rows") or []:
        if row.get("direction") != "OUT" or row.get("category") != "BTB_MATURITY":
            continue
        week_index = row.get("week_index")
        # Skip FX-unknown rows (no base amount) and undated rows: cannot judge coverage.
        if week_index is None or row.get("amount") is None or int(week_index) not in below:
            continue
        source_type = str(row.get("source_type") or "btb_lc")
        source_id = row.get("source_id")
        if source_id is None:
            continue
        due = row.get("due_date")
        due_s = due.isoformat() if hasattr(due, "isoformat") else (str(due) if due else None)
        ref = str(row.get("reference") or f"#{source_id}")
        is_estimated = row.get("confidence") == "ESTIMATED"
        out.append(
            {
                "natural_key": f"btb_maturity_cash_shortfall:{source_type}:{int(source_id)}",
                "title": f"BTB maturity may not be covered by cash: {ref}",
                "description": (
                    f"Projected net cash goes below zero in the week this BTB payment is due ({due_s or 'date unknown'})."
                    + (" The due date is estimated." if is_estimated else "")
                ),
                "severity": "medium" if is_estimated else "high",
                "reason_text": (
                    "Forecast week closing cash is negative with this BTB maturity in the week. "
                    "See Finance / Manufacturing cash requirement for amounts."
                ),
                "recommended_action": (
                    "Arrange funding or collections before the maturity date; review the cash requirement forecast."
                ),
                "entity_type": "btb_lc",
                "entity_id": int(source_id) if source_type == "btb_lc" else None,
                "order_id": None,
                "evidence_json": _evidence_schema_v1(
                    "btb_maturity_cash_shortfall",
                    thresholds={"horizon_days": horizon},
                    facts={
                        "reference": ref,
                        "source_type": source_type,
                        "source_id": int(source_id),
                        "due_date": due_s,
                        "week_index": int(week_index),
                        "date_confidence": row.get("confidence"),
                        "forecast_complete": bool(payload.get("forecast_complete")),
                    },
                ),
            }
        )
        if len(out) >= BTB_COVERAGE_MAX_ALERTS:
            break
    return out


async def rule_production_cm_overrun(
    db: AsyncSession, tenant_id: int, config: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """CM actual exceeds quoted CM beyond tenant threshold (see production CM recalc)."""
    stmt = (
        select(CmCostActual, Order)
        .outerjoin(Order, Order.id == CmCostActual.order_id)
        .where(
            CmCostActual.tenant_id == tenant_id,
            CmCostActual.is_over_budget.is_(True),
            CmCostActual.order_id.isnot(None),
        )
    )
    result = await db.execute(stmt)
    out: list[dict[str, Any]] = []
    for cm, ord_row in result.all():
        oid = int(cm.order_id)  # type: ignore[arg-type]
        sid = int(cm.style_id) if cm.style_id is not None else 0
        pd = cm.period_date.isoformat()
        natural_key = f"production_cm_overrun:order:{oid}:period:{pd}:style:{sid}"
        code = ord_row.order_code if ord_row else f"#{oid}"
        actual = float(cm.actual_cm_per_piece or 0)
        quoted = float(cm.quoted_cm_per_piece or 0)
        var_pct = float(cm.variance_pct or 0)
        severity = "high" if var_pct > 20 else "medium"
        out.append(
            {
                "natural_key": natural_key,
                "title": f"CM overrun: order {code} ({pd})",
                "description": (
                    f"Actual CM {actual:.4f} vs quoted {quoted:.4f} per piece "
                    f"(variance {var_pct:.1f}%)."
                ),
                "severity": severity,
                "reason_text": f"Production CM recalc flagged spend vs quoted CM for period {pd}.",
                "recommended_action": "Review line efficiency, rework, and costing inputs; adjust quote or recover variance.",
                "entity_type": "order",
                "entity_id": oid,
                "order_id": oid,
                "evidence_json": _evidence_schema_v1(
                    "production_cm_overrun",
                    thresholds={"high_severity_variance_pct": 20},
                    facts={
                        "order_id": oid,
                        "order_code": code,
                        "period_date": pd,
                        "style_id": sid,
                        "actual_cm_per_piece": round(actual, 6),
                        "quoted_cm_per_piece": round(quoted, 6),
                        "variance_pct": round(var_pct, 2),
                    },
                ),
            }
        )
    return out


def _mfg_predictive_rule(kind: str):
    """Manufacturing Intelligence Phase 4: reads stored, alert-eligible findings only (returns [] while the strict
    flag mfg_predictive_intelligence_v1 is off). Imported lazily so the merch alert engine never depends on it."""

    async def _rule(db: AsyncSession, tenant_id: int, config: dict[str, Any] | None) -> list[dict[str, Any]]:
        from app.modules.mfg_planning.predictive_alert_rules import run_kind

        return await run_kind(db, tenant_id, kind, config)

    _rule.__name__ = f"rule_mfg_{kind.lower()}"
    return _rule


MFG_PREDICTIVE_RULES: dict[str, tuple[str, str, str, str]] = {
    # rule_key: (finding kind, name, default severity, entity type)
    "mfg_delivery_risk": ("DELIVERY_RISK", "Predicted late delivery", "high", "order"),
    "mfg_late_material": ("LATE_MATERIAL", "Material arriving late for production", "high", "order"),
    "mfg_capacity_overload": ("CAPACITY_OVERLOAD", "Sewing line overloaded", "high", "sewing_line"),
    "mfg_line_idle": ("LINE_IDLE", "Sewing line idle", "medium", "sewing_line"),
    "mfg_output_drop": ("OUTPUT_DROP", "Unusual output drop", "medium", "sewing_line"),
    "mfg_quality_spike": ("QUALITY_SPIKE", "Unusual rejection spike", "medium", "sewing_line"),
}


START_READINESS_MAX_ALERTS = 50


async def rule_material_short_before_line_start(
    db: AsyncSession, tenant_id: int, config: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """P1-5: a line plan starting within the window whose material pool does not cover its requirement.

    Returns [] unless ``start_readiness_alerts_enabled`` is strictly true. One alert per (line plan, item).
    Evidence carries no quantities (merch viewers see alerts); quantities stay on the inventory-gated
    ``GET /inventory/start-readiness``. Read-only; never changes POs, reservations or plans.
    """
    from app.common.business_date import today_local
    from app.common.tenant_feature_keys import is_start_readiness_alerts_enabled
    from app.models import Tenant
    from app.modules.inventory.start_readiness_service import (
        DEFAULT_WINDOW_DAYS,
        STATUS_AT_RISK,
        assess_start_readiness,
        clamp_window_days,
        urgency_severity,
    )

    tenant = await db.get(Tenant, tenant_id)
    if tenant is None or tenant.id != tenant_id:
        return []
    if not is_start_readiness_alerts_enabled(tenant.feature_flags):
        return []
    window = clamp_window_days((config or {}).get("window_days", DEFAULT_WINDOW_DAYS))
    today = today_local(tenant)
    # No local try/except: the scan engine runs each rule in its own savepoint and marks a failed rule as
    # failed in the scan log. Swallowing the error here would show a broken assessment as "no shortages".
    results = await assess_start_readiness(db, tenant_id, window_days=window, today=today)

    out: list[dict[str, Any]] = []
    for line in results:
        if line.status != STATUS_AT_RISK:
            continue
        for short in line.short_items:
            if len(out) >= START_READINESS_MAX_ALERTS:
                return out
            out.append(
                {
                    "natural_key": f"mat_short:{line.config_id}:{short.item_id}",
                    "title": f"Material short before line start: {short.item_code} for {line.order_code}",
                    "description": (
                        f"{short.item_code} is not covered before {line.line_code} starts on "
                        f"{line.start_date.isoformat()} ({line.days_to_start} day(s) away)."
                    ),
                    "severity": urgency_severity(line.days_to_start),
                    "reason_text": "Stock and POs expected before the line start do not cover the planned requirement.",
                    "recommended_action": "Expedite the PO, check the receiving date, or re-sequence the line plan.",
                    "entity_type": "order",
                    "entity_id": line.order_id,
                    "order_id": line.order_id,
                    "evidence_json": _evidence_schema_v1(
                        "material_short_before_line_start",
                        thresholds={"window_days": window},
                        facts={
                            "line_config_id": line.config_id,
                            "line_code": line.line_code,
                            "order_code": line.order_code,
                            "item_code": short.item_code,
                            "item_name": short.item_name,
                            "start_date": line.start_date.isoformat(),
                            "days_to_start": line.days_to_start,
                            "po_before_start": short.po_before_start,
                            "earliest_po_after_start": (
                                short.earliest_po_after_start.isoformat() if short.earliest_po_after_start else None
                            ),
                        },
                    ),
                }
            )
    return out


RULE_REGISTRY: dict[str, callable] = {
    "followup_overdue": rule_followup_overdue,
    "tna_action_overdue": rule_tna_action_overdue,
    "tna_action_due_soon": rule_tna_action_due_soon,
    "order_missing_delivery_date": rule_order_missing_delivery_date,
    "quotation_pending_too_long": rule_quotation_pending_too_long,
    "order_missing_tna": rule_order_missing_tna,
    "wastage_vs_bom": rule_wastage_vs_bom,
    "trim_overconsumption_above": rule_trim_overconsumption_above,
    "trade_lc_expiry_soon": rule_trade_lc_expiry_soon,
    "trade_docs_missing_before_etd": rule_trade_docs_missing_before_etd,
    "trade_shipment_delayed": rule_trade_shipment_delayed,
    "trade_case_stuck": rule_trade_case_stuck,
    "master_contract_btb_utilization_risk": rule_master_contract_btb_utilization_risk,
    "master_contract_expiry_soon": rule_master_contract_expiry_soon,
    "btb_lc_maturity_due_or_overdue": rule_btb_lc_maturity_due_or_overdue,
    "proforma_invoice_pending_too_long": rule_proforma_invoice_pending_too_long,
    "production_cm_overrun": rule_production_cm_overrun,
    "order_material_cost_overrun": rule_order_material_cost_overrun,
    "btb_maturity_cash_shortfall": rule_btb_maturity_cash_shortfall,
    "material_short_before_line_start": rule_material_short_before_line_start,
    **{key: _mfg_predictive_rule(spec[0]) for key, spec in MFG_PREDICTIVE_RULES.items()},
}

DEFAULT_DEFINITIONS: list[dict[str, Any]] = [
    {"rule_key": "followup_overdue", "name": "Follow-up overdue", "severity_default": "high", "entity_type": "followup"},
    {"rule_key": "tna_action_overdue", "name": "TNA action overdue", "severity_default": "high", "entity_type": "followup_action"},
    {"rule_key": "tna_action_due_soon", "name": "TNA action due soon", "severity_default": "medium", "entity_type": "followup_action"},
    {"rule_key": "order_missing_delivery_date", "name": "Order missing delivery date", "severity_default": "high", "entity_type": "order"},
    {"rule_key": "quotation_pending_too_long", "name": "Quotation pending too long", "severity_default": "medium", "entity_type": "quotation"},
    {"rule_key": "order_missing_tna", "name": "Order has no TNA plan", "severity_default": "high", "entity_type": "order"},
    {"rule_key": "wastage_vs_bom", "name": "High wastage vs BOM", "severity_default": "medium", "entity_type": "order"},
    {"rule_key": "trim_overconsumption_above", "name": "Trim overconsumption above threshold", "severity_default": "high", "entity_type": "order"},
    {"rule_key": "trade_lc_expiry_soon", "name": "Trade LC expiry soon", "severity_default": "high", "entity_type": "trade_case"},
    {"rule_key": "trade_docs_missing_before_etd", "name": "Trade docs missing before ETD", "severity_default": "high", "entity_type": "trade_case"},
    {"rule_key": "trade_shipment_delayed", "name": "Trade shipment delayed", "severity_default": "high", "entity_type": "shipment"},
    {"rule_key": "trade_case_stuck", "name": "Trade case stuck in stage", "severity_default": "medium", "entity_type": "trade_case"},
    {"rule_key": "master_contract_btb_utilization_risk", "name": "Master contract BTB utilization risk", "severity_default": "high", "entity_type": "master_contract"},
    {"rule_key": "master_contract_expiry_soon", "name": "Master contract / Export LC expiry soon", "severity_default": "high", "entity_type": "master_contract"},
    {"rule_key": "btb_lc_maturity_due_or_overdue", "name": "BTB LC maturity due/overdue", "severity_default": "high", "entity_type": "btb_lc"},
    {"rule_key": "proforma_invoice_pending_too_long", "name": "Proforma invoice still draft", "severity_default": "medium", "entity_type": "proforma_invoice"},
    {"rule_key": "production_cm_overrun", "name": "Production CM overrun vs quote", "severity_default": "high", "entity_type": "order"},
    {
        "rule_key": "order_material_cost_overrun",
        "name": "Order material cost overrun vs quote",
        "severity_default": "high",
        "entity_type": "order",
    },
    {
        "rule_key": "btb_maturity_cash_shortfall",
        "name": "BTB maturity not covered by projected cash",
        "severity_default": "high",
        "entity_type": "btb_lc",
    },
    {
        "rule_key": "material_short_before_line_start",
        "name": "Material short before line start",
        "severity_default": "high",
        "entity_type": "order",
    },
    *(
        {"rule_key": key, "name": name, "severity_default": severity, "entity_type": entity}
        for key, (_kind, name, severity, entity) in MFG_PREDICTIVE_RULES.items()
    ),
]

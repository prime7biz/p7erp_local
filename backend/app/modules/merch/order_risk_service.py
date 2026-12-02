"""P1-3 unified order-risk score and TNA overdue heatmap (read-only, heuristic_v2).

Signals per open order (each 0..1, with a plain-words detail):
- TNA_OVERDUE: open TNA milestones planned before today. Mandatory milestones count double and
  lateness raises the weight (up to 2x at 14 days late).
- TIME_PRESSURE: days left until the order delivery date (passed dates score 1.0).
- PRODUCTION: the latest Phase 4 delivery forecast snapshot (band LATE 1.0, AT_RISK 0.6, ON_TRACK 0.0).
  Read only, never recomputed here. Used only when the Phase 4 gate is on (manufacturing_intelligence_v1
  and mfg_predictive_intelligence_v1, strict true) and the snapshot is at most FRESH_DAYS old.
  The forecast is not yet calibrated, and the detail says so.

Not assessed yet: MATERIAL (needs BOM vs GRN coverage). Not-assessed signals have weight 0 and are left out
of the average, so the score is always a weighted average of the signals that were actually assessed.

Rounding: signals are averaged unrounded; the final score is rounded once to 3 decimals and the band is
taken from that rounded score, so the number shown and the band always agree.

Money is never part of this output. Nothing is written: no prediction log rows, alerts or plan changes.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.business_date import tenant_today
from app.models import Customer, Order
from app.models.merch import OrderFollowupAction
from app.models.mfg_predictive import MfgPredictionSnapshot
from app.modules.mfg_intelligence.delivery_forecast_service import MODEL_VERSION as PHASE4_FORECAST_MODEL

MODEL_VERSION = "heuristic_v2"
MAX_SCAN_ORDERS = 500
MAX_LIMIT = 50
DEFAULT_LIMIT = 20
MAX_HEATMAP_WEEKS = 12
DEFAULT_HEATMAP_WEEKS = 8
MAX_HEATMAP_ROWS = 20
UNASSIGNED_PHASE = "UNASSIGNED"
FRESH_DAYS = 2

_PIPELINE_DONE = ("SHIPPED", "PAYMENT_RECEIVED", "COMPLETED")
_ORDER_EXCLUDED_STATUS = ("CANCELLED",)
_TNA_CLOSED = ("completed", "approved", "cancelled")

WEIGHT_TNA = 0.4
WEIGHT_TIME = 0.2
WEIGHT_PRODUCTION = 0.4
TNA_SATURATION_POINTS = 6.0
LATE_CAP_DAYS = 14
HIGH_THRESHOLD = 0.6
MEDIUM_THRESHOLD = 0.3
PRODUCTION_BAND_SCORE = {"LATE": 1.0, "AT_RISK": 0.6, "ON_TRACK": 0.0}
NOT_ASSESSED_SIGNALS = ("MATERIAL",)


class SignalOut(BaseModel):
    code: str
    label: str
    score: float = Field(ge=0.0, le=1.0)
    weight: float
    assessed: bool
    detail: str


class OrderRiskItemOut(BaseModel):
    order_id: int
    order_code: str
    style_ref: str | None = None
    buyer_name: str | None = None
    delivery_date: date | None = None
    days_to_delivery: int | None = None
    score: float
    band: str
    reasons: list[str]
    signals: list[SignalOut]


class OrderRiskListOut(BaseModel):
    enabled: bool
    model_version: str = MODEL_VERSION
    generated_at: datetime | None = None
    today: date | None = None
    signals_not_assessed: list[str] = Field(default_factory=lambda: list(NOT_ASSESSED_SIGNALS))
    items: list[OrderRiskItemOut] = Field(default_factory=list)


class OrderRiskDetailOut(BaseModel):
    enabled: bool
    model_version: str = MODEL_VERSION
    generated_at: datetime | None = None
    item: OrderRiskItemOut | None = None
    reason: str | None = None


class HeatmapColumnOut(BaseModel):
    key: str
    label: str
    start: date | None = None
    end: date | None = None


class HeatmapRowOut(BaseModel):
    phase: str
    counts: list[int]
    total: int


class TnaHeatmapOut(BaseModel):
    enabled: bool
    model_version: str = MODEL_VERSION
    generated_at: datetime | None = None
    today: date | None = None
    columns: list[HeatmapColumnOut] = Field(default_factory=list)
    rows: list[HeatmapRowOut] = Field(default_factory=list)
    truncated: bool = False


def band_for(score: float) -> str:
    if score >= HIGH_THRESHOLD:
        return "HIGH"
    if score >= MEDIUM_THRESHOLD:
        return "MEDIUM"
    return "LOW"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _tna_signal(overdue: list[tuple[date, bool]], today: date) -> tuple[float, str]:
    """Unrounded TNA score in 0..1 plus its detail sentence."""
    if not overdue:
        return 0.0, "No overdue open TNA milestones"
    points = 0.0
    mandatory = 0
    oldest_late = 0
    for planned, is_mandatory in overdue:
        days_late = max(0, (today - planned).days)
        oldest_late = max(oldest_late, days_late)
        if is_mandatory:
            mandatory += 1
        points += (2.0 if is_mandatory else 1.0) * (1.0 + min(days_late, LATE_CAP_DAYS) / LATE_CAP_DAYS)
    score = min(1.0, points / TNA_SATURATION_POINTS)
    return score, (
        f"{len(overdue)} overdue TNA milestone(s), {mandatory} mandatory, oldest {oldest_late} day(s) late"
    )


def _time_signal(delivery_date: date | None, today: date) -> tuple[float, bool, str]:
    """Unrounded time score, whether it was assessed, and its detail sentence."""
    if delivery_date is None:
        return 0.0, False, "No delivery date on the order, so time pressure is not assessed"
    days_left = (delivery_date - today).days
    if days_left < 0:
        return 1.0, True, f"Delivery date passed {-days_left} day(s) ago"
    if days_left <= 7:
        return 0.8, True, f"Delivery in {days_left} day(s)"
    if days_left <= 14:
        return 0.5, True, f"Delivery in {days_left} day(s)"
    if days_left <= 30:
        return 0.2, True, f"Delivery in {days_left} day(s)"
    return 0.0, True, f"Delivery in {days_left} day(s)"


def _production_signal(production: dict[str, Any] | None) -> tuple[float, bool, str]:
    """Phase 4 snapshot band -> score. Any other band (UNKNOWN, COMPLETE, missing) is not assessed."""
    if not production:
        return 0.0, False, "No recent delivery forecast for this order (not assessed)"
    band = str(production.get("band") or "")
    if band not in PRODUCTION_BAND_SCORE:
        return 0.0, False, "Delivery forecast has no usable band (not assessed)"
    p50 = production.get("p50_date")
    p50_text = p50.isoformat() if isinstance(p50, date) else "not available"
    label = band.replace("_", " ").lower()
    return PRODUCTION_BAND_SCORE[band], True, (
        f"Delivery forecast {label} (P50 {p50_text}); the forecast is not yet calibrated"
    )


def score_order(
    *,
    overdue_tna: list[tuple[date, bool]],
    delivery_date: date | None,
    today: date,
    production: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Pure scoring (no database). Returns score, band, reasons and the signal breakdown.

    `production` is the latest fresh Phase 4 snapshot as a dict (band, p50_date), or None when the
    Phase 4 gate is off or nothing fresh exists.
    """
    tna_raw, tna_detail = _tna_signal(overdue_tna, today)
    time_raw, time_assessed, time_detail = _time_signal(delivery_date, today)
    prod_raw, prod_assessed, prod_detail = _production_signal(production)
    raw_signals: list[dict[str, Any]] = [
        {
            "code": "TNA_OVERDUE",
            "label": "TNA milestones overdue",
            "raw": tna_raw,
            "weight": WEIGHT_TNA,
            "assessed": True,
            "detail": tna_detail,
        },
        {
            "code": "TIME_PRESSURE",
            "label": "Time to delivery",
            "raw": time_raw,
            "weight": WEIGHT_TIME if time_assessed else 0.0,
            "assessed": time_assessed,
            "detail": time_detail,
        },
        {
            "code": "PRODUCTION",
            "label": "Production delivery forecast",
            "raw": prod_raw,
            "weight": WEIGHT_PRODUCTION if prod_assessed else 0.0,
            "assessed": prod_assessed,
            "detail": prod_detail,
        },
        {
            "code": "MATERIAL",
            "label": "Material coverage",
            "raw": 0.0,
            "weight": 0.0,
            "assessed": False,
            "detail": "Not assessed in heuristic_v2 yet",
        },
    ]
    assessed = [s for s in raw_signals if s["assessed"]]
    total_weight = sum(s["weight"] for s in assessed)
    raw_score = sum(s["weight"] * s["raw"] for s in assessed) / total_weight if total_weight else 0.0
    score = round(raw_score, 3)
    contributions = sorted(
        ((s["weight"] * s["raw"], s["detail"]) for s in assessed if s["raw"] > 0),
        key=lambda pair: (-pair[0], pair[1]),
    )
    reasons = [detail for _, detail in contributions[:2]]
    days_to_delivery = (delivery_date - today).days if delivery_date is not None else None
    signals = [
        {
            "code": s["code"],
            "label": s["label"],
            "score": round(s["raw"], 3),
            "weight": s["weight"],
            "assessed": s["assessed"],
            "detail": s["detail"],
        }
        for s in raw_signals
    ]
    return {
        "score": score,
        "band": band_for(score),
        "reasons": reasons,
        "signals": signals,
        "days_to_delivery": days_to_delivery,
    }


def _item(
    row: Any,
    overdue: list[tuple[date, bool]],
    today: date,
    production: dict[str, Any] | None,
) -> OrderRiskItemOut:
    scored = score_order(
        overdue_tna=overdue,
        delivery_date=row.delivery_date,
        today=today,
        production=production,
    )
    return OrderRiskItemOut(
        order_id=row.id,
        order_code=row.order_code,
        style_ref=row.style_ref,
        buyer_name=row.buyer_name,
        delivery_date=row.delivery_date,
        days_to_delivery=scored["days_to_delivery"],
        score=scored["score"],
        band=scored["band"],
        reasons=scored["reasons"],
        signals=[SignalOut(**s) for s in scored["signals"]],
    )


def _open_order_select(tenant_id: int):
    return (
        select(
            Order.id,
            Order.order_code,
            Order.style_ref,
            Order.delivery_date,
            Customer.name.label("buyer_name"),
        )
        .select_from(Order)
        .outerjoin(Customer, and_(Customer.id == Order.customer_id, Customer.tenant_id == tenant_id))
        .where(
            Order.tenant_id == tenant_id,
            Order.status.notin_(_ORDER_EXCLUDED_STATUS),
            Order.pipeline_status.notin_(_PIPELINE_DONE),
        )
    )


async def _overdue_tna_by_order(
    db: AsyncSession, *, tenant_id: int, order_ids: list[int], today: date
) -> dict[int, list[tuple[date, bool]]]:
    if not order_ids:
        return {}
    rows = (
        await db.execute(
            select(
                OrderFollowupAction.order_id,
                OrderFollowupAction.planned_date,
                OrderFollowupAction.is_mandatory,
            ).where(
                OrderFollowupAction.tenant_id == tenant_id,
                OrderFollowupAction.order_id.in_(order_ids),
                OrderFollowupAction.is_active.is_(True),
                OrderFollowupAction.planned_date.isnot(None),
                OrderFollowupAction.planned_date < today,
                OrderFollowupAction.status.notin_(_TNA_CLOSED),
            )
        )
    ).all()
    out: dict[int, list[tuple[date, bool]]] = {}
    for order_id, planned, mandatory in rows:
        out.setdefault(int(order_id), []).append((planned, bool(mandatory)))
    return out


async def _latest_fresh_production(
    db: AsyncSession, *, tenant_id: int, order_ids: list[int], today: date
) -> dict[int, dict[str, Any]]:
    """Latest Phase 4 snapshot per order, only if as_of_date is within FRESH_DAYS. Tenant-scoped, read only."""
    if not order_ids:
        return {}
    cutoff = today - timedelta(days=FRESH_DAYS)
    rows = (
        await db.execute(
            select(
                MfgPredictionSnapshot.order_id,
                MfgPredictionSnapshot.as_of_date,
                MfgPredictionSnapshot.band,
                MfgPredictionSnapshot.p50_date,
            )
            .where(
                MfgPredictionSnapshot.tenant_id == tenant_id,
                MfgPredictionSnapshot.order_id.in_(order_ids),
                MfgPredictionSnapshot.model_version == PHASE4_FORECAST_MODEL,
                MfgPredictionSnapshot.as_of_date >= cutoff,
                MfgPredictionSnapshot.as_of_date <= today,
            )
            .order_by(MfgPredictionSnapshot.as_of_date.desc(), MfgPredictionSnapshot.id.desc())
        )
    ).all()
    out: dict[int, dict[str, Any]] = {}
    for order_id, _as_of, band, p50 in rows:
        out.setdefault(int(order_id), {"band": band, "p50_date": p50})
    return out


async def build_order_risk_list(
    db: AsyncSession, *, tenant_id: int, limit: int, use_forecast: bool = False
) -> OrderRiskListOut:
    """Top open orders with a delivery date, highest score first (ties: earlier delivery, then id).

    `use_forecast` is the Phase 4 gate; when False the Phase 4 snapshots are not read at all.
    """
    today = await tenant_today(db, tenant_id)
    rows = (
        await db.execute(
            _open_order_select(tenant_id)
            .where(Order.delivery_date.isnot(None))
            .order_by(Order.delivery_date.asc(), Order.id.asc())
            .limit(MAX_SCAN_ORDERS)
        )
    ).all()
    order_ids = [int(r.id) for r in rows]
    overdue = await _overdue_tna_by_order(db, tenant_id=tenant_id, order_ids=order_ids, today=today)
    production = (
        await _latest_fresh_production(db, tenant_id=tenant_id, order_ids=order_ids, today=today)
        if use_forecast
        else {}
    )
    items = [_item(r, overdue.get(int(r.id), []), today, production.get(int(r.id))) for r in rows]
    items.sort(key=lambda it: (-it.score, it.delivery_date or date.max, it.order_id))
    return OrderRiskListOut(
        enabled=True,
        generated_at=_utc_now(),
        today=today,
        items=items[:limit],
    )


async def build_order_risk_detail(
    db: AsyncSession, *, tenant_id: int, order_id: int, use_forecast: bool = False
) -> OrderRiskDetailOut | None:
    """Returns None when the order is not in this tenant (caller answers 404)."""
    exists = (
        await db.execute(select(Order.id).where(Order.tenant_id == tenant_id, Order.id == order_id))
    ).first()
    if exists is None:
        return None
    today = await tenant_today(db, tenant_id)
    row = (await db.execute(_open_order_select(tenant_id).where(Order.id == order_id))).first()
    if row is None:
        return OrderRiskDetailOut(enabled=True, generated_at=_utc_now(), item=None, reason="ORDER_CLOSED")
    overdue = await _overdue_tna_by_order(db, tenant_id=tenant_id, order_ids=[order_id], today=today)
    production = (
        await _latest_fresh_production(db, tenant_id=tenant_id, order_ids=[order_id], today=today)
        if use_forecast
        else {}
    )
    return OrderRiskDetailOut(
        enabled=True,
        generated_at=_utc_now(),
        item=_item(row, overdue.get(order_id, []), today, production.get(order_id)),
    )


async def build_tna_heatmap(db: AsyncSession, *, tenant_id: int, weeks: int) -> TnaHeatmapOut:
    """Open TNA milestones on open orders: an Overdue column (planned before today), then one column per week.

    Weeks start on Monday of the current week. The database groups by phase and planned date (one row per
    distinct pair, not per milestone); the week bucketing happens here.
    """
    today = await tenant_today(db, tenant_id)
    monday = date.fromordinal(today.toordinal() - today.weekday())
    window_end = date.fromordinal(monday.toordinal() + 7 * weeks)
    rows = (
        await db.execute(
            select(
                OrderFollowupAction.phase,
                OrderFollowupAction.planned_date,
                func.count().label("n"),
            )
            .select_from(OrderFollowupAction)
            .join(Order, and_(Order.id == OrderFollowupAction.order_id, Order.tenant_id == tenant_id))
            .where(
                OrderFollowupAction.tenant_id == tenant_id,
                OrderFollowupAction.is_active.is_(True),
                OrderFollowupAction.planned_date.isnot(None),
                OrderFollowupAction.planned_date < window_end,
                OrderFollowupAction.status.notin_(_TNA_CLOSED),
                Order.status.notin_(_ORDER_EXCLUDED_STATUS),
                Order.pipeline_status.notin_(_PIPELINE_DONE),
            )
            .group_by(OrderFollowupAction.phase, OrderFollowupAction.planned_date)
        )
    ).all()

    columns = [HeatmapColumnOut(key="overdue", label="Overdue")]
    for i in range(weeks):
        start = date.fromordinal(monday.toordinal() + 7 * i)
        end = date.fromordinal(start.toordinal() + 6)
        columns.append(
            HeatmapColumnOut(key=start.isoformat(), label=start.strftime("%d %b"), start=start, end=end)
        )

    by_phase: dict[str, list[int]] = {}
    for phase, planned, count in rows:
        label = (phase or "").strip().upper() or UNASSIGNED_PHASE
        counts = by_phase.setdefault(label, [0] * (weeks + 1))
        if planned < today:
            counts[0] += int(count)
        else:
            index = (planned.toordinal() - monday.toordinal()) // 7
            if 0 <= index < weeks:
                counts[index + 1] += int(count)

    ordered = sorted(by_phase.items(), key=lambda kv: (-sum(kv[1]), kv[0]))
    truncated = len(ordered) > MAX_HEATMAP_ROWS
    out_rows = [
        HeatmapRowOut(phase=phase, counts=counts, total=sum(counts))
        for phase, counts in ordered[:MAX_HEATMAP_ROWS]
    ]
    return TnaHeatmapOut(
        enabled=True,
        generated_at=_utc_now(),
        today=today,
        columns=columns,
        rows=out_rows,
        truncated=truncated,
    )

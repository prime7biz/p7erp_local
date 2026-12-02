"""P1-4 completion and shipment delay forecast (read-only; flag completion_forecast_v1, default OFF).

Per line-style plan row (`sewing_line_style_configs`):
    remaining = max(0, planned_qty - completed_qty)
    rate      = EWMA of daily good output over the last completed days (`hourly_production_entries`)
    end       = the n-th working day (factory calendar) from the later of tomorrow and the row's start date,
                where n = ceil(remaining / rate). Bounded by CALENDAR_HORIZON_DAYS.
Per order: the latest end date across its open plan rows, compared with
`Order.delivery_date` minus a shipment buffer (default 3 days) -> `delay_days`.

Honest limits: no rate with fewer than 3 data days (INSUFFICIENT_DATA, no date). No SMV / shift-minute
fallback. Closed rows (reservation COMPLETED or actual end set) are CLOSED and never forecast.
Writes nothing. No money. Pure arithmetic lives in `completion_forecast_math.py`.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Order, Tenant
from app.models.production import HourlyProductionEntry, SewingLineStyleConfig
from app.modules.mfg_intelligence.calendar_helpers import CalendarContext, load_calendar
from app.modules.production import completion_forecast_math as fm

# Plan rows that take part in the forecast (cancelled and draft rows are ignored).
EXCLUDED_RESERVATION_STATUSES = ("CANCELLED", "DRAFT")
CANCELLED_LINE_STATUSES = ("cancelled", "canceled")
CLOSED_RESERVATION_STATUSES = ("COMPLETED",)
# Hard bound on the calendar walk (days). Also the upper limit for "beyond horizon".
CALENDAR_HORIZON_DAYS = 400
MAX_LINE_ROWS = 200
MAX_DB_INT = 2_147_483_647


@dataclass(frozen=True)
class _Series:
    """Good output per production day, oldest first (completed days only, today excluded)."""

    days: list[date]
    qty: list[float]


def working_day_end(start: date, n: int, cal: CalendarContext) -> date | None:
    """The n-th working day on or after `start` (start counts as day 1 when it is a working day).

    Walks at most CALENDAR_HORIZON_DAYS calendar days, so a 7-day weekend or a tiny rate cannot stall the
    server. Returns None when the horizon is not long enough.
    """
    if n <= 0:
        return start
    cur = start
    count = 0
    for _ in range(CALENDAR_HORIZON_DAYS):
        if cal.is_working(cur):
            count += 1
            if count == n:
                return cur
        cur += timedelta(days=1)
    return None


async def load_daily_output(
    db: AsyncSession,
    tenant_id: int,
    config_ids: list[int],
    *,
    as_of: date,
    window_days: int = fm.DEFAULT_WINDOW_DAYS,
) -> dict[int, _Series]:
    """One grouped query for all plan rows: good_qty summed per plan row and production date.

    Window = the `window_days` calendar days that END yesterday. Today is excluded because its output is
    still being entered, which would understate the rate.
    """
    if not config_ids:
        return {}
    last_day = as_of - timedelta(days=1)
    first_day = last_day - timedelta(days=window_days - 1)
    rows = (
        await db.execute(
            select(
                HourlyProductionEntry.line_style_config_id,
                HourlyProductionEntry.production_date,
                func.sum(HourlyProductionEntry.good_qty),
            )
            .where(
                HourlyProductionEntry.tenant_id == tenant_id,
                HourlyProductionEntry.line_style_config_id.in_(config_ids),
                HourlyProductionEntry.production_date >= first_day,
                HourlyProductionEntry.production_date <= last_day,
            )
            .group_by(HourlyProductionEntry.line_style_config_id, HourlyProductionEntry.production_date)
            .order_by(HourlyProductionEntry.line_style_config_id, HourlyProductionEntry.production_date)
        )
    ).all()
    days_by_cfg: dict[int, list[date]] = defaultdict(list)
    qty_by_cfg: dict[int, list[float]] = defaultdict(list)
    for cfg_id, production_day, qty in rows:
        days_by_cfg[int(cfg_id)].append(production_day)
        qty_by_cfg[int(cfg_id)].append(float(qty or 0))
    return {cfg_id: _Series(days=days_by_cfg[cfg_id], qty=qty_by_cfg[cfg_id]) for cfg_id in days_by_cfg}


def forecast_line(
    cfg: SewingLineStyleConfig,
    series: _Series | None,
    *,
    as_of: date,
    cal: CalendarContext,
) -> dict[str, Any]:
    """Forecast for one plan row. Pure once the series and calendar are loaded."""
    planned = float(cfg.planned_qty or 0)
    completed = float(cfg.completed_qty or 0)
    remaining = max(0.0, planned - completed)
    values = series.qty if series else []
    data_days = len(values)
    out: dict[str, Any] = {
        "line_style_config_id": int(cfg.id),
        "order_id": int(cfg.order_id) if cfg.order_id else None,
        "line_id": int(cfg.line_id),
        "planned_qty": round(planned, 3),
        "completed_qty": round(completed, 3),
        "remaining_qty": round(remaining, 3),
        "data_days": data_days,
        "daily_rate": None,
        "working_days_needed": None,
        "forecast_end_date": None,
        "planned_end_date": cfg.planned_end_date.isoformat() if cfg.planned_end_date else None,
        "delay_vs_plan_days": None,
        "confidence": fm.confidence_for_data_days(data_days),
        "status": None,
        "reason": None,
    }
    if (cfg.reservation_status or "") in CLOSED_RESERVATION_STATUSES or cfg.actual_end_date is not None:
        out["status"] = fm.STATUS_CLOSED
        out["confidence"] = "HIGH"
        return out
    if planned > 0 and remaining <= 0:
        out["status"] = fm.STATUS_COMPLETE
        out["confidence"] = "HIGH"
        return out
    rate = fm.daily_rate(values)
    if rate is None:
        out["status"] = fm.STATUS_INSUFFICIENT
        out["reason"] = "FEWER_THAN_3_PRODUCTION_DAYS" if data_days < fm.MIN_DATA_DAYS else "NON_POSITIVE_RATE"
        out["confidence"] = "LOW"
        return out
    days = fm.working_days_needed(remaining, rate)
    if days is None:  # unreachable with a positive rate, kept as a guard
        out["status"] = fm.STATUS_INSUFFICIENT
        out["reason"] = "NO_RATE"
        return out
    # Count from tomorrow (today's output is not in the series yet) or from the row's own start date.
    start = as_of + timedelta(days=1)
    if cfg.start_date and cfg.start_date > start:
        start = cfg.start_date
    out["daily_rate"] = round(rate, 2)
    out["working_days_needed"] = days
    end = working_day_end(start, days, cal)
    if end is None:
        out["status"] = fm.STATUS_BEYOND_HORIZON
        out["reason"] = "BEYOND_CALENDAR_HORIZON"
        out["confidence"] = "LOW"
        return out
    out["forecast_end_date"] = end.isoformat()
    if cfg.planned_end_date:
        out["delay_vs_plan_days"] = fm.delay_days(end, cfg.planned_end_date)
    out["status"] = "FORECAST"
    return out


async def _calendar(db: AsyncSession, tenant_id: int, as_of: date) -> CalendarContext:
    return await load_calendar(db, tenant_id, as_of, as_of + timedelta(days=CALENDAR_HORIZON_DAYS))


async def forecast_lines(
    db: AsyncSession,
    tenant_id: int,
    configs: list[SewingLineStyleConfig],
    *,
    as_of: date,
) -> list[dict[str, Any]]:
    """Forecast every plan row in `configs` with one output query and one calendar query."""
    if not configs:
        return []
    cal = await _calendar(db, tenant_id, as_of)
    series = await load_daily_output(db, tenant_id, [int(c.id) for c in configs], as_of=as_of)
    return [forecast_line(c, series.get(int(c.id)), as_of=as_of, cal=cal) for c in configs]


def _is_open(cfg: SewingLineStyleConfig) -> bool:
    if (cfg.status or "").strip().lower() in CANCELLED_LINE_STATUSES:
        return False
    return (cfg.reservation_status or "") not in EXCLUDED_RESERVATION_STATUSES


async def list_line_plan_forecasts(
    db: AsyncSession,
    tenant_id: int,
    *,
    as_of: date,
    line_status: str,
) -> dict[str, Any]:
    """Plan rows with the given line status (e.g. in_progress), bounded to MAX_LINE_ROWS."""
    stmt = (
        select(SewingLineStyleConfig)
        .where(
            SewingLineStyleConfig.tenant_id == tenant_id,
            SewingLineStyleConfig.status == line_status,
            SewingLineStyleConfig.reservation_status.notin_(EXCLUDED_RESERVATION_STATUSES),
        )
        .order_by(SewingLineStyleConfig.start_date, SewingLineStyleConfig.id)
        .limit(MAX_LINE_ROWS)
    )
    configs = [c for c in (await db.execute(stmt)).scalars().all() if _is_open(c)]
    items = await forecast_lines(db, tenant_id, configs, as_of=as_of)
    return {
        "model_version": fm.MODEL_VERSION,
        "as_of": as_of.isoformat(),
        "truncated": len(configs) >= MAX_LINE_ROWS,
        "items": items,
    }


async def forecast_order(
    db: AsyncSession,
    tenant: Tenant,
    order_id: int,
    *,
    as_of: date,
    buffer_days: int = fm.DEFAULT_SHIPMENT_BUFFER_DAYS,
) -> dict[str, Any] | None:
    """Order forecast. None when the order is not in this tenant (same answer as 'not found')."""
    order = (
        await db.execute(select(Order).where(Order.tenant_id == tenant.id, Order.id == order_id))
    ).scalar_one_or_none()
    if order is None:
        return None
    stmt = (
        select(SewingLineStyleConfig)
        .where(
            SewingLineStyleConfig.tenant_id == tenant.id,
            SewingLineStyleConfig.order_id == order.id,
        )
        .order_by(SewingLineStyleConfig.id)
        .limit(MAX_LINE_ROWS)
    )
    configs = [c for c in (await db.execute(stmt)).scalars().all() if _is_open(c)]
    lines = await forecast_lines(db, tenant.id, configs, as_of=as_of)
    target = fm.shipment_target(order.delivery_date, buffer_days)
    # Closed and complete rows do not hold the order back; only rows still to finish count.
    open_lines = [ln for ln in lines if ln["status"] not in (fm.STATUS_COMPLETE, fm.STATUS_CLOSED)]
    end: date | None = None
    if open_lines and all(ln["forecast_end_date"] for ln in open_lines):
        end = max(date.fromisoformat(ln["forecast_end_date"]) for ln in open_lines)

    if not lines:
        status = fm.STATUS_NO_PLAN
    elif not open_lines:
        status = fm.STATUS_COMPLETE
    elif end is None:
        status = (
            fm.STATUS_INSUFFICIENT
            if any(ln["status"] == fm.STATUS_INSUFFICIENT for ln in open_lines)
            else fm.STATUS_BEYOND_HORIZON
        )
    elif target is None:
        status = fm.STATUS_NO_DELIVERY
    elif end > target:
        status = fm.STATUS_LATE
    else:
        status = fm.STATUS_ON_TRACK

    return {
        "model_version": fm.MODEL_VERSION,
        "as_of": as_of.isoformat(),
        "order_id": int(order.id),
        "delivery_date": order.delivery_date.isoformat() if order.delivery_date else None,
        "shipment_buffer_days": buffer_days,
        "shipment_target_date": target.isoformat() if target else None,
        "forecast_end_date": end.isoformat() if end else None,
        "delay_days": fm.delay_days(end, target) if (end and target) else None,
        "status": status,
        "lines": lines,
    }

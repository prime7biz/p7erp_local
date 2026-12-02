"""P1-4 completion forecast: pure arithmetic (no database, no money).

Rate = exponentially weighted moving average (EWMA) of daily good output for one line-style plan row.
Working days needed = ceil(remaining / rate). A date is produced only when there is enough real output
history; otherwise the answer is INSUFFICIENT_DATA and no date is invented (no SMV / 480-minute fallback).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date, timedelta

MODEL_VERSION = "ewma_v1"
DEFAULT_ALPHA = 0.3
# Blueprint 6: the rate uses the last 14 calendar days of completed production days.
DEFAULT_WINDOW_DAYS = 14
# Fewer production-day data points than this: no rate, no date.
MIN_DATA_DAYS = 3
# Confidence bands on the number of production-day data points.
LOW_CONFIDENCE_DAYS = 5
HIGH_CONFIDENCE_DAYS = 14
# Shipment buffer (calendar days) before the delivery date. Tenant-configurable later; default 3.
DEFAULT_SHIPMENT_BUFFER_DAYS = 3
MAX_SHIPMENT_BUFFER_DAYS = 60

STATUS_COMPLETE = "COMPLETE"
STATUS_ON_TRACK = "ON_TRACK"
STATUS_LATE = "LATE"
STATUS_INSUFFICIENT = "INSUFFICIENT_DATA"
STATUS_NO_PLAN = "NO_PLAN"
STATUS_NO_DELIVERY = "NO_DELIVERY_DATE"
# A plan row already closed in the ERP (reservation COMPLETED or actual end date set): never forecast it.
STATUS_CLOSED = "CLOSED"
# The remaining quantity needs more working days than the calendar horizon allows: no date.
STATUS_BEYOND_HORIZON = "BEYOND_HORIZON"

# Rounding guard so 10.0000000001 working days does not become 11.
_CEIL_GUARD_DECIMALS = 9


def ewma(values: Sequence[float], alpha: float = DEFAULT_ALPHA) -> float | None:
    """EWMA of values given oldest first. The first value seeds the average. None when there are no values."""
    if not values:
        return None
    if not (0 < alpha <= 1):
        raise ValueError("alpha must be in (0, 1]")
    smoothed = float(values[0])
    for value in values[1:]:
        smoothed = alpha * float(value) + (1 - alpha) * smoothed
    return smoothed


def daily_rate(values: Sequence[float], alpha: float = DEFAULT_ALPHA) -> float | None:
    """Good pieces per production day from the EWMA. None with fewer than MIN_DATA_DAYS points or a non-positive rate."""
    if len(values) < MIN_DATA_DAYS:
        return None
    rate = ewma(values, alpha)
    if rate is None or not math.isfinite(rate) or rate <= 0:
        return None
    return rate


def confidence_for_data_days(data_days: int) -> str:
    if data_days < LOW_CONFIDENCE_DAYS:
        return "LOW"
    if data_days < HIGH_CONFIDENCE_DAYS:
        return "MEDIUM"
    return "HIGH"


def working_days_needed(remaining: float, rate: float | None) -> int | None:
    """Production days to finish `remaining` pieces at `rate` per day. None when the rate is unknown."""
    if remaining <= 0:
        return 0
    if rate is None or rate <= 0:
        return None
    return math.ceil(round(remaining / rate, _CEIL_GUARD_DECIMALS))


def delay_days(end: date, target: date) -> int:
    """Calendar days the forecast end is after the target (0 when on time)."""
    return max(0, (end - target).days)


def shipment_target(delivery_date: date | None, buffer_days: int) -> date | None:
    """Delivery (ex-factory) date minus the shipment buffer. None when there is no delivery date."""
    if delivery_date is None:
        return None
    return delivery_date - timedelta(days=buffer_days)

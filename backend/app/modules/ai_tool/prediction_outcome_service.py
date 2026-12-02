"""Wave 2: backfill ``record_outcome`` for open MFG delivery predictions.

Compares logged forecasts to order completion / shipment dates. Flag
``ai_prediction_log_v1`` fail-closed. Bounded per tenant.
"""

from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.tenant_feature_keys import is_ai_prediction_log_v1_enabled
from app.models import Order
from app.models.ai_tool import AiPredictionLog
from app.modules.ai_tool.prediction_log import (
    CAPABILITY_MFG_DELIVERY,
    ENTITY_ORDER,
    record_outcome,
)

logger = logging.getLogger(__name__)

_DONE = frozenset({"SHIPPED", "PAYMENT_RECEIVED", "COMPLETED", "DELIVERED", "CLOSED"})
_MAX_OPEN = 200


def _as_date(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, str) and len(value) >= 10:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def _actual_for_order(order: Order) -> date | None:
    """Prefer completed_at, else delivery_date when the pipeline is terminal."""
    if str(order.pipeline_status or "").upper() not in _DONE:
        return None
    if order.completed_at is not None:
        return _as_date(order.completed_at)
    return _as_date(order.delivery_date)


async def backfill_mfg_delivery_outcomes(
    db: AsyncSession,
    *,
    tenant_id: int,
    feature_flags: Any,
    as_of: date | None = None,
) -> dict[str, Any]:
    """Attach outcomes to open MFG delivery predictions when the order is finished."""
    del as_of  # reserved for future horizon filters
    if not is_ai_prediction_log_v1_enabled(feature_flags):
        return {"tenant_id": tenant_id, "skipped": True, "reason": "flag_off", "updated": 0}

    rows = list(
        (
            await db.execute(
                select(AiPredictionLog)
                .where(
                    AiPredictionLog.tenant_id == tenant_id,
                    AiPredictionLog.capability == CAPABILITY_MFG_DELIVERY,
                    AiPredictionLog.entity_type == ENTITY_ORDER,
                    AiPredictionLog.outcome_at.is_(None),
                )
                .order_by(AiPredictionLog.prediction_date.asc(), AiPredictionLog.id.asc())
                .limit(_MAX_OPEN)
            )
        ).scalars().all()
    )
    if not rows:
        return {"tenant_id": tenant_id, "skipped": False, "updated": 0, "open": 0}

    order_ids = sorted({int(r.entity_id) for r in rows})
    orders = {
        o.id: o
        for o in (
            await db.execute(select(Order).where(Order.tenant_id == tenant_id, Order.id.in_(order_ids)))
        ).scalars().all()
    }

    updated = 0
    for row in rows:
        order = orders.get(int(row.entity_id))
        if order is None:
            continue
        actual = _actual_for_order(order)
        if actual is None:
            continue
        pred = row.prediction_json if isinstance(row.prediction_json, dict) else {}
        target = _as_date(pred.get("target_date"))
        on_time = bool(target is not None and actual <= target)
        written = await record_outcome(
            db,
            tenant_id=tenant_id,
            capability=CAPABILITY_MFG_DELIVERY,
            entity_type=ENTITY_ORDER,
            entity_id=int(row.entity_id),
            outcome={"actual_date": actual, "on_time": on_time},
            feature_flags=feature_flags,
        )
        if written is not None:
            updated += 1
    return {"tenant_id": tenant_id, "skipped": False, "updated": updated, "open": len(rows)}

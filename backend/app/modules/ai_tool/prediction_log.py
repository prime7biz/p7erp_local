"""P1-1: generic prediction-outcome log (accuracy measurement).

MFG Phase 4 snapshots remain authoritative for calibration. This log is a
cross-capability mirror written from the predictive daily job only.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.tenant_feature_keys import is_ai_prediction_log_v1_enabled
from app.models.ai_tool import AiPredictionLog

logger = logging.getLogger(__name__)

CAPABILITY_MFG_DELIVERY = "mfg_delivery_forecast"
CAPABILITY_COMPLETION_FORECAST = "completion_forecast"
ENTITY_ORDER = "order"

# Frozen allowlist — ids/dates/band/probabilities/sources only (no names/PII).
PREDICTION_JSON_KEYS = frozenset(
    {
        "order_id",
        "band",
        "p50_date",
        "p80_date",
        "p90_date",
        "target_date",
        "on_time_probability",
        "efficiency_source",
        "lateness_source",
        "confidence",
        "reason_codes",
        "inputs_hash",
        "model_version",
        # P1-4 EWMA completion forecast (mapped onto p50/target for MAE reuse)
        "forecast_end_date",
        "shipment_target_date",
        "delay_days",
        "status",
        # Enterprise AI Phase 3 statistical forecast (scalars only)
        "stat_method",
        "stat_horizon_days",
        "stat_points",
        "stat_next_value",
        "stat_total_value",
    }
)
OUTCOME_JSON_KEYS = frozenset({"actual_date", "on_time"})


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def sanitize_prediction_json(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Keep only allowlisted keys; coerce dates to ISO strings."""
    out: dict[str, Any] = {}
    if not isinstance(raw, dict):
        return out
    for key, val in raw.items():
        if key not in PREDICTION_JSON_KEYS:
            continue
        if isinstance(val, date):
            out[key] = val.isoformat()
        elif key == "reason_codes" and isinstance(val, list):
            out[key] = [str(x)[:64] for x in val[:40]]
        elif key == "on_time_probability" and val is not None:
            try:
                out[key] = float(val)
            except (TypeError, ValueError):
                continue
        elif val is None or isinstance(val, (str, int, float, bool)):
            out[key] = val
    return out


def sanitize_outcome_json(raw: dict[str, Any] | None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if not isinstance(raw, dict):
        return out
    for key, val in raw.items():
        if key not in OUTCOME_JSON_KEYS:
            continue
        if isinstance(val, date):
            out[key] = val.isoformat()
        elif val is None or isinstance(val, (str, int, float, bool)):
            out[key] = val
    return out


async def record_prediction(
    db: AsyncSession,
    *,
    tenant_id: int,
    capability: str,
    entity_type: str,
    entity_id: int,
    prediction_date: date,
    model_version: str,
    prediction: dict[str, Any],
    horizon_date: date | None = None,
    feature_flags: Any = None,
) -> AiPredictionLog | None:
    """Upsert one row per tenant+capability+entity+calendar day. No-op when flag off.

    ``feature_flags=None`` is treated as off (fail-closed). Callers must pass the
    tenant's flags explicitly when the feature may be enabled.
    """
    if not is_ai_prediction_log_v1_enabled(feature_flags):
        return None
    payload = sanitize_prediction_json(prediction)
    if "model_version" not in payload:
        payload["model_version"] = model_version
    now = _utcnow()
    stmt = pg_insert(AiPredictionLog).values(
        tenant_id=tenant_id,
        capability=capability[:64],
        entity_type=entity_type[:32],
        entity_id=int(entity_id),
        predicted_at=now,
        prediction_date=prediction_date,
        horizon_date=horizon_date,
        model_version=model_version[:64],
        prediction_json=payload,
        outcome_json=None,
        outcome_at=None,
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["tenant_id", "capability", "entity_type", "entity_id", "prediction_date"],
        set_={
            "predicted_at": now,
            "horizon_date": horizon_date,
            "model_version": model_version[:64],
            "prediction_json": payload,
            # Do not clear an existing outcome on re-predict the same day.
        },
    ).returning(AiPredictionLog.id)
    row_id = (await db.execute(stmt)).scalar_one()
    row = await db.get(AiPredictionLog, row_id)
    if row is not None:
        # Conflict updates write in SQL; refresh so identity-map callers see new JSON.
        await db.refresh(row)
    return row


async def record_outcome(
    db: AsyncSession,
    *,
    tenant_id: int,
    capability: str,
    entity_type: str,
    entity_id: int,
    outcome: dict[str, Any],
    feature_flags: Any = None,
) -> AiPredictionLog | None:
    """Attach outcome to the latest open prediction for this entity/capability. No-op when flag off.

    ``feature_flags=None`` is treated as off (fail-closed), same as ``record_prediction``.
    """
    if not is_ai_prediction_log_v1_enabled(feature_flags):
        return None
    payload = sanitize_outcome_json(outcome)
    row = (
        await db.execute(
            select(AiPredictionLog)
            .where(
                AiPredictionLog.tenant_id == tenant_id,
                AiPredictionLog.capability == capability,
                AiPredictionLog.entity_type == entity_type,
                AiPredictionLog.entity_id == int(entity_id),
                AiPredictionLog.outcome_at.is_(None),
            )
            .order_by(AiPredictionLog.prediction_date.desc(), AiPredictionLog.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if row is None:
        return None
    row.outcome_json = payload
    row.outcome_at = _utcnow()
    await db.flush()
    return row


def _as_iso_date(value: Any) -> date | None:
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


def delivery_error_days(prediction: dict[str, Any] | None, outcome: dict[str, Any] | None) -> int | None:
    """Signed error in calendar days: actual − predicted (p50, else target). None when either date missing."""
    pred = prediction if isinstance(prediction, dict) else {}
    out = outcome if isinstance(outcome, dict) else {}
    predicted = _as_iso_date(pred.get("p50_date")) or _as_iso_date(pred.get("target_date"))
    actual = _as_iso_date(out.get("actual_date"))
    if predicted is None or actual is None:
        return None
    return (actual - predicted).days


def compute_delivery_mae(rows: list[AiPredictionLog]) -> dict[str, Any]:
    """MAE / on-time rate for MFG delivery forecast rows that already have outcomes."""
    errors: list[int] = []
    on_time_true = 0
    on_time_known = 0
    for row in rows:
        err = delivery_error_days(
            row.prediction_json if isinstance(row.prediction_json, dict) else None,
            row.outcome_json if isinstance(row.outcome_json, dict) else None,
        )
        if err is not None:
            errors.append(err)
        out = row.outcome_json if isinstance(row.outcome_json, dict) else {}
        if "on_time" in out:
            on_time_known += 1
            if out.get("on_time") is True:
                on_time_true += 1
    mae = round(sum(abs(e) for e in errors) / len(errors), 2) if errors else None
    on_time_pct = round((on_time_true / on_time_known) * 100.0, 2) if on_time_known else None
    return {
        "mae_days": mae,
        "error_sample_count": len(errors),
        "on_time_pct": on_time_pct,
        "on_time_sample_count": on_time_known,
        "mean_error_days": round(sum(errors) / len(errors), 2) if errors else None,
    }


async def accuracy_summary(
    db: AsyncSession,
    *,
    tenant_id: int,
    capability: str | None = None,
    since: date | None = None,
) -> dict[str, Any]:
    """Tenant-scoped counts plus MFG delivery MAE when dated outcomes exist."""
    stmt = select(
        func.count(AiPredictionLog.id),
        func.count(AiPredictionLog.outcome_at),
    ).where(AiPredictionLog.tenant_id == tenant_id)
    if capability:
        stmt = stmt.where(AiPredictionLog.capability == capability)
    if since is not None:
        stmt = stmt.where(AiPredictionLog.prediction_date >= since)
    total, with_outcome = (await db.execute(stmt)).one()
    total_i = int(total or 0)
    with_i = int(with_outcome or 0)
    pct = round((with_i / total_i) * 100.0, 2) if total_i else None

    mae_block: dict[str, Any] = {
        "mae_days": None,
        "error_sample_count": 0,
        "on_time_pct": None,
        "on_time_sample_count": 0,
        "mean_error_days": None,
    }
    want_mae = capability in (None, CAPABILITY_MFG_DELIVERY, CAPABILITY_COMPLETION_FORECAST)
    if want_mae and with_i > 0:
        mae_cap = capability if capability in (CAPABILITY_MFG_DELIVERY, CAPABILITY_COMPLETION_FORECAST) else CAPABILITY_MFG_DELIVERY
        mae_stmt = select(AiPredictionLog).where(
            AiPredictionLog.tenant_id == tenant_id,
            AiPredictionLog.capability == mae_cap,
            AiPredictionLog.outcome_at.is_not(None),
        )
        if since is not None:
            mae_stmt = mae_stmt.where(AiPredictionLog.prediction_date >= since)
        mae_stmt = mae_stmt.order_by(AiPredictionLog.outcome_at.desc(), AiPredictionLog.id.desc()).limit(500)
        mae_rows = list((await db.execute(mae_stmt)).scalars().all())
        mae_block = compute_delivery_mae(mae_rows)

    note = (
        "Outcomes backfilled daily for mfg_delivery_forecast when orders reach SHIPPED/COMPLETED. "
        "completion_forecast rows mirror EWMA end dates (p50) vs shipment target. "
        "MAE uses |actual − p50| days (target_date if p50 missing), capped at 500 scored rows."
    )
    if mae_block.get("mae_days") is None:
        note += " MAE appears once dated outcomes exist."

    return {
        "capability": capability,
        "since": since.isoformat() if since else None,
        "prediction_count": total_i,
        "outcome_count": with_i,
        "pct_with_outcomes": pct,
        "enough_outcomes": with_i >= 20,
        "mae_days": mae_block.get("mae_days"),
        "mean_error_days": mae_block.get("mean_error_days"),
        "error_sample_count": mae_block.get("error_sample_count"),
        "on_time_pct": mae_block.get("on_time_pct"),
        "on_time_sample_count": mae_block.get("on_time_sample_count"),
        "metric_note": note,
    }


async def mirror_mfg_delivery_forecasts(
    db: AsyncSession,
    *,
    tenant_id: int,
    forecasts: list[dict[str, Any]],
    today: date,
    model_version: str,
    feature_flags: Any,
) -> int:
    """Best-effort mirror from predictive daily upsert_snapshots. Nested savepoint only."""
    if not is_ai_prediction_log_v1_enabled(feature_flags):
        return 0
    written = 0
    for f in forecasts:
        try:
            oid = int(f["order_id"])
        except (KeyError, TypeError, ValueError):
            continue
        try:
            async with db.begin_nested():
                await record_prediction(
                    db,
                    tenant_id=tenant_id,
                    capability=CAPABILITY_MFG_DELIVERY,
                    entity_type=ENTITY_ORDER,
                    entity_id=oid,
                    prediction_date=today,
                    model_version=model_version,
                    prediction={
                        "order_id": oid,
                        "band": f.get("band"),
                        "p50_date": f.get("p50_date"),
                        "p80_date": f.get("p80_date"),
                        "p90_date": f.get("p90_date"),
                        "target_date": f.get("target_date"),
                        "on_time_probability": f.get("on_time_probability"),
                        "efficiency_source": f.get("efficiency_source"),
                        "lateness_source": f.get("lateness_source"),
                        "confidence": f.get("confidence"),
                        "reason_codes": f.get("reason_codes"),
                        "inputs_hash": f.get("inputs_hash"),
                        "model_version": model_version,
                    },
                    horizon_date=f.get("target_date") if isinstance(f.get("target_date"), date) else None,
                    feature_flags=feature_flags,
                )
            written += 1
        except Exception:
            logger.exception(
                "ai_prediction_log_mirror_failed tenant=%s order_id=%s",
                tenant_id,
                f.get("order_id"),
            )
    return written


async def mirror_completion_order_forecasts(
    db: AsyncSession,
    *,
    tenant_id: int,
    forecasts: list[dict[str, Any]],
    today: date,
    model_version: str,
    feature_flags: Any,
) -> int:
    """Best-effort mirror of P1-4 EWMA order forecasts into ai_prediction_log.

    Maps ``forecast_end_date`` → ``p50_date`` and ``shipment_target_date`` → ``target_date``
    so existing MAE helpers work unchanged. Nested savepoint per order.
    """
    if not is_ai_prediction_log_v1_enabled(feature_flags):
        return 0
    written = 0
    for f in forecasts:
        try:
            oid = int(f["order_id"])
        except (KeyError, TypeError, ValueError):
            continue
        end = f.get("forecast_end_date")
        target = f.get("shipment_target_date")
        try:
            async with db.begin_nested():
                await record_prediction(
                    db,
                    tenant_id=tenant_id,
                    capability=CAPABILITY_COMPLETION_FORECAST,
                    entity_type=ENTITY_ORDER,
                    entity_id=oid,
                    prediction_date=today,
                    model_version=model_version,
                    prediction={
                        "order_id": oid,
                        "p50_date": end,
                        "target_date": target,
                        "forecast_end_date": end,
                        "shipment_target_date": target,
                        "delay_days": f.get("delay_days"),
                        "status": f.get("status"),
                        "confidence": f.get("confidence"),
                        "model_version": model_version,
                    },
                    horizon_date=target if isinstance(target, date) else _as_iso_date(target),
                    feature_flags=feature_flags,
                )
            written += 1
        except Exception:
            logger.exception(
                "ai_prediction_log_completion_mirror_failed tenant=%s order_id=%s",
                tenant_id,
                f.get("order_id"),
            )
    return written

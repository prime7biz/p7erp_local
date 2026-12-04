"""Enterprise AI Phase 3: statistical forecast job (StatsForecast, optional dependency).

For every active tenant with ``ai_predictive_forecast_v1`` strictly true, forecast a daily series and write
one row to ``ai_prediction_log`` through ``prediction_log.record_prediction`` (which also needs
``ai_prediction_log_v1``; if that is off nothing is written).

Series: daily AI token usage from ``ai_usage_log`` (capability ``ai_token_usage_forecast``). The series
loader is a plug-in (``series_loader``) so a cash or output series can be added later without changing the
job. If ``statsforecast`` / ``pandas`` are not installed the job logs once and skips (fail closed).

Call path (no beat entry yet):
    docker compose exec worker celery -A app.common.celery_app.celery_app call ai.statsforecast_daily
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Any, Awaitable, Callable

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.tenant_feature_keys import is_ai_predictive_forecast_v1_enabled

logger = logging.getLogger(__name__)

CAPABILITY = "ai_token_usage_forecast"
MODEL_VERSION = "statsforecast-autoets-v1"
MIN_POINTS = 14
HORIZON_DAYS = 7
HISTORY_DAYS = 90

SeriesLoader = Callable[[AsyncSession, int, date], Awaitable[list[float]]]


def statsforecast_available() -> bool:
    try:
        import pandas  # noqa: F401
        import statsforecast  # noqa: F401
    except Exception:  # noqa: BLE001
        return False
    return True


async def load_daily_token_series(db: AsyncSession, tenant_id: int, today: date) -> list[float]:
    """Dense daily token totals for the last HISTORY_DAYS days (zero-filled)."""
    from app.models import AiUsageLog

    start = datetime.combine(today - timedelta(days=HISTORY_DAYS - 1), datetime.min.time())
    day = func.date(AiUsageLog.created_at)
    rows = (
        await db.execute(
            select(day, func.coalesce(func.sum(AiUsageLog.total_tokens), 0))
            .where(AiUsageLog.tenant_id == tenant_id, AiUsageLog.created_at >= start)
            .group_by(day)
        )
    ).all()
    by_day = {r[0]: float(r[1] or 0) for r in rows}
    return [by_day.get(today - timedelta(days=HISTORY_DAYS - 1 - i), 0.0) for i in range(HISTORY_DAYS)]


def forecast_series(values: list[float], horizon: int = HORIZON_DAYS) -> list[float] | None:
    """AutoETS forecast, or None when the library is missing or the series is too short."""
    if len(values) < MIN_POINTS:
        return None
    try:
        import pandas as pd
        from statsforecast import StatsForecast
        from statsforecast.models import AutoETS
    except Exception:  # noqa: BLE001 - lazy, optional dependency
        logger.warning("statsforecast not installed; ai_statsforecast job skipped")
        return None
    df = pd.DataFrame(
        {"unique_id": "series", "ds": pd.date_range("2000-01-01", periods=len(values), freq="D"), "y": values}
    )
    sf = StatsForecast(models=[AutoETS(season_length=7)], freq="D")
    out = sf.forecast(df=df, h=horizon)
    col = [c for c in out.columns if c not in ("unique_id", "ds")][0]
    return [max(0.0, float(v)) for v in out[col].tolist()]


async def run_tenant(
    db: AsyncSession,
    tenant_id: int,
    flags: Any,
    *,
    today: date,
    series_loader: SeriesLoader = load_daily_token_series,
) -> dict[str, Any]:
    from app.modules.ai_tool.prediction_log import record_prediction

    series = await series_loader(db, tenant_id, today)
    forecast = forecast_series(series)
    if forecast is None:
        return {"tenant_id": tenant_id, "skipped": True, "reason": "no_forecast"}
    row = await record_prediction(
        db,
        tenant_id=tenant_id,
        capability=CAPABILITY,
        entity_type="tenant",
        entity_id=tenant_id,
        prediction_date=today,
        horizon_date=today + timedelta(days=len(forecast)),
        model_version=MODEL_VERSION,
        prediction={
            "status": "OK",
            "stat_method": "AutoETS",
            "stat_horizon_days": len(forecast),
            "stat_points": len(series),
            "stat_next_value": round(forecast[0], 2),
            "stat_total_value": round(sum(forecast), 2),
        },
        feature_flags=flags,
    )
    return {"tenant_id": tenant_id, "written": row is not None}


async def run_all_tenants(db: AsyncSession, *, today: date | None = None, series_loader: SeriesLoader = load_daily_token_series) -> dict[str, Any]:
    from app.common.rls import bind_session_tenant
    from app.database import safe_async_session_rollback
    from app.workers.tenant_rows import active_tenant_rows

    day = today or date.today()
    results: list[dict[str, Any]] = []
    for tenant_id, flags in await active_tenant_rows(db):
        if not is_ai_predictive_forecast_v1_enabled(flags):
            continue
        try:
            await bind_session_tenant(db, tenant_id)
            res = await run_tenant(db, tenant_id, flags, today=day, series_loader=series_loader)
            await db.commit()
            results.append(res)
        except Exception:
            logger.exception("ai_statsforecast failed tenant=%s", tenant_id)
            await safe_async_session_rollback(db)
            results.append({"tenant_id": tenant_id, "error": True})
    return {"tenants": len(results), "results": results}


async def _run() -> dict[str, Any]:
    from app.database import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        return await run_all_tenants(db)


try:  # Celery wiring must never break imports.
    from app.common.celery_app import celery_app
    from app.workers.async_runner import run_async

    @celery_app.task(name="ai.statsforecast_daily")
    def ai_statsforecast_daily() -> dict[str, Any]:
        return run_async(_run())
except Exception:  # noqa: BLE001  # pragma: no cover
    logger.warning("celery task ai.statsforecast_daily not registered")

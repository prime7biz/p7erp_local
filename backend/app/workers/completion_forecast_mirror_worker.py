"""Celery: mirror P1-4 completion forecasts into ``ai_prediction_log``.

Task ``ai.completion_forecast_mirror_daily``. Runs only when both
``ai_prediction_log_v1`` and ``completion_forecast_v1`` are strictly true.
Read-only forecast math + prediction_log upsert; no ERP writes.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.celery_app import celery_app
from app.common.rls import bind_session_tenant
from app.common.tenant_feature_keys import (
    is_ai_prediction_log_v1_enabled,
    is_completion_forecast_v1_enabled,
)
from app.database import AsyncSessionLocal, safe_async_session_rollback
from app.models import Order, Tenant
from app.workers.async_runner import run_async
from app.workers.tenant_rows import active_tenant_rows

logger = logging.getLogger(__name__)
STATEMENT_TIMEOUT = "120s"
MAX_ORDERS = 100


def _flags_enabled(flags: Any) -> bool:
    return is_ai_prediction_log_v1_enabled(flags) and is_completion_forecast_v1_enabled(flags)


async def run_tenant(db: AsyncSession, tenant_id: int, flags: Any) -> dict[str, Any]:
    from app.common.business_date import today_local
    from app.modules.ai_tool.prediction_log import mirror_completion_order_forecasts
    from app.modules.mfg_intelligence.confirmed_demand import confirmed_status_clause
    from app.modules.production import completion_forecast_math as fm
    from app.modules.production.completion_forecast_service import forecast_order

    await bind_session_tenant(db, tenant_id)
    await db.execute(text(f"SET LOCAL statement_timeout = '{STATEMENT_TIMEOUT}'"))
    tenant = await db.get(Tenant, tenant_id)
    if not tenant:
        return {"tenant_id": tenant_id, "skipped": True, "reason": "missing"}

    as_of = today_local(tenant)
    orders = list(
        (
            await db.execute(
                select(Order)
                .where(Order.tenant_id == tenant_id, confirmed_status_clause())
                .order_by(Order.delivery_date.asc().nulls_last(), Order.id)
                .limit(MAX_ORDERS)
            )
        )
        .scalars()
        .all()
    )
    forecasts: list[dict[str, Any]] = []
    for order in orders:
        try:
            row = await forecast_order(db, tenant, int(order.id), as_of=as_of)
        except Exception:
            logger.exception(
                "completion_forecast_mirror_order_failed tenant=%s order_id=%s",
                tenant_id,
                order.id,
            )
            continue
        if not row:
            continue
        forecasts.append(row)

    written = await mirror_completion_order_forecasts(
        db,
        tenant_id=tenant_id,
        forecasts=forecasts,
        today=as_of,
        model_version=fm.MODEL_VERSION,
        feature_flags=flags or tenant.feature_flags,
    )
    return {
        "tenant_id": tenant_id,
        "orders": len(orders),
        "forecasts": len(forecasts),
        "written": written,
    }


async def run_all() -> dict[str, Any]:
    summary = {"tenants": 0, "written": 0, "skipped": 0, "errors": 0}
    async with AsyncSessionLocal() as db:
        rows = await active_tenant_rows(db)
    for tenant_id, flags in rows:
        summary["tenants"] += 1
        if not _flags_enabled(flags):
            summary["skipped"] += 1
            continue
        async with AsyncSessionLocal() as db:
            try:
                out = await run_tenant(db, tenant_id, flags)
                await db.commit()
                if out.get("skipped"):
                    summary["skipped"] += 1
                else:
                    summary["written"] += int(out.get("written") or 0)
            except Exception:
                summary["errors"] += 1
                logger.exception("completion_forecast_mirror_failed tenant=%s", tenant_id)
                await safe_async_session_rollback(db)
    return summary


@celery_app.task(name="ai.completion_forecast_mirror_daily")
def completion_forecast_mirror_daily() -> dict[str, Any]:
    return run_async(run_all())

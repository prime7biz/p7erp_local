"""Celery: backfill prediction outcomes ``ai.prediction_outcome_backfill_daily`` (Wave 2)."""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import text

from app.common.celery_app import celery_app
from app.common.rls import bind_session_tenant
from app.common.tenant_feature_keys import is_ai_prediction_log_v1_enabled
from app.database import AsyncSessionLocal, safe_async_session_rollback
from app.models import Tenant
from app.workers.async_runner import run_async
from app.workers.tenant_rows import active_tenant_rows

logger = logging.getLogger(__name__)
STATEMENT_TIMEOUT = "120s"


async def run_tenant(db, tenant_id: int, flags: Any) -> dict[str, Any]:
    from app.modules.ai_tool.prediction_outcome_service import backfill_mfg_delivery_outcomes

    await bind_session_tenant(db, tenant_id)
    await db.execute(text(f"SET LOCAL statement_timeout = '{STATEMENT_TIMEOUT}'"))
    tenant = await db.get(Tenant, tenant_id)
    if not tenant:
        return {"tenant_id": tenant_id, "skipped": True, "reason": "missing"}
    return await backfill_mfg_delivery_outcomes(
        db, tenant_id=tenant_id, feature_flags=flags or tenant.feature_flags
    )


async def run_all() -> dict[str, Any]:
    summary = {"tenants": 0, "updated": 0, "skipped": 0, "errors": 0}
    async with AsyncSessionLocal() as db:
        rows = await active_tenant_rows(db)
    for tenant_id, flags in rows:
        summary["tenants"] += 1
        if not is_ai_prediction_log_v1_enabled(flags):
            summary["skipped"] += 1
            continue
        async with AsyncSessionLocal() as db:
            try:
                out = await run_tenant(db, tenant_id, flags)
                await db.commit()
                if out.get("skipped"):
                    summary["skipped"] += 1
                else:
                    summary["updated"] += int(out.get("updated") or 0)
            except Exception:
                summary["errors"] += 1
                logger.exception("prediction_outcome_backfill_failed tenant=%s", tenant_id)
                await safe_async_session_rollback(db)
    return summary


@celery_app.task(name="ai.prediction_outcome_backfill_daily")
def prediction_outcome_backfill_daily() -> dict[str, Any]:
    return run_async(run_all())

"""Celery: nightly supplier/buyer scorecard digest `ai.scorecard_roll_daily`.

Per active tenant with ``ai_scorecard_nightly_v1`` (strict OFF): compute live vendor
OTD/QC and optional buyer AR summaries, then notify managers once per day when risk
signals exist. No money, stock, or payroll writes. Fail closed per tenant.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import text

from app.common.celery_app import celery_app
from app.common.rls import bind_session_tenant
from app.common.tenant_feature_keys import is_ai_scorecard_nightly_v1_enabled
from app.database import AsyncSessionLocal, safe_async_session_rollback
from app.models import Tenant
from app.workers.async_runner import run_async
from app.workers.tenant_rows import active_tenant_rows

logger = logging.getLogger(__name__)
STATEMENT_TIMEOUT = "120s"


async def run_tenant(db, tenant_id: int) -> dict[str, Any]:
    from app.modules.ai_tool.scorecard_roll_service import roll_tenant

    await bind_session_tenant(db, tenant_id)
    await db.execute(text(f"SET LOCAL statement_timeout = '{STATEMENT_TIMEOUT}'"))
    tenant = await db.get(Tenant, tenant_id)
    if not tenant:
        return {"tenant_id": tenant_id, "skipped": True, "reason": "missing"}
    return await roll_tenant(db, tenant)


async def run_all() -> dict[str, Any]:
    summary = {"tenants": 0, "scanned": 0, "digests": 0, "errors": 0}
    async with AsyncSessionLocal() as db:
        rows = await active_tenant_rows(db)
    for tenant_id, flags in rows:
        summary["tenants"] += 1
        if not is_ai_scorecard_nightly_v1_enabled(flags):
            continue
        async with AsyncSessionLocal() as db:
            try:
                out = await run_tenant(db, tenant_id)
                await db.commit()
                if not out.get("skipped"):
                    summary["scanned"] += 1
                if out.get("digest_sent"):
                    summary["digests"] += 1
            except Exception:
                summary["errors"] += 1
                logger.exception("ai_scorecard_roll_failed tenant=%s", tenant_id)
                await safe_async_session_rollback(db)
    return summary


@celery_app.task(name="ai.scorecard_roll_daily")
def scorecard_roll_daily() -> dict[str, Any]:
    return run_async(run_all())

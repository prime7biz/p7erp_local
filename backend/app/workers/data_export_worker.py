"""Celery jobs: build tenant data export ZIPs and delete expired ones (fail-closed)."""

from __future__ import annotations

import logging
from typing import Any

from app.common.celery_app import celery_app
from app.database import AsyncSessionLocal
from app.workers.async_runner import run_async

logger = logging.getLogger(__name__)


@celery_app.task(name="tenant_export.build")
def build_tenant_export_task(job_id: int) -> str:
    async def _run():
        from app.modules.tenant_data_export.runner import process_export_job

        async with AsyncSessionLocal() as db:
            return await process_export_job(db, int(job_id))

    try:
        return run_async(_run())
    except Exception:  # noqa: BLE001
        logger.exception("tenant export task crashed job_id=%s", job_id)
        return "failed"


@celery_app.task(name="tenant_export.expire")
def expire_tenant_exports_task() -> dict[str, Any]:
    async def _run():
        from app.modules.tenant_data_export.runner import expire_old_exports

        async with AsyncSessionLocal() as db:
            return {"expired": await expire_old_exports(db)}

    try:
        return run_async(_run())
    except Exception:  # noqa: BLE001
        logger.exception("tenant export expire job failed")
        return {"expired": 0}

"""Celery jobs for freemium billing: payment reminders + past_due grace freeze (fail-closed)."""

from __future__ import annotations

import logging
from typing import Any

from app.common.celery_app import celery_app
from app.database import AsyncSessionLocal
from app.workers.async_runner import run_async

logger = logging.getLogger(__name__)


@celery_app.task(name="billing.freemium_payment_reminders")
def freemium_payment_reminders_task() -> dict[str, Any]:
    async def _run():
        from app.modules.billing_catalog.past_due_service import send_payment_reminders

        async with AsyncSessionLocal() as db:
            return await send_payment_reminders(db)

    try:
        return run_async(_run())
    except Exception:  # noqa: BLE001 - log and skip, never crash the worker
        logger.exception("freemium payment reminders failed")
        return {"sent": 0, "errors": 1}


@celery_app.task(name="billing.freemium_past_due_grace")
def freemium_past_due_grace_task() -> dict[str, Any]:
    async def _run():
        from app.modules.billing_catalog.past_due_service import freeze_expired_grace

        async with AsyncSessionLocal() as db:
            return await freeze_expired_grace(db)

    try:
        return run_async(_run())
    except Exception:  # noqa: BLE001
        logger.exception("freemium past_due grace job failed")
        return {"frozen": 0, "errors": 1}

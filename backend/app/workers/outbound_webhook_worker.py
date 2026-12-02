"""Celery delivery for outbound webhook rows (retries with backoff)."""

from __future__ import annotations

import logging
from typing import Any

from app.common.celery_app import celery_app
from app.common.rls import bind_session_tenant
from app.database import AsyncSessionLocal, safe_async_session_rollback
from app.workers.async_runner import run_async

logger = logging.getLogger(__name__)


async def _deliver_one(delivery_id: int) -> dict[str, Any]:
    from app.models.outbound_webhook import OutboundWebhookDelivery
    from app.modules.integrations.outbound_webhooks import attempt_delivery

    async with AsyncSessionLocal() as db:
        try:
            row = await db.get(OutboundWebhookDelivery, delivery_id)
            if not row:
                return {"ok": False, "reason": "missing"}
            await bind_session_tenant(db, row.tenant_id)
            result = await attempt_delivery(db, delivery_id)
            await db.commit()
            # Re-queue if still pending with a future attempt.
            if result.get("ok") is False and (result.get("attempts") or 0) < 5:
                try:
                    deliver_outbound_webhook.apply_async(args=[delivery_id], countdown=60)
                except Exception:
                    logger.exception("requeue failed delivery_id=%s", delivery_id)
            return result
        except Exception:
            logger.exception("outbound webhook delivery failed id=%s", delivery_id)
            await safe_async_session_rollback(db)
            return {"ok": False, "error": True}


@celery_app.task(name="integrations.outbound_webhook_deliver", bind=True, max_retries=0)
def deliver_outbound_webhook(self, delivery_id: int) -> dict[str, Any]:  # noqa: ARG001
    return run_async(_deliver_one(int(delivery_id)))

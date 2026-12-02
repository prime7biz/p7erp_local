"""
Merchandising integration hooks (Phase 8) + outbound HTTP bridge.

Register callables to be invoked when key merch events occur. Routers call
`dispatch_merch_event` after successful commits; handlers must be best-effort
and must not raise (exceptions are logged and swallowed).

When tenant flag ``outbound_webhooks_v1`` is on, known merch events are also
mapped into the outbound webhook catalog (see
``app.modules.integrations.outbound_webhooks``) and queued via Celery.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

log = logging.getLogger(__name__)

_merch_event_handlers: list[Callable[..., Any]] = []


def register_merch_event_handler(handler: Callable[..., Any]) -> None:
    """Append a handler for event dispatch (e.g. order BOM frozen)."""
    _merch_event_handlers.append(handler)


def merch_event_handlers() -> tuple[Callable[..., Any], ...]:
    """Return registered handlers (immutable view)."""
    return tuple(_merch_event_handlers)


def _bridge_outbound(event: str, payload: dict[str, Any]) -> None:
    """Best-effort: enqueue catalog outbound webhook for mapped merch events."""
    from app.modules.integrations.outbound_webhooks import MERCH_EVENT_MAP, schedule_deliveries

    catalog = MERCH_EVENT_MAP.get(event)
    if not catalog:
        return
    tenant_id = payload.get("tenant_id")
    if not tenant_id:
        return
    try:
        from app.database import AsyncSessionLocal
        from app.models import Tenant
        from app.modules.integrations.outbound_webhooks import enqueue_event
        from app.workers.async_runner import run_async

        async def _run() -> list[int]:
            async with AsyncSessionLocal() as db:
                tenant = await db.get(Tenant, int(tenant_id))
                if not tenant:
                    return []
                ids = await enqueue_event(
                    db,
                    tenant_id=int(tenant_id),
                    feature_flags=tenant.feature_flags,
                    event_type=catalog,
                    payload=payload,
                )
                if ids:
                    await db.commit()
                return ids

        ids = run_async(_run())
        schedule_deliveries(ids)
    except Exception:
        log.exception("outbound webhook bridge failed event=%s", event)


def dispatch_merch_event(event: str, payload: dict[str, Any]) -> None:
    """Invoke registered handlers; failures are logged only."""
    for h in _merch_event_handlers:
        try:
            h(event, payload)
        except Exception:
            log.exception("merch event handler failed event=%s", event)
    try:
        _bridge_outbound(event, payload)
    except Exception:
        log.exception("merch outbound bridge failed event=%s", event)

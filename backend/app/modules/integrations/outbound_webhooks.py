"""Tenant-scoped outbound HTTP webhooks (flag ``outbound_webhooks_v1``).

Event catalog (allowlist):
- order.confirmed
- bom.frozen
- po.issued
- grn.posted
- shipment.dispatched
- voucher.posted

Delivery uses Celery with retries when the worker is available; failures are
recorded on ``outbound_webhook_deliveries`` and never raise into callers.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
from datetime import datetime, timedelta
from typing import Any, Iterable
from urllib.parse import urlparse

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.tenant_feature_keys import is_outbound_webhooks_v1_enabled
from app.database import safe_async_session_rollback
from app.models import Tenant
from app.models.outbound_webhook import OutboundWebhookDelivery, OutboundWebhookEndpoint

log = logging.getLogger(__name__)

FLAG_OFF_CODE = "OUTBOUND_WEBHOOKS_FLAG_OFF"

CATALOG_EVENTS: frozenset[str] = frozenset(
    {
        "order.confirmed",
        "bom.frozen",
        "po.issued",
        "grn.posted",
        "shipment.dispatched",
        "voucher.posted",
    }
)

# Map legacy in-process merch event names → catalog events.
MERCH_EVENT_MAP: dict[str, str] = {
    "order_bom_frozen": "bom.frozen",
    "bom.frozen": "bom.frozen",
}

MAX_ATTEMPTS = 5
SIGNATURE_HEADER = "X-Prime7-Signature"
EVENT_HEADER = "X-Prime7-Event"
DELIVERY_HEADER = "X-Prime7-Delivery-Id"


def require_outbound_webhooks_flag(tenant: Tenant) -> None:
    if not is_outbound_webhooks_v1_enabled(tenant.feature_flags):
        raise HTTPException(
            status_code=409,
            detail={
                "code": FLAG_OFF_CODE,
                "message": "Outbound webhooks are not enabled for this company",
            },
        )


def validate_https_url(url: str) -> str:
    raw = (url or "").strip()
    parsed = urlparse(raw)
    if parsed.scheme not in {"https", "http"} or not parsed.netloc:
        raise HTTPException(status_code=400, detail="target_url must be an absolute http(s) URL")
    # Prefer https in production; allow http for local/dev receivers.
    return raw


def normalize_allowlist(events: Iterable[str] | None) -> list[str]:
    if not events:
        raise HTTPException(status_code=400, detail="event_allowlist must include at least one catalog event")
    cleaned: list[str] = []
    seen: set[str] = set()
    for e in events:
        key = (e or "").strip()
        if key not in CATALOG_EVENTS:
            raise HTTPException(
                status_code=400,
                detail=f"Unknown event '{e}'. Allowed: {', '.join(sorted(CATALOG_EVENTS))}",
            )
        if key not in seen:
            seen.add(key)
            cleaned.append(key)
    return cleaned


def sign_payload(secret: str, body: bytes) -> str:
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def verify_signature(secret: str, body: bytes, header_value: str | None) -> bool:
    if not header_value:
        return False
    expected = sign_payload(secret, body)
    return hmac.compare_digest(expected, header_value.strip())


def endpoint_dict(row: OutboundWebhookEndpoint, *, include_secret: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": row.id,
        "name": row.name,
        "target_url": row.target_url,
        "event_allowlist": list(row.event_allowlist or []),
        "is_active": bool(row.is_active),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "secret_hint": (row.secret[:4] + "…" + row.secret[-2:]) if row.secret and len(row.secret) > 6 else "••••",
    }
    if include_secret:
        out["secret"] = row.secret
    return out


async def list_endpoints(db: AsyncSession, tenant_id: int) -> list[OutboundWebhookEndpoint]:
    rows = (
        await db.execute(
            select(OutboundWebhookEndpoint)
            .where(OutboundWebhookEndpoint.tenant_id == tenant_id)
            .order_by(OutboundWebhookEndpoint.id.desc())
        )
    ).scalars().all()
    return list(rows)


async def create_endpoint(
    db: AsyncSession,
    *,
    tenant_id: int,
    user_id: int,
    name: str,
    target_url: str,
    event_allowlist: list[str],
    secret: str | None = None,
) -> OutboundWebhookEndpoint:
    name_c = (name or "").strip()
    if not name_c:
        raise HTTPException(status_code=400, detail="name is required")
    url = validate_https_url(target_url)
    allow = normalize_allowlist(event_allowlist)
    sec = (secret or "").strip() or secrets.token_urlsafe(32)
    row = OutboundWebhookEndpoint(
        tenant_id=tenant_id,
        name=name_c,
        target_url=url,
        secret=sec,
        event_allowlist=allow,
        is_active=True,
        created_by=user_id,
    )
    db.add(row)
    await db.flush()
    return row


async def update_endpoint(
    db: AsyncSession,
    *,
    tenant_id: int,
    endpoint_id: int,
    name: str | None = None,
    target_url: str | None = None,
    event_allowlist: list[str] | None = None,
    is_active: bool | None = None,
    rotate_secret: bool = False,
) -> OutboundWebhookEndpoint:
    row = await db.get(OutboundWebhookEndpoint, endpoint_id)
    if not row or row.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Webhook endpoint not found")
    if name is not None:
        name_c = name.strip()
        if not name_c:
            raise HTTPException(status_code=400, detail="name is required")
        row.name = name_c
    if target_url is not None:
        row.target_url = validate_https_url(target_url)
    if event_allowlist is not None:
        row.event_allowlist = normalize_allowlist(event_allowlist)
    if is_active is not None:
        row.is_active = bool(is_active)
    if rotate_secret:
        row.secret = secrets.token_urlsafe(32)
    await db.flush()
    return row


async def delete_endpoint(db: AsyncSession, *, tenant_id: int, endpoint_id: int) -> None:
    row = await db.get(OutboundWebhookEndpoint, endpoint_id)
    if not row or row.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Webhook endpoint not found")
    await db.delete(row)
    await db.flush()


async def enqueue_event(
    db: AsyncSession,
    *,
    tenant_id: int,
    feature_flags: Any,
    event_type: str,
    payload: dict[str, Any],
) -> list[int]:
    """Create PENDING delivery rows for matching active endpoints. Returns delivery ids."""
    if not is_outbound_webhooks_v1_enabled(feature_flags):
        return []
    event = (event_type or "").strip()
    if event not in CATALOG_EVENTS:
        log.warning("outbound webhook skipped unknown event=%s tenant=%s", event, tenant_id)
        return []
    endpoints = (
        await db.execute(
            select(OutboundWebhookEndpoint).where(
                OutboundWebhookEndpoint.tenant_id == tenant_id,
                OutboundWebhookEndpoint.is_active.is_(True),
            )
        )
    ).scalars().all()
    delivery_ids: list[int] = []
    body = {"event": event, "tenant_id": tenant_id, "payload": payload, "emitted_at": datetime.utcnow().isoformat()}
    for ep in endpoints:
        allow = set(ep.event_allowlist or [])
        if event not in allow:
            continue
        d = OutboundWebhookDelivery(
            tenant_id=tenant_id,
            endpoint_id=ep.id,
            event_type=event,
            payload_json=body,
            status="PENDING",
            attempt_count=0,
            next_attempt_at=datetime.utcnow(),
        )
        db.add(d)
        await db.flush()
        delivery_ids.append(d.id)
    return delivery_ids


def schedule_deliveries(delivery_ids: list[int]) -> None:
    """Best-effort Celery enqueue; never raises to business callers."""
    if not delivery_ids:
        return
    try:
        from app.workers.outbound_webhook_worker import deliver_outbound_webhook

        for did in delivery_ids:
            deliver_outbound_webhook.delay(did)
    except Exception:
        log.exception("failed to enqueue outbound webhook deliveries ids=%s", delivery_ids)


async def emit_outbound_event(
    db: AsyncSession,
    *,
    tenant_id: int,
    feature_flags: Any,
    event_type: str,
    payload: dict[str, Any],
    commit: bool = False,
) -> list[int]:
    """Queue deliveries for a catalog event. Safe to call after business commits."""
    try:
        ids = await enqueue_event(
            db,
            tenant_id=tenant_id,
            feature_flags=feature_flags,
            event_type=event_type,
            payload=payload,
        )
        if commit and ids:
            await db.commit()
        schedule_deliveries(ids)
        return ids
    except Exception:
        log.exception("emit_outbound_event failed tenant=%s event=%s", tenant_id, event_type)
        await safe_async_session_rollback(db)
        return []


async def attempt_delivery(db: AsyncSession, delivery_id: int) -> dict[str, Any]:
    """Perform one HTTP POST for a delivery row. Used by Celery worker and tests."""
    import httpx

    d = await db.get(OutboundWebhookDelivery, delivery_id)
    if not d:
        return {"ok": False, "reason": "missing"}
    if d.status == "DELIVERED":
        return {"ok": True, "replay": True}
    ep = await db.get(OutboundWebhookEndpoint, d.endpoint_id)
    if not ep or ep.tenant_id != d.tenant_id or not ep.is_active:
        d.status = "FAILED"
        d.last_error = "endpoint missing or inactive"
        await db.flush()
        return {"ok": False, "reason": "endpoint"}

    body = json.dumps(d.payload_json or {}, separators=(",", ":"), default=str).encode("utf-8")
    sig = sign_payload(ep.secret, body)
    headers = {
        "Content-Type": "application/json",
        SIGNATURE_HEADER: sig,
        EVENT_HEADER: d.event_type,
        DELIVERY_HEADER: str(d.id),
        "User-Agent": "Prime7-OutboundWebhook/1.0",
    }
    d.attempt_count = int(d.attempt_count or 0) + 1
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(ep.target_url, content=body, headers=headers)
        d.response_status = resp.status_code
        if 200 <= resp.status_code < 300:
            d.status = "DELIVERED"
            d.last_error = None
            d.next_attempt_at = None
            await db.flush()
            return {"ok": True, "status": resp.status_code}
        d.last_error = f"HTTP {resp.status_code}: {(resp.text or '')[:400]}"
    except Exception as exc:
        d.last_error = str(exc)[:500]
        d.response_status = None

    if d.attempt_count >= MAX_ATTEMPTS:
        d.status = "FAILED"
        d.next_attempt_at = None
    else:
        d.status = "PENDING"
        # Exponential backoff: 1m, 2m, 4m, 8m…
        delay = 60 * (2 ** max(0, d.attempt_count - 1))
        d.next_attempt_at = datetime.utcnow() + timedelta(seconds=delay)
    await db.flush()
    return {"ok": False, "attempts": d.attempt_count, "error": d.last_error}

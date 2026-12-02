"""Outbound webhooks (flag outbound_webhooks_v1): tenant isolation + HMAC.

Run: docker compose exec backend pytest tests/test_outbound_webhooks.py -q
"""

from __future__ import annotations

import json

import pytest
from httpx import ASGITransport, AsyncClient

from app.common.auth import get_current_user
from app.common.tenant import require_tenant
from app.common.tenant_feature_keys import OUTBOUND_WEBHOOKS_V1
from app.database import get_db
from app.main import app
from app.modules.integrations.outbound_webhooks import sign_payload, verify_signature
from tests.merch_fixtures import create_merch_tenant_with_user


def _override(app_obj, db, user, tenant):
    async def override_db():
        yield db

    async def override_user():
        return user

    async def override_tenant():
        return tenant

    app_obj.dependency_overrides[get_db] = override_db
    app_obj.dependency_overrides[get_current_user] = override_user
    app_obj.dependency_overrides[require_tenant] = override_tenant


def _clear(app_obj):
    app_obj.dependency_overrides.pop(get_db, None)
    app_obj.dependency_overrides.pop(get_current_user, None)
    app_obj.dependency_overrides.pop(require_tenant, None)


def test_hmac_signature_roundtrip():
    secret = "test-secret-value"
    body = json.dumps({"event": "bom.frozen", "tenant_id": 1}).encode("utf-8")
    sig = sign_payload(secret, body)
    assert sig.startswith("sha256=")
    assert verify_signature(secret, body, sig)
    assert not verify_signature(secret, body, "sha256=deadbeef")
    assert not verify_signature("other", body, sig)


async def _admin_tenant(db):
    t, u, role = await create_merch_tenant_with_user(db)
    role.name = "admin"
    await db.flush()
    return t, u, role


@pytest.mark.asyncio
async def test_outbound_webhook_flag_off_409(db_session_integration):
    db = db_session_integration
    t, u, _ = await _admin_tenant(db)
    await db.commit()

    _override(app, db, u, t)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            r = await ac.get(
                "/api/v1/settings/outbound-webhooks",
                headers={"X-Tenant-Id": str(t.id)},
            )
        assert r.status_code == 409, r.text
    finally:
        _clear(app)


@pytest.mark.asyncio
async def test_outbound_webhook_create_list_and_cross_tenant(db_session_integration):
    db = db_session_integration
    t, u, _ = await _admin_tenant(db)
    t.feature_flags = {**(t.feature_flags or {}), OUTBOUND_WEBHOOKS_V1: True}
    t_b, u_b, _ = await _admin_tenant(db)
    t_b.feature_flags = {**(t_b.feature_flags or {}), OUTBOUND_WEBHOOKS_V1: True}
    await db.commit()

    _override(app, db, u, t)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            r = await ac.post(
                "/api/v1/settings/outbound-webhooks",
                headers={"X-Tenant-Id": str(t.id)},
                json={
                    "name": "ERP Listener",
                    "target_url": "https://example.com/hooks/prime7",
                    "event_allowlist": ["bom.frozen", "order.confirmed"],
                    "secret": "super-secret-hook-key",
                },
            )
            assert r.status_code == 201, r.text
            created = r.json()
            assert created["secret"] == "super-secret-hook-key"
            assert "bom.frozen" in created["event_allowlist"]
            endpoint_id = created["id"]

            listed = await ac.get(
                "/api/v1/settings/outbound-webhooks",
                headers={"X-Tenant-Id": str(t.id)},
            )
            assert listed.status_code == 200, listed.text
            assert any(row["id"] == endpoint_id for row in listed.json())
    finally:
        _clear(app)

    _override(app, db, u_b, t_b)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            listed_b = await ac.get(
                "/api/v1/settings/outbound-webhooks",
                headers={"X-Tenant-Id": str(t_b.id)},
            )
            assert listed_b.status_code == 200, listed_b.text
            assert listed_b.json() == []

            patch = await ac.patch(
                f"/api/v1/settings/outbound-webhooks/{endpoint_id}",
                headers={"X-Tenant-Id": str(t_b.id)},
                json={"is_active": False},
            )
            assert patch.status_code == 404, patch.text
    finally:
        _clear(app)


@pytest.mark.asyncio
async def test_outbound_webhook_rejects_unknown_event(db_session_integration):
    db = db_session_integration
    t, u, _ = await _admin_tenant(db)
    t.feature_flags = {**(t.feature_flags or {}), OUTBOUND_WEBHOOKS_V1: True}
    await db.commit()

    _override(app, db, u, t)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            r = await ac.post(
                "/api/v1/settings/outbound-webhooks",
                headers={"X-Tenant-Id": str(t.id)},
                json={
                    "name": "Bad",
                    "target_url": "https://example.com/h",
                    "event_allowlist": ["not.a.real.event"],
                },
            )
        assert r.status_code == 400, r.text
    finally:
        _clear(app)


@pytest.mark.asyncio
async def test_emit_outbound_event_queues_catalog_deliveries(db_session_integration):
    """Flag on + allowlisted endpoint → emit creates PENDING deliveries for catalog events."""
    from app.models.outbound_webhook import OutboundWebhookDelivery
    from app.modules.integrations.outbound_webhooks import CATALOG_EVENTS, create_endpoint, emit_outbound_event
    from sqlalchemy import select

    db = db_session_integration
    t, u, _ = await _admin_tenant(db)
    t.feature_flags = {**(t.feature_flags or {}), OUTBOUND_WEBHOOKS_V1: True}
    await db.flush()
    ep = await create_endpoint(
        db,
        tenant_id=t.id,
        user_id=u.id,
        name="All events",
        target_url="https://example.com/hooks/all",
        event_allowlist=sorted(CATALOG_EVENTS),
        secret="catalog-secret",
    )
    await db.commit()

    for event in sorted(CATALOG_EVENTS):
        ids = await emit_outbound_event(
            db,
            tenant_id=t.id,
            feature_flags=t.feature_flags,
            event_type=event,
            payload={"source": "unit-test", "event": event},
            commit=True,
        )
        assert len(ids) == 1, event
        row = await db.get(OutboundWebhookDelivery, ids[0])
        assert row is not None
        assert row.tenant_id == t.id
        assert row.endpoint_id == ep.id
        assert row.event_type == event
        assert row.status == "PENDING"

    # Flag off → no deliveries
    t.feature_flags = {**(t.feature_flags or {}), OUTBOUND_WEBHOOKS_V1: False}
    await db.commit()
    none_ids = await emit_outbound_event(
        db,
        tenant_id=t.id,
        feature_flags=t.feature_flags,
        event_type="order.confirmed",
        payload={"source": "flag-off"},
        commit=True,
    )
    assert none_ids == []

    # Cross-tenant: deliveries only for owning tenant
    total = (
        await db.execute(select(OutboundWebhookDelivery).where(OutboundWebhookDelivery.endpoint_id == ep.id))
    ).scalars().all()
    assert all(d.tenant_id == t.id for d in total)
    assert len(total) == len(CATALOG_EVENTS)


@pytest.mark.asyncio
async def test_my_permissions_summary(db_session_integration):
    db = db_session_integration
    t, u, _ = await create_merch_tenant_with_user(db)
    await db.commit()

    _override(app, db, u, t)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            r = await ac.get(
                "/api/v1/settings/my-permissions",
                headers={"X-Tenant-Id": str(t.id)},
            )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["user_id"] == u.id
        assert body["role_name"]
        assert isinstance(body["effective_keys"], dict)
        assert body["activity_path"] == "/app/settings/activity-logs"
    finally:
        _clear(app)

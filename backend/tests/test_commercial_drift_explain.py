"""Wave 1A: commercial drift explain on merch control tower (read-only)."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.common.auth import create_access_token
from app.main import app
from app.modules.orders.commercial_snapshot_service import build_order_commercial_snapshot_at_conversion
from tests.go_live_fixtures import create_admin_tenant_with_user
from tests.merch_fixtures import create_customer, create_garment_style, create_quotation_and_order


def _auth_headers(user, tenant) -> dict[str, str]:
    token = create_access_token(
        user.id, tenant_id=tenant.id, session_version=user.auth_session_version
    )
    return {"Authorization": f"Bearer {token}", "X-Tenant-Id": str(tenant.id)}


@pytest.mark.asyncio
async def test_commercial_drift_explain_lists_drift_and_tenant_isolation(db_session_integration):
    from app.database import get_db

    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    other, outsider, _ = await create_admin_tenant_with_user(db)
    customer = await create_customer(db, tenant)
    style = await create_garment_style(db, tenant, customer)
    quotation, order = await create_quotation_and_order(db, tenant, customer, style)
    quotation.quoted_price = "500.00"
    quotation.total_amount = "500.00"
    await db.flush()

    snap = build_order_commercial_snapshot_at_conversion(quotation, tenant=tenant)
    order.commercial_snapshot_json = snap
    order.quotation_id = quotation.id
    # Change live quotation so DRIFT_QUOTED_PRICE appears
    quotation.quoted_price = "999.00"
    await db.commit()

    async def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            ok = await ac.get(
                "/api/v1/merch/control-tower/commercial-drift",
                headers=_auth_headers(user, tenant),
            )
            denied = await ac.get(
                "/api/v1/merch/control-tower/commercial-drift",
                headers=_auth_headers(outsider, other)
                | {"X-Tenant-Id": str(tenant.id)},
            )
            cross = await ac.get(
                "/api/v1/merch/control-tower/commercial-drift",
                headers=_auth_headers(user, tenant)
                | {"X-Tenant-Id": str(other.id)},
            )
    finally:
        app.dependency_overrides.clear()

    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["order_count"] >= 1
    assert body["discrepancy_count"] >= 1
    assert body["source"] == "rules"
    assert "commercial drift" in (body.get("explain") or "").lower()
    codes = {c for it in body["items"] for c in it["codes"]}
    assert any(c.startswith("DRIFT_") or c in {"DELIVERY_DATE_DRIFT", "QTY_ORDER_VS_QUOTE_PROJECTION"} for c in codes)
    assert any(it["order_id"] == order.id for it in body["items"])

    # Outsider JWT + victim tenant header must not leak data
    assert denied.status_code in (401, 403)
    # Own JWT with wrong tenant header should not return this tenant's drift
    if cross.status_code == 200:
        assert cross.json().get("order_count", 0) == 0
        assert all(it.get("order_id") != order.id for it in cross.json().get("items") or [])


@pytest.mark.asyncio
async def test_commercial_drift_explain_empty_when_aligned(db_session_integration):
    from app.database import get_db

    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    customer = await create_customer(db, tenant)
    style = await create_garment_style(db, tenant, customer)
    quotation, order = await create_quotation_and_order(db, tenant, customer, style)
    order.commercial_snapshot_json = build_order_commercial_snapshot_at_conversion(quotation, tenant=tenant)
    order.quotation_id = quotation.id
    await db.commit()

    async def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            res = await ac.get(
                "/api/v1/merch/control-tower/commercial-drift",
                headers=_auth_headers(user, tenant),
            )
    finally:
        app.dependency_overrides.clear()

    assert res.status_code == 200, res.text
    body = res.json()
    assert body["order_count"] == 0
    assert body["source"] == "rules"
    assert "no commercial drift" in (body.get("explain") or "").lower()

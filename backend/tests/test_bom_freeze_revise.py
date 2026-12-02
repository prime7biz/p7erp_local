"""BOM freeze immutability + revise-from-frozen (MER-05).

Run: docker compose exec backend pytest tests/test_bom_freeze_revise.py -q
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient

from app.common.auth import get_current_user
from app.common.tenant import require_tenant
from app.database import get_db
from app.main import app
from app.models import Bom, BomItem
from tests.merch_fixtures import (
    create_customer,
    create_garment_style,
    create_merch_tenant_with_user,
    create_quotation_and_order,
)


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


async def _seed_frozen_order_bom(db, tenant, user):
    c = await create_customer(db, tenant)
    s = await create_garment_style(db, tenant, c)
    q, o = await create_quotation_and_order(db, tenant, c, s)
    bom = Bom(
        tenant_id=tenant.id,
        style_id=s.id,
        order_id=o.id,
        quotation_id=q.id,
        is_active=True,
        is_legacy=False,
        status="FROZEN",
        version_no=1,
        order_qty_snapshot=100,
        customer_id=c.id,
        bom_code=f"OB-{o.id}",
    )
    db.add(bom)
    await db.flush()
    line = BomItem(
        tenant_id=tenant.id,
        bom_id=bom.id,
        category="FABRIC",
        description="Body fabric",
        base_consumption=Decimal("1.2"),
        bom_net_consumption_per_unit=1.2,
        bom_expected_unit_price=3.5,
        sort_order=1,
    )
    db.add(line)
    await db.flush()
    return bom, line, o


@pytest.mark.asyncio
async def test_frozen_bom_line_patch_blocked(db_session_integration):
    db = db_session_integration
    t, u, _ = await create_merch_tenant_with_user(db)
    bom, line, _ = await _seed_frozen_order_bom(db, t, u)
    await db.commit()

    _override(app, db, u, t)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            r = await ac.patch(
                f"/api/v1/merch/order-boms/{bom.id}/lines/{line.id}",
                headers={"X-Tenant-Id": str(t.id)},
                json={"bom_expected_unit_price": 9.99},
            )
        assert r.status_code == 409, r.text
        detail = r.json().get("detail") or {}
        assert isinstance(detail, dict)
        assert detail.get("code") == "BOM_FROZEN_IMMUTABLE"
    finally:
        _clear(app)


@pytest.mark.asyncio
async def test_revise_from_frozen_creates_draft_and_deactivates_old(db_session_integration):
    db = db_session_integration
    t, u, _ = await create_merch_tenant_with_user(db)
    bom, line, order = await _seed_frozen_order_bom(db, t, u)
    await db.commit()

    _override(app, db, u, t)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            r = await ac.post(
                f"/api/v1/merch/order-boms/{bom.id}/revise-from-frozen",
                headers={"X-Tenant-Id": str(t.id)},
            )
        assert r.status_code == 201, r.text
        body = r.json()
        bom_out = body.get("bom") or body
        assert (bom_out.get("status") or "").upper() == "DRAFT"
        assert bom_out.get("version_no") == 2
        assert bom_out.get("revision_of_bom_id") == bom.id
        assert bom_out.get("is_active") is True
        assert bom_out.get("order_id") == order.id
        lines = body.get("items") or body.get("lines") or []
        assert any((ln.get("description") == "Body fabric") for ln in lines), body
    finally:
        _clear(app)

    await db.refresh(bom)
    assert bom.is_active is False
    assert (bom.status or "").upper() == "FROZEN"


@pytest.mark.asyncio
async def test_revise_from_frozen_cross_tenant_404(db_session_integration):
    db = db_session_integration
    t_a, _, _ = await create_merch_tenant_with_user(db)
    bom, _, _ = await _seed_frozen_order_bom(db, t_a, None)  # type: ignore[arg-type]
    t_b, u_b, _ = await create_merch_tenant_with_user(db)
    await db.commit()

    _override(app, db, u_b, t_b)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            r = await ac.post(
                f"/api/v1/merch/order-boms/{bom.id}/revise-from-frozen",
                headers={"X-Tenant-Id": str(t_b.id)},
            )
        assert r.status_code == 404, r.text
    finally:
        _clear(app)

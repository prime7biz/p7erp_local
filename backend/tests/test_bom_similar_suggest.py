"""Wave 1A: similar-style BOM suggestions (read-only preview for DRAFT apply)."""

from __future__ import annotations

from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient

from app.common.auth import create_access_token
from app.main import app
from app.models import Bom, BomItem, Item, ItemCategory, ItemUnit
from tests.go_live_fixtures import create_admin_tenant_with_user
from tests.merch_fixtures import create_customer, create_garment_style, create_quotation_and_order


def _auth_headers(user, tenant) -> dict[str, str]:
    token = create_access_token(
        user.id, tenant_id=tenant.id, session_version=user.auth_session_version
    )
    return {"Authorization": f"Bearer {token}", "X-Tenant-Id": str(tenant.id)}


@pytest.mark.asyncio
async def test_similar_style_suggestions_tenant_isolation(db_session_integration):
    from app.database import get_db

    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    other, outsider, _ = await create_admin_tenant_with_user(db)
    customer = await create_customer(db, tenant)

    style_a = await create_garment_style(db, tenant, customer)
    style_a.department = "Knit"
    style_b = await create_garment_style(db, tenant, customer)
    style_b.department = "Knit"
    await db.flush()

    _, order_a = await create_quotation_and_order(db, tenant, customer, style_a)
    _, order_b = await create_quotation_and_order(db, tenant, customer, style_b)
    order_a.status = "CONFIRMED"
    order_b.status = "CONFIRMED"
    await db.flush()

    cat = ItemCategory(tenant_id=tenant.id, category_code="CSIM1", name="Fabric")
    unit = ItemUnit(tenant_id=tenant.id, unit_code="YSIM1", name="Yard")
    db.add_all([cat, unit])
    await db.flush()
    item = Item(
        tenant_id=tenant.id,
        item_code="FAB-SIM-1",
        name="Body fabric",
        category_id=cat.id,
        unit_id=unit.id,
    )
    db.add(item)
    await db.flush()

    bom_src = Bom(
        tenant_id=tenant.id,
        style_id=style_a.id,
        order_id=order_a.id,
        status="APPROVED",
        version_no=1,
        is_active=True,
        is_legacy=False,
        order_qty_snapshot=100,
        bom_code="BOM-SIM-SRC",
    )
    bom_tgt = Bom(
        tenant_id=tenant.id,
        style_id=style_b.id,
        order_id=order_b.id,
        status="DRAFT",
        version_no=1,
        is_active=True,
        is_legacy=False,
        order_qty_snapshot=120,
        bom_code="BOM-SIM-TGT",
    )
    db.add_all([bom_src, bom_tgt])
    await db.flush()

    db.add(
        BomItem(
            tenant_id=tenant.id,
            bom_id=bom_src.id,
            item_id=item.id,
            category="FABRIC",
            description="Body",
            uom="YDS",
            base_consumption=Decimal("1.25"),
            bom_net_consumption_per_unit=1.25,
            wastage_pct=Decimal("5"),
            process_loss_pct=0,
            bom_expected_unit_price=2.5,
            sort_order=1,
        )
    )
    await db.commit()

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            ok = await client.get(
                f"/api/v1/merch/order-boms/{bom_tgt.id}/similar-style-suggestions",
                headers=_auth_headers(user, tenant),
            )
            denied = await client.get(
                f"/api/v1/merch/order-boms/{bom_tgt.id}/similar-style-suggestions",
                headers=_auth_headers(outsider, other),
            )
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["found"] is True
    assert body["department"] == "Knit"
    assert len(body["suggestions"]) >= 1
    hit = next(s for s in body["suggestions"] if s["bom_id"] == bom_src.id)
    assert hit["line_count"] == 1
    assert hit["lines"][0]["item_id"] == item.id
    assert hit["lines"][0]["bom_net_consumption_per_unit"] == 1.25

    assert denied.status_code == 404, denied.text

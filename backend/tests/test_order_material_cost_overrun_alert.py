"""P1-8: material cost overrun alert rule (uses costing variance service)."""

from __future__ import annotations

import pytest

from app.models import Order
from app.modules.merch.alert_rules import DEFAULT_DEFINITIONS, RULE_REGISTRY, rule_order_material_cost_overrun
from tests.go_live_fixtures import create_admin_tenant_with_user
from tests.merch_fixtures import create_customer


def test_order_material_cost_overrun_registered():
    assert "order_material_cost_overrun" in RULE_REGISTRY
    keys = {d["rule_key"] for d in DEFAULT_DEFINITIONS}
    assert "order_material_cost_overrun" in keys


@pytest.mark.asyncio
async def test_material_cost_overrun_threshold_and_tenant_isolation(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant_a, _, _ = await create_admin_tenant_with_user(db)
    tenant_b, _, _ = await create_admin_tenant_with_user(db)
    cust_a = await create_customer(db, tenant_a)
    cust_b = await create_customer(db, tenant_b)

    order_a = Order(
        tenant_id=tenant_a.id,
        customer_id=cust_a.id,
        order_code="ORD-COST-A1",
        status="CONFIRMED",
        quantity=100,
    )
    order_low = Order(
        tenant_id=tenant_a.id,
        customer_id=cust_a.id,
        order_code="ORD-COST-A2",
        status="CONFIRMED",
        quantity=100,
    )
    order_b = Order(
        tenant_id=tenant_b.id,
        customer_id=cust_b.id,
        order_code="ORD-COST-B1",
        status="CONFIRMED",
        quantity=100,
    )
    db.add_all([order_a, order_low, order_b])
    await db.commit()

    async def _fake_variance(db, *, tenant_id, order_id):
        if tenant_id != tenant_a.id:
            return None
        if order_id == order_a.id:
            return {
                "order_id": order_id,
                "order_code": "ORD-COST-A1",
                "totals": {
                    "tentative_cost": 100.0,
                    "actual_cost": 108.0,
                    "variance_pct": 8.0,
                    "status": "yellow",
                },
            }
        if order_id == order_low.id:
            return {
                "order_id": order_id,
                "order_code": "ORD-COST-A2",
                "totals": {
                    "tentative_cost": 100.0,
                    "actual_cost": 103.0,
                    "variance_pct": 3.0,
                    "status": "green",
                },
            }
        return None

    monkeypatch.setattr(
        "app.modules.merch.costing_variance_service.build_order_cost_variance",
        _fake_variance,
    )

    hits = await rule_order_material_cost_overrun(db, tenant_a.id, {"threshold_pct": 5})
    assert len(hits) == 1
    assert hits[0]["entity_id"] == order_a.id
    assert hits[0]["natural_key"] == f"order_material_cost_overrun:order:{order_a.id}"

    other = await rule_order_material_cost_overrun(db, tenant_b.id, {"threshold_pct": 5})
    assert other == []

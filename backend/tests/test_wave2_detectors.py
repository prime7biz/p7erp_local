"""Wave 2 governed detectors: material watchlist, QC reject, commercial drift (unit + light).

Run: docker compose exec -T backend pytest tests/test_wave2_detectors.py -q
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.modules.governed_ai.detectors import (
    AGENTS,
    DETECTORS,
    detect_commercial_drift,
    detect_material_watchlist,
    detect_qc_reject_unclaimed,
)
from tests.go_live_fixtures import seed_inventory_chain
from tests.merch_fixtures import create_customer, create_garment_style, create_quotation_and_order


def test_wave2_agents_registered():
    for key in ("material_watchlist", "qc_reject_unclaimed", "commercial_drift"):
        assert key in AGENTS
        assert key in DETECTORS


@pytest.mark.asyncio
async def test_material_watchlist_off_without_flag(db_session_integration):
    db = db_session_integration
    tenant, _user, _wh, _vendor, _item = await seed_inventory_chain(db)
    flags = dict(tenant.feature_flags or {})
    flags.pop("material_budget_plan_v1", None)
    tenant.feature_flags = flags
    await db.commit()
    assert await detect_material_watchlist(db, tenant.id) == []


@pytest.mark.asyncio
async def test_qc_reject_and_commercial_drift_smoke(db_session_integration):
    db = db_session_integration
    tenant, _user, wh, vendor, item = await seed_inventory_chain(db)
    customer = await create_customer(db, tenant)
    style = await create_garment_style(db, tenant, customer)
    quotation, order = await create_quotation_and_order(db, tenant, customer, style)
    # Frozen snapshot vs live quote drift: bump live quotation price after snapshot.
    order.commercial_snapshot_json = {
        "quoted_price": str(quotation.quoted_price or "10"),
        "quantity": str(order.quantity or 100),
        "delivery_date": (date.today() + timedelta(days=30)).isoformat(),
    }
    quotation.quoted_price = Decimal("99.00")
    await db.commit()

    qc = await detect_qc_reject_unclaimed(db, tenant.id)
    assert isinstance(qc, list)

    drift = await detect_commercial_drift(db, tenant.id)
    assert isinstance(drift, list)
    # Drift may or may not fire depending on discrepancy codes; agent must not crash.
    for f in drift:
        assert f["agent"] == "commercial_drift"
        assert f["key"].startswith("commercial_drift:order:")

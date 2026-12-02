"""P2-4: supplier OTD + QC scorecard (read-only merge)."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.models.inventory import GoodsReceiving, PurchaseOrder, Vendor
from app.modules.inventory.grn_qc_service import create_inspection, vendor_scorecard
from app.modules.inventory.supplier_otd_qc_service import (
    build_vendor_otd_stats,
    enrich_scorecard_with_otd,
    score_band,
)
from tests.go_live_fixtures import create_admin_tenant_with_user
from tests.test_grn_quality_inspection import _make_grn, _seed


def test_score_band_rules():
    assert score_band(otd_rate_pct=95, rejection_rate_pct=1) == "STRONG"
    assert score_band(otd_rate_pct=80, rejection_rate_pct=3) == "OK"
    assert score_band(otd_rate_pct=60, rejection_rate_pct=1) == "AT_RISK"
    assert score_band(otd_rate_pct=None, rejection_rate_pct=8) == "QC_RISK"
    assert score_band(otd_rate_pct=None, rejection_rate_pct=1) == "QC_ONLY"


@pytest.mark.asyncio
async def test_otd_on_time_and_late(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    slug = uuid.uuid4().hex[:8]
    vendor = Vendor(tenant_id=tenant.id, vendor_code=f"OT{slug}"[:12], name="OTD Vendor")
    db.add(vendor)
    await db.flush()
    today = date.today()

    on_time_po = PurchaseOrder(
        tenant_id=tenant.id,
        po_code=f"PO-OT-{slug}",
        vendor_id=vendor.id,
        supplier_name=vendor.name,
        status="FULLY_RECEIVED",
        expected_date=today - timedelta(days=10),
    )
    late_po = PurchaseOrder(
        tenant_id=tenant.id,
        po_code=f"PO-LT-{slug}",
        vendor_id=vendor.id,
        supplier_name=vendor.name,
        status="FULLY_RECEIVED",
        expected_date=today - timedelta(days=20),
    )
    db.add_all([on_time_po, late_po])
    await db.flush()

    db.add(
        GoodsReceiving(
            tenant_id=tenant.id,
            grn_code=f"GRN-OT-{slug}"[:32],
            purchase_order_id=on_time_po.id,
            vendor_id=vendor.id,
            status="RECEIVED",
            received_date=today - timedelta(days=12),  # early
        )
    )
    db.add(
        GoodsReceiving(
            tenant_id=tenant.id,
            grn_code=f"GRN-LT-{slug}"[:32],
            purchase_order_id=late_po.id,
            vendor_id=vendor.id,
            status="RECEIVED",
            received_date=today - timedelta(days=5),  # late vs expected-20
        )
    )
    await db.commit()

    otd = await build_vendor_otd_stats(db, tenant.id, days=90, as_of=today)
    assert vendor.id in otd
    assert otd[vendor.id]["otd_po_count"] == 2
    assert otd[vendor.id]["otd_on_time_count"] == 1
    assert otd[vendor.id]["otd_rate_pct"] == 50.0

    other, _, _ = await create_admin_tenant_with_user(db)
    assert await build_vendor_otd_stats(db, other.id, days=90, as_of=today) == {}


@pytest.mark.asyncio
async def test_otd_open_overdue_late_and_not_due_excluded(db_session_integration):
    """AC2: open PO past promise with no GRN = late; open not-yet-due with no GRN = excluded."""
    db = db_session_integration
    tenant, _, _ = await create_admin_tenant_with_user(db)
    slug = uuid.uuid4().hex[:8]
    vendor = Vendor(tenant_id=tenant.id, vendor_code=f"OD{slug}"[:12], name="Open Due Vendor")
    db.add(vendor)
    await db.flush()
    today = date.today()

    overdue_open = PurchaseOrder(
        tenant_id=tenant.id,
        po_code=f"PO-OV-{slug}",
        vendor_id=vendor.id,
        supplier_name=vendor.name,
        status="APPROVED",
        expected_date=today - timedelta(days=3),
    )
    not_due_open = PurchaseOrder(
        tenant_id=tenant.id,
        po_code=f"PO-ND-{slug}",
        vendor_id=vendor.id,
        supplier_name=vendor.name,
        status="APPROVED",
        expected_date=today + timedelta(days=7),
    )
    db.add_all([overdue_open, not_due_open])
    await db.commit()

    otd = await build_vendor_otd_stats(db, tenant.id, days=90, as_of=today)
    assert vendor.id in otd
    assert otd[vendor.id]["otd_po_count"] == 1
    assert otd[vendor.id]["otd_on_time_count"] == 0
    assert otd[vendor.id]["otd_late_count"] == 1
    assert otd[vendor.id]["otd_rate_pct"] == 0.0


@pytest.mark.asyncio
async def test_otd_uses_earliest_grn_received_date(db_session_integration):
    """AC1: delivery date is the earliest RECEIVED GRN received_date on the PO."""
    db = db_session_integration
    tenant, _, _ = await create_admin_tenant_with_user(db)
    slug = uuid.uuid4().hex[:8]
    vendor = Vendor(tenant_id=tenant.id, vendor_code=f"EG{slug}"[:12], name="Earliest GRN Vendor")
    db.add(vendor)
    await db.flush()
    today = date.today()

    po = PurchaseOrder(
        tenant_id=tenant.id,
        po_code=f"PO-EG-{slug}",
        vendor_id=vendor.id,
        supplier_name=vendor.name,
        status="PARTIALLY_RECEIVED",
        expected_date=today - timedelta(days=10),
    )
    db.add(po)
    await db.flush()
    db.add_all(
        [
            GoodsReceiving(
                tenant_id=tenant.id,
                grn_code=f"GRN-EG-LATE-{slug}"[:32],
                purchase_order_id=po.id,
                vendor_id=vendor.id,
                status="RECEIVED",
                received_date=today - timedelta(days=2),  # late if used alone
            ),
            GoodsReceiving(
                tenant_id=tenant.id,
                grn_code=f"GRN-EG-EARLY-{slug}"[:32],
                purchase_order_id=po.id,
                vendor_id=vendor.id,
                status="RECEIVED",
                received_date=today - timedelta(days=12),  # on-time earliest
            ),
        ]
    )
    await db.commit()

    otd = await build_vendor_otd_stats(db, tenant.id, days=90, as_of=today)
    assert otd[vendor.id]["otd_po_count"] == 1
    assert otd[vendor.id]["otd_on_time_count"] == 1
    assert otd[vendor.id]["otd_rate_pct"] == 100.0


@pytest.mark.asyncio
async def test_vendor_scorecard_includes_otd_fields(db_session_integration):
    db = db_session_integration
    tenant, vendor, item, whs = await _seed(db)
    grn, line, _ = await _make_grn(db, tenant, vendor, item, whs, qty="100")
    await create_inspection(
        db,
        tenant,
        grn_id=grn.id,
        grn_item_id=line.id,
        accepted_qty=Decimal("90"),
        rejected_qty=Decimal("10"),
        hold_qty=Decimal("0"),
    )
    today = date.today()
    po = PurchaseOrder(
        tenant_id=tenant.id,
        po_code=f"PO-SC-{uuid.uuid4().hex[:6]}",
        vendor_id=vendor.id,
        supplier_name=vendor.name,
        status="FULLY_RECEIVED",
        expected_date=today - timedelta(days=5),
    )
    db.add(po)
    await db.flush()
    db.add(
        GoodsReceiving(
            tenant_id=tenant.id,
            grn_code=f"GRN-SC-{uuid.uuid4().hex[:6]}"[:32],
            purchase_order_id=po.id,
            vendor_id=vendor.id,
            status="RECEIVED",
            received_date=today - timedelta(days=6),
        )
    )
    await db.commit()

    card = await vendor_scorecard(db, tenant.id, days=90)
    assert len(card) >= 1
    row = next(r for r in card if r["vendor_id"] == vendor.id)
    assert row["rejection_rate_pct"] == 10.0
    assert row["alert"] is True
    assert "otd_rate_pct" in row
    assert "score_band" in row
    assert row["otd_po_count"] >= 1


def test_enrich_keeps_qc_and_adds_otd_only_vendors():
    qc = [
        {
            "vendor_id": 1,
            "vendor_name": "A",
            "inspection_count": 1,
            "received_qty": "10",
            "rejected_qty": "1",
            "accepted_qty": "9",
            "rejection_rate_pct": 10.0,
            "alert": True,
        }
    ]
    otd = {2: {"otd_po_count": 3, "otd_on_time_count": 3, "otd_late_count": 0, "otd_rate_pct": 100.0}}
    merged = enrich_scorecard_with_otd(qc, otd)
    assert {r["vendor_id"] for r in merged} == {1, 2}
    assert merged[0]["vendor_id"] == 1  # AT_RISK / QC first
    assert any(r["vendor_id"] == 2 and r["score_band"] == "STRONG" for r in merged)

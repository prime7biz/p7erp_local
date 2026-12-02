"""P1-5 start readiness (start_readiness_v1): material short before a line plan starts. Flag OFF by default.

Covers: shortage vs cover, PO ETA before / after start, unknown ETA, other orders' hard holds, own hold
add-back, earlier line plans using stock first, window and status filters, tenant isolation, alert
natural key / severity / no-quantity evidence, flag-off behaviour, and the inventory + production permission
on the GET.
"""

from __future__ import annotations

import json
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient

from app.common import tenant_feature_keys as fk
from app.common.auth import create_access_token
from app.common.business_date import tenant_today
from app.database import get_db
from app.main import app
from app.models import ItemCategory, ItemUnit
from app.models.inventory import GrnQualityInspection
from app.models.mfg_planning import PEG_HARD, MfgMaterialSupplyPegging
from app.models.production import SewingLineStyleConfig
from app.modules.inventory.start_readiness_service import (
    DEFAULT_WINDOW_DAYS,
    MAX_WINDOW_DAYS,
    STATUS_AT_RISK,
    STATUS_NOT_ASSESSED,
    STATUS_READY,
    assess_start_readiness,
    clamp_window_days,
    urgency_severity,
)
from app.modules.merch.alert_rules import rule_material_short_before_line_start
from tests.go_live_fixtures import create_admin_tenant_with_user
from tests.merch_fixtures import create_merch_tenant_with_user
from tests.mfg_alloc_fixtures import (
    add_grn_line,
    add_item,
    add_order_bom,
    add_po,
    add_reservation,
    add_vendor,
    add_warehouse,
)
from tests.mfg_intel_fixtures import add_line, add_order, add_plan, add_style_with_ob


async def _tenant(db, *, flag: bool = True):
    tenant, user, _ = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {**(tenant.feature_flags or {}), fk.START_READINESS_ALERTS_V1: flag}
    cat = ItemCategory(tenant_id=tenant.id, category_code=f"C{uuid.uuid4().hex[:6]}", name="Mixed")
    unit = ItemUnit(tenant_id=tenant.id, unit_code=f"U{uuid.uuid4().hex[:6]}"[:8], name="Mtr")
    db.add_all([cat, unit])
    await db.flush()
    customer, style, _ = await add_style_with_ob(db, tenant, smv=None)
    return tenant, user, cat, unit, customer, style


async def _plan(db, tenant, cat, unit, customer, style, *, code, stock, per_piece, qty, start_in,
                 line_status: str | None = None):
    """One item, one order with a BOM of `per_piece` per piece, one line plan of `qty` starting in `start_in` days."""
    today = await tenant_today(db, tenant.id)
    item = await add_item(db, tenant, cat, unit, code, current_stock=Decimal(stock), safety_stock=Decimal("0"))
    order = await add_order(db, tenant, customer, style, status="CONFIRMED", qty=qty)
    await add_order_bom(db, tenant, order, [(item, per_piece)])
    line = await add_line(db, tenant, code=f"L{uuid.uuid4().hex[:4]}")
    config = await add_plan(db, tenant, line, start=today + timedelta(days=start_in), qty=str(qty), order=order, rs="FIRM_BOOKED")
    if line_status is not None:
        config.status = line_status
    await db.flush()
    return item, order, line, config


@pytest.mark.asyncio
async def test_flag_helpers_are_strict_and_not_default_on():
    assert fk.START_READINESS_ALERTS_V1 == "start_readiness_alerts_enabled"
    assert fk.START_READINESS_ALERTS_V1 not in fk.DEFAULT_ON_FEATURE_FLAGS
    for flags in (None, {}, {fk.START_READINESS_ALERTS_V1: False}, {fk.START_READINESS_ALERTS_V1: "true"}):
        assert fk.is_start_readiness_alerts_enabled(flags) is False
    assert fk.is_start_readiness_alerts_enabled({fk.START_READINESS_ALERTS_V1: True}) is True


def test_window_clamp_and_severity_are_defensive():
    assert clamp_window_days(True) == DEFAULT_WINDOW_DAYS
    assert clamp_window_days("abc") == DEFAULT_WINDOW_DAYS
    assert clamp_window_days(None) == DEFAULT_WINDOW_DAYS
    assert clamp_window_days(0) == 1
    assert clamp_window_days(9999) == MAX_WINDOW_DAYS
    assert clamp_window_days("21") == 21
    assert urgency_severity(3) == "high"
    assert urgency_severity(4) == "medium"


@pytest.mark.asyncio
async def test_short_without_cover_and_ready_with_a_po_before_start(db_session_integration):
    db = db_session_integration
    tenant, _u, cat, unit, customer, style = await _tenant(db)
    today = await tenant_today(db, tenant.id)
    # Need 100 pcs x 2 = 200, on hand 100: short by 100 with no PO.
    fab, _o, _l, _c = await _plan(db, tenant, cat, unit, customer, style, code="FAB", stock="100", per_piece="2", qty=100, start_in=5)
    out = await assess_start_readiness(db, tenant.id, window_days=14, today=today)
    assert len(out) == 1 and out[0].status == STATUS_AT_RISK
    short = out[0].short_items[0]
    assert short.item_id == fab.id
    assert short.shortfall == Decimal("100.0000")
    assert short.po_before_start is False

    # Add an approved PO of 150 arriving before the start: pool 250 >= 200, so ready.
    vendor = await add_vendor(db, tenant)
    await add_po(db, tenant, vendor, fab, "150", status="APPROVED", expected_date=today + timedelta(days=3))
    await db.flush()
    out = await assess_start_readiness(db, tenant.id, window_days=14, today=today)
    assert out[0].status == STATUS_READY
    assert out[0].short_items == []


@pytest.mark.asyncio
async def test_po_arriving_after_start_does_not_cover_and_is_reported(db_session_integration):
    db = db_session_integration
    tenant, _u, cat, unit, customer, style = await _tenant(db)
    today = await tenant_today(db, tenant.id)
    fab, _o, _l, _c = await _plan(db, tenant, cat, unit, customer, style, code="FAB", stock="0", per_piece="2", qty=100, start_in=5)
    vendor = await add_vendor(db, tenant)
    late_eta = today + timedelta(days=9)
    await add_po(db, tenant, vendor, fab, "200", status="APPROVED", expected_date=late_eta)
    await db.flush()
    out = await assess_start_readiness(db, tenant.id, window_days=14, today=today)
    short = out[0].short_items[0]
    assert out[0].status == STATUS_AT_RISK
    assert short.po_before_start is False
    assert short.earliest_po_after_start == late_eta


@pytest.mark.asyncio
async def test_unknown_eta_po_never_counts_as_cover(db_session_integration):
    db = db_session_integration
    tenant, _u, cat, unit, customer, style = await _tenant(db)
    today = await tenant_today(db, tenant.id)
    fab, _o, _l, _c = await _plan(db, tenant, cat, unit, customer, style, code="FAB", stock="0", per_piece="1", qty=50, start_in=4)
    vendor = await add_vendor(db, tenant)
    await add_po(db, tenant, vendor, fab, "500", status="APPROVED", expected_date=None)
    await db.flush()
    out = await assess_start_readiness(db, tenant.id, window_days=14, today=today)
    assert out[0].status == STATUS_AT_RISK
    assert out[0].short_items[0].shortfall == Decimal("50.0000")


@pytest.mark.asyncio
async def test_other_orders_hard_holds_reduce_pool_but_own_hold_does_not(db_session_integration):
    db = db_session_integration
    tenant, _u, cat, unit, customer, style = await _tenant(db)
    today = await tenant_today(db, tenant.id)
    fab, own_order, _l, _c = await _plan(db, tenant, cat, unit, customer, style, code="FAB", stock="100", per_piece="1", qty=80, start_in=5)
    other = await add_order(db, tenant, customer, style, status="CONFIRMED", qty=10)
    # Own hold of 60 is dedicated to this order; another order's hard hold of 30 is not available: free = 100 - 90 = 10.
    # Available for this line = own 60 + free 10 = 70; shortfall = 80 - 70 = 10.
    await add_reservation(db, tenant, fab, "60", status="HARD", order=own_order)
    await add_reservation(db, tenant, fab, "30", status="HARD", order=other)
    await db.flush()
    out = await assess_start_readiness(db, tenant.id, window_days=14, today=today)
    assert out[0].status == STATUS_AT_RISK
    assert out[0].short_items[0].available == Decimal("70.0000")
    assert out[0].short_items[0].shortfall == Decimal("10.0000")


@pytest.mark.asyncio
async def test_earlier_line_plan_uses_stock_first(db_session_integration):
    db = db_session_integration
    tenant, _u, cat, unit, customer, style = await _tenant(db)
    today = await tenant_today(db, tenant.id)
    # Shared item FAB (stock 250). Line A starts day 2 needs 200; line B starts day 6 needs 100.
    fab = await add_item(db, tenant, cat, unit, "FAB", current_stock=Decimal("250"), safety_stock=Decimal("0"))
    order_a = await add_order(db, tenant, customer, style, status="CONFIRMED", qty=200)
    order_b = await add_order(db, tenant, customer, style, status="CONFIRMED", qty=100)
    await add_order_bom(db, tenant, order_a, [(fab, "1")])
    await add_order_bom(db, tenant, order_b, [(fab, "1")])
    line_a = await add_line(db, tenant, code="LA")
    line_b = await add_line(db, tenant, code="LB")
    await add_plan(db, tenant, line_a, start=today + timedelta(days=2), qty="200", order=order_a, rs="FIRM_BOOKED")
    await add_plan(db, tenant, line_b, start=today + timedelta(days=6), qty="100", order=order_b, rs="FIRM_BOOKED")
    await db.flush()
    out = await assess_start_readiness(db, tenant.id, window_days=14, today=today)
    assert [r.line_code for r in out] == ["LA", "LB"]
    assert out[0].status == STATUS_READY
    assert out[1].status == STATUS_AT_RISK
    assert out[1].short_items[0].shortfall == Decimal("50.0000")


async def _hard_peg(db, tenant, order, item, po_line, qty: str):
    """Test helper: a HARD peg of `qty` PO-line supply to `order` (the production writer is the peg service)."""
    peg = MfgMaterialSupplyPegging(
        tenant_id=tenant.id,
        purchase_order_item_id=po_line.id,
        item_id=item.id,
        order_id=order.id,
        peg_kind=PEG_HARD,
        pegged_qty=Decimal(qty),
        status="ACTIVE",
    )
    db.add(peg)
    await db.flush()
    return peg


@pytest.mark.asyncio
async def test_processed_earlier_order_hold_is_not_double_counted(db_session_integration):
    """Earlier line A holds 100 and needs 100; later line B needs 100 of 200 on hand: B must be READY."""
    db = db_session_integration
    tenant, _u, cat, unit, customer, style = await _tenant(db)
    today = await tenant_today(db, tenant.id)
    fab = await add_item(db, tenant, cat, unit, "FAB", current_stock=Decimal("200"), safety_stock=Decimal("0"))
    order_a = await add_order(db, tenant, customer, style, status="CONFIRMED", qty=100)
    order_b = await add_order(db, tenant, customer, style, status="CONFIRMED", qty=100)
    await add_order_bom(db, tenant, order_a, [(fab, "1")])
    await add_order_bom(db, tenant, order_b, [(fab, "1")])
    line_a = await add_line(db, tenant, code="LA")
    line_b = await add_line(db, tenant, code="LB")
    await add_plan(db, tenant, line_a, start=today + timedelta(days=2), qty="100", order=order_a, rs="FIRM_BOOKED")
    await add_plan(db, tenant, line_b, start=today + timedelta(days=6), qty="100", order=order_b, rs="FIRM_BOOKED")
    await add_reservation(db, tenant, fab, "100", status="HARD", order=order_a)
    await db.flush()
    out = await assess_start_readiness(db, tenant.id, window_days=14, today=today)
    assert [r.status for r in out] == [STATUS_READY, STATUS_READY]


@pytest.mark.asyncio
async def test_earlier_short_order_does_not_take_a_later_orders_dedicated_hold(db_session_integration):
    """A (day 2, need 100, no hold) is short; B (day 6) holds all 100 on hand. A must not consume B's hold."""
    db = db_session_integration
    tenant, _u, cat, unit, customer, style = await _tenant(db)
    today = await tenant_today(db, tenant.id)
    fab = await add_item(db, tenant, cat, unit, "FAB", current_stock=Decimal("100"), safety_stock=Decimal("0"))
    order_a = await add_order(db, tenant, customer, style, status="CONFIRMED", qty=100)
    order_b = await add_order(db, tenant, customer, style, status="CONFIRMED", qty=100)
    await add_order_bom(db, tenant, order_a, [(fab, "1")])
    await add_order_bom(db, tenant, order_b, [(fab, "1")])
    line_a = await add_line(db, tenant, code="LA")
    line_b = await add_line(db, tenant, code="LB")
    await add_plan(db, tenant, line_a, start=today + timedelta(days=2), qty="100", order=order_a, rs="FIRM_BOOKED")
    await add_plan(db, tenant, line_b, start=today + timedelta(days=6), qty="100", order=order_b, rs="FIRM_BOOKED")
    await add_reservation(db, tenant, fab, "100", status="HARD", order=order_b)
    await db.flush()
    out = await assess_start_readiness(db, tenant.id, window_days=14, today=today)
    assert [r.status for r in out] == [STATUS_AT_RISK, STATUS_READY]
    assert out[0].short_items[0].shortfall == Decimal("100.0000")


@pytest.mark.asyncio
async def test_split_order_uses_its_own_hold_on_every_line_and_later_order_keeps_free_stock(db_session_integration):
    """Order A (hold 100) is planned on two lines (50 + 50); stock 150. B (need 50) gets the 50 that is free."""
    db = db_session_integration
    tenant, _u, cat, unit, customer, style = await _tenant(db)
    today = await tenant_today(db, tenant.id)
    fab = await add_item(db, tenant, cat, unit, "FAB", current_stock=Decimal("150"), safety_stock=Decimal("0"))
    order_a = await add_order(db, tenant, customer, style, status="CONFIRMED", qty=100)
    order_b = await add_order(db, tenant, customer, style, status="CONFIRMED", qty=50)
    await add_order_bom(db, tenant, order_a, [(fab, "1")])
    await add_order_bom(db, tenant, order_b, [(fab, "1")])
    line_1 = await add_line(db, tenant, code="L1")
    line_2 = await add_line(db, tenant, code="L2")
    line_3 = await add_line(db, tenant, code="L3")
    await add_plan(db, tenant, line_1, start=today + timedelta(days=2), qty="50", order=order_a, rs="FIRM_BOOKED")
    await add_plan(db, tenant, line_2, start=today + timedelta(days=4), qty="50", order=order_a, rs="FIRM_BOOKED")
    await add_plan(db, tenant, line_3, start=today + timedelta(days=6), qty="50", order=order_b, rs="FIRM_BOOKED")
    await add_reservation(db, tenant, fab, "100", status="HARD", order=order_a)
    await db.flush()
    out = await assess_start_readiness(db, tenant.id, window_days=14, today=today)
    assert [r.status for r in out] == [STATUS_READY, STATUS_READY, STATUS_READY]


@pytest.mark.asyncio
async def test_processed_order_hold_on_item_outside_its_bom_still_blocks_later_order(db_session_integration):
    """A's BOM is TRIM only but A holds 100 FAB. B needs 100 FAB on day 6 with 100 FAB on hand: B is short 100."""
    db = db_session_integration
    tenant, _u, cat, unit, customer, style = await _tenant(db)
    today = await tenant_today(db, tenant.id)
    fab = await add_item(db, tenant, cat, unit, "FAB", current_stock=Decimal("100"), safety_stock=Decimal("0"))
    trim = await add_item(db, tenant, cat, unit, "TRIM", current_stock=Decimal("0"), safety_stock=Decimal("0"))
    order_a = await add_order(db, tenant, customer, style, status="CONFIRMED", qty=10)
    order_b = await add_order(db, tenant, customer, style, status="CONFIRMED", qty=100)
    await add_order_bom(db, tenant, order_a, [(trim, "1")])
    await add_order_bom(db, tenant, order_b, [(fab, "1")])
    line_a = await add_line(db, tenant, code="LA")
    line_b = await add_line(db, tenant, code="LB")
    await add_plan(db, tenant, line_a, start=today + timedelta(days=2), qty="10", order=order_a, rs="FIRM_BOOKED")
    await add_plan(db, tenant, line_b, start=today + timedelta(days=6), qty="100", order=order_b, rs="FIRM_BOOKED")
    await add_reservation(db, tenant, fab, "100", status="HARD", order=order_a)
    await db.flush()
    out = await assess_start_readiness(db, tenant.id, window_days=14, today=today)
    assert out[1].status == STATUS_AT_RISK
    assert out[1].short_items[0].item_id == fab.id
    assert out[1].short_items[0].shortfall == Decimal("100.0000")


@pytest.mark.asyncio
async def test_peg_arriving_after_its_owner_start_does_not_leak_to_a_later_order(db_session_integration):
    """A's 100 PO peg arrives day 4 (after A's day-2 start). B (day 6) must not count it as free supply."""
    db = db_session_integration
    tenant, _u, cat, unit, customer, style = await _tenant(db)
    today = await tenant_today(db, tenant.id)
    fab = await add_item(db, tenant, cat, unit, "FAB", current_stock=Decimal("0"), safety_stock=Decimal("0"))
    order_a = await add_order(db, tenant, customer, style, status="CONFIRMED", qty=10)
    order_b = await add_order(db, tenant, customer, style, status="CONFIRMED", qty=50)
    await add_order_bom(db, tenant, order_a, [(fab, "1")])
    await add_order_bom(db, tenant, order_b, [(fab, "1")])
    line_a = await add_line(db, tenant, code="LA")
    line_b = await add_line(db, tenant, code="LB")
    await add_plan(db, tenant, line_a, start=today + timedelta(days=2), qty="10", order=order_a, rs="FIRM_BOOKED")
    await add_plan(db, tenant, line_b, start=today + timedelta(days=6), qty="50", order=order_b, rs="FIRM_BOOKED")
    vendor = await add_vendor(db, tenant)
    _po, po_line = await add_po(db, tenant, vendor, fab, "100", status="APPROVED", expected_date=today + timedelta(days=4))
    await _hard_peg(db, tenant, order_a, fab, po_line, "100")
    await db.flush()
    out = await assess_start_readiness(db, tenant.id, window_days=14, today=today)
    assert out[1].status == STATUS_AT_RISK
    assert out[1].short_items[0].shortfall == Decimal("50.0000")


@pytest.mark.asyncio
async def test_pending_qc_quantity_is_not_cover(db_session_integration):
    """PO 300 with 100 received and waiting for QC: cover is 200 (not 300); need 250 leaves a shortfall of 50."""
    db = db_session_integration
    tenant, _u, cat, unit, customer, style = await _tenant(db)
    today = await tenant_today(db, tenant.id)
    fab = await add_item(db, tenant, cat, unit, "FAB", current_stock=Decimal("0"), safety_stock=Decimal("0"))
    order = await add_order(db, tenant, customer, style, status="CONFIRMED", qty=250)
    await add_order_bom(db, tenant, order, [(fab, "1")])
    line = await add_line(db, tenant, code="LQ")
    await add_plan(db, tenant, line, start=today + timedelta(days=5), qty="250", order=order, rs="FIRM_BOOKED")
    quarantine = await add_warehouse(db, tenant, "Quarantine", quarantine=True)
    po, po_line = await add_po(db, tenant, await add_vendor(db, tenant), fab, "300", status="APPROVED", expected_date=today + timedelta(days=2))
    waiting = await add_grn_line(db, tenant, po, po_line, quarantine, received="100", accepted="0")
    db.add(
        GrnQualityInspection(
            tenant_id=tenant.id, grn_id=waiting.goods_receiving_id, grn_item_id=waiting.id,
            received_qty=Decimal("100"), status="PENDING",
        )
    )
    await db.flush()
    out = await assess_start_readiness(db, tenant.id, window_days=14, today=today)
    short = out[0].short_items[0]
    assert out[0].status == STATUS_AT_RISK
    assert short.shortfall == Decimal("50.0000")


async def _pending_qc_receipt(db, tenant, po, po_line, qty: str) -> None:
    """Test helper: `qty` received into quarantine and waiting for QC (not on hand, not usable)."""
    quarantine = await add_warehouse(db, tenant, "Quarantine", quarantine=True)
    waiting = await add_grn_line(db, tenant, po, po_line, quarantine, received=qty, accepted="0")
    db.add(
        GrnQualityInspection(
            tenant_id=tenant.id, grn_id=waiting.goods_receiving_id, grn_item_id=waiting.id,
            received_qty=Decimal(qty), status="PENDING",
        )
    )
    await db.flush()


@pytest.mark.asyncio
async def test_hold_larger_than_on_hand_is_not_backed_and_cannot_make_a_line_ready(db_session_integration):
    """On hand 0, order A holds 100 (not real stock). A's line needing 100 must be short 100, not READY."""
    db = db_session_integration
    tenant, _u, cat, unit, customer, style = await _tenant(db)
    today = await tenant_today(db, tenant.id)
    fab = await add_item(db, tenant, cat, unit, "FAB", current_stock=Decimal("0"), safety_stock=Decimal("0"))
    order_a = await add_order(db, tenant, customer, style, status="CONFIRMED", qty=100)
    await add_order_bom(db, tenant, order_a, [(fab, "1")])
    line = await add_line(db, tenant, code="LA")
    await add_plan(db, tenant, line, start=today + timedelta(days=2), qty="100", order=order_a, rs="FIRM_BOOKED")
    await add_reservation(db, tenant, fab, "100", status="HARD", order=order_a)
    await db.flush()
    out = await assess_start_readiness(db, tenant.id, window_days=14, today=today)
    assert out[0].status == STATUS_AT_RISK
    assert out[0].short_items[0].available == Decimal("0.0000")
    assert out[0].short_items[0].shortfall == Decimal("100.0000")


@pytest.mark.asyncio
async def test_two_orders_holds_larger_than_stock_are_backed_in_reservation_order(db_session_integration):
    """On hand 100. A (older hold) holds 80, B (newer) holds 80. A is READY; B is backed by only 20: short 60."""
    db = db_session_integration
    tenant, _u, cat, unit, customer, style = await _tenant(db)
    today = await tenant_today(db, tenant.id)
    fab = await add_item(db, tenant, cat, unit, "FAB", current_stock=Decimal("100"), safety_stock=Decimal("0"))
    order_a = await add_order(db, tenant, customer, style, status="CONFIRMED", qty=80)
    order_b = await add_order(db, tenant, customer, style, status="CONFIRMED", qty=80)
    await add_order_bom(db, tenant, order_a, [(fab, "1")])
    await add_order_bom(db, tenant, order_b, [(fab, "1")])
    line_a = await add_line(db, tenant, code="LA")
    line_b = await add_line(db, tenant, code="LB")
    await add_plan(db, tenant, line_a, start=today + timedelta(days=2), qty="80", order=order_a, rs="FIRM_BOOKED")
    await add_plan(db, tenant, line_b, start=today + timedelta(days=6), qty="80", order=order_b, rs="FIRM_BOOKED")
    await add_reservation(db, tenant, fab, "80", status="HARD", order=order_a)
    await add_reservation(db, tenant, fab, "80", status="HARD", order=order_b)
    await db.flush()
    out = await assess_start_readiness(db, tenant.id, window_days=14, today=today)
    assert out[0].status == STATUS_READY
    assert out[1].status == STATUS_AT_RISK
    assert out[1].short_items[0].shortfall == Decimal("60.0000")


@pytest.mark.asyncio
async def test_hold_without_order_is_free_stock_taken_away(db_session_integration):
    db = db_session_integration
    tenant, _u, cat, unit, customer, style = await _tenant(db)
    today = await tenant_today(db, tenant.id)
    fab = await add_item(db, tenant, cat, unit, "FAB", current_stock=Decimal("50"), safety_stock=Decimal("0"))
    order = await add_order(db, tenant, customer, style, status="CONFIRMED", qty=10)
    await add_order_bom(db, tenant, order, [(fab, "1")])
    line = await add_line(db, tenant, code="LN")
    await add_plan(db, tenant, line, start=today + timedelta(days=3), qty="10", order=order, rs="FIRM_BOOKED")
    await add_reservation(db, tenant, fab, "50", status="HARD", order=None)
    await db.flush()
    out = await assess_start_readiness(db, tenant.id, window_days=14, today=today)
    assert out[0].status == STATUS_AT_RISK
    assert out[0].short_items[0].shortfall == Decimal("10.0000")


@pytest.mark.asyncio
async def test_two_orders_pegged_to_one_pending_qc_line_cannot_both_be_covered(db_session_integration):
    """PO 100 with 40 pending QC: supply 60. A and B each peg 50. Only 60 is real: A ready, B short 40."""
    db = db_session_integration
    tenant, _u, cat, unit, customer, style = await _tenant(db)
    today = await tenant_today(db, tenant.id)
    fab = await add_item(db, tenant, cat, unit, "FAB", current_stock=Decimal("0"), safety_stock=Decimal("0"))
    order_a = await add_order(db, tenant, customer, style, status="CONFIRMED", qty=50)
    order_b = await add_order(db, tenant, customer, style, status="CONFIRMED", qty=50)
    await add_order_bom(db, tenant, order_a, [(fab, "1")])
    await add_order_bom(db, tenant, order_b, [(fab, "1")])
    line_a = await add_line(db, tenant, code="LA")
    line_b = await add_line(db, tenant, code="LB")
    await add_plan(db, tenant, line_a, start=today + timedelta(days=4), qty="50", order=order_a, rs="FIRM_BOOKED")
    await add_plan(db, tenant, line_b, start=today + timedelta(days=6), qty="50", order=order_b, rs="FIRM_BOOKED")
    vendor = await add_vendor(db, tenant)
    po, po_line = await add_po(db, tenant, vendor, fab, "100", status="APPROVED", expected_date=today + timedelta(days=2))
    await _pending_qc_receipt(db, tenant, po, po_line, "40")
    await _hard_peg(db, tenant, order_a, fab, po_line, "50")
    await _hard_peg(db, tenant, order_b, fab, po_line, "50")
    await db.flush()
    out = await assess_start_readiness(db, tenant.id, window_days=14, today=today)
    assert out[0].status == STATUS_READY
    assert out[1].status == STATUS_AT_RISK
    assert out[1].short_items[0].shortfall == Decimal("40.0000")


@pytest.mark.asyncio
async def test_zero_supply_po_line_is_skipped_for_next_eta(db_session_integration):
    """PO1 (day 7) is entirely waiting for QC, so it has no supply. The next real ETA is PO2 (day 12)."""
    db = db_session_integration
    tenant, _u, cat, unit, customer, style = await _tenant(db)
    today = await tenant_today(db, tenant.id)
    fab = await add_item(db, tenant, cat, unit, "FAB", current_stock=Decimal("0"), safety_stock=Decimal("0"))
    order = await add_order(db, tenant, customer, style, status="CONFIRMED", qty=10)
    await add_order_bom(db, tenant, order, [(fab, "1")])
    line = await add_line(db, tenant, code="LZ")
    await add_plan(db, tenant, line, start=today + timedelta(days=3), qty="10", order=order, rs="FIRM_BOOKED")
    vendor = await add_vendor(db, tenant)
    po1, line1 = await add_po(db, tenant, vendor, fab, "100", status="APPROVED", expected_date=today + timedelta(days=7))
    await _pending_qc_receipt(db, tenant, po1, line1, "100")
    await add_po(db, tenant, vendor, fab, "200", status="APPROVED", expected_date=today + timedelta(days=12))
    await db.flush()
    out = await assess_start_readiness(db, tenant.id, window_days=14, today=today)
    short = out[0].short_items[0]
    assert short.shortfall == Decimal("10.0000")
    assert short.earliest_po_after_start == today + timedelta(days=12)


@pytest.mark.asyncio
async def test_cross_tenant_pegs_cannot_take_this_tenants_po_supply(db_session_integration):
    """Tenant 1 has no stock; its PO (100, day 1) covers need 80. Foreign pegs on that PO must not count.

    Each foreign peg row would reduce the free supply (AT_RISK) if its tenant or order filter regressed:
    (a) a tenant-2 peg row on the tenant-1 PO line (MfgMaterialSupplyPegging.tenant_id filter);
    (b) a tenant-1 peg row whose order belongs to tenant 2 (Order.tenant_id join in load_effective_pegs).
    """
    db = db_session_integration
    t1, _u1, cat1, unit1, c1, s1 = await _tenant(db)
    t2, _u2, _cat2, _unit2, c2, s2 = await _tenant(db)
    today = await tenant_today(db, t1.id)
    fab1 = await add_item(db, t1, cat1, unit1, "FAB", current_stock=Decimal("0"), safety_stock=Decimal("0"))
    order1 = await add_order(db, t1, c1, s1, status="CONFIRMED", qty=80)
    await add_order_bom(db, t1, order1, [(fab1, "1")])
    line1 = await add_line(db, t1, code="T1")
    await add_plan(db, t1, line1, start=today + timedelta(days=3), qty="80", order=order1, rs="FIRM_BOOKED")
    foreign_order = await add_order(db, t2, c2, s2, status="CONFIRMED", qty=10)
    vendor1 = await add_vendor(db, t1)
    _po1, po1_line = await add_po(db, t1, vendor1, fab1, "100", status="APPROVED", expected_date=today + timedelta(days=1))
    await _hard_peg(db, t2, foreign_order, fab1, po1_line, "100")  # (a) tenant-2 row
    await _hard_peg(db, t1, foreign_order, fab1, po1_line, "100")  # (b) tenant-1 row, tenant-2 order
    await db.flush()
    out = await assess_start_readiness(db, t1.id, window_days=14, today=today)
    assert out[0].status == STATUS_READY
    assert out[0].short_items == []


@pytest.mark.asyncio
async def test_cross_tenant_holds_cannot_reduce_this_tenants_stock(db_session_integration):
    """Tenant 1 has 100 on hand and needs 80. Foreign holds (any order link) must not reduce that stock.

    Each foreign hold would make the line AT_RISK if its filter regressed:
    (a) a tenant-2 hold on a tenant-1 item with no order (StockReservation.tenant_id filter);
    (b) a tenant-2 hold on a tenant-1 item with a tenant-2 order (order tenant join);
    (c) a tenant-1 hold whose order belongs to tenant 2 (order tenant join).
    """
    db = db_session_integration
    t1, _u1, cat1, unit1, c1, s1 = await _tenant(db)
    t2, _u2, _cat2, _unit2, c2, s2 = await _tenant(db)
    today = await tenant_today(db, t1.id)
    fab1 = await add_item(db, t1, cat1, unit1, "FAB", current_stock=Decimal("100"), safety_stock=Decimal("0"))
    order1 = await add_order(db, t1, c1, s1, status="CONFIRMED", qty=80)
    await add_order_bom(db, t1, order1, [(fab1, "1")])
    line1 = await add_line(db, t1, code="T1")
    await add_plan(db, t1, line1, start=today + timedelta(days=3), qty="80", order=order1, rs="FIRM_BOOKED")
    foreign_order = await add_order(db, t2, c2, s2, status="CONFIRMED", qty=10)
    await add_reservation(db, t2, fab1, "100", status="HARD", order=None)  # (a)
    await add_reservation(db, t2, fab1, "100", status="HARD", order=foreign_order)  # (b)
    await add_reservation(db, t1, fab1, "100", status="HARD", order=foreign_order)  # (c)
    await db.flush()
    out = await assess_start_readiness(db, t1.id, window_days=14, today=today)
    assert out[0].status == STATUS_READY
    assert out[0].short_items == []


@pytest.mark.asyncio
async def test_overdue_po_is_not_cover_until_its_date_is_refreshed(db_session_integration):
    """A PO whose expected date is already past is late: it is not counted as cover (conservative)."""
    db = db_session_integration
    tenant, _u, cat, unit, customer, style = await _tenant(db)
    today = await tenant_today(db, tenant.id)
    fab = await add_item(db, tenant, cat, unit, "FAB", current_stock=Decimal("0"), safety_stock=Decimal("0"))
    order = await add_order(db, tenant, customer, style, status="CONFIRMED", qty=10)
    await add_order_bom(db, tenant, order, [(fab, "1")])
    line = await add_line(db, tenant, code="LO")
    await add_plan(db, tenant, line, start=today + timedelta(days=3), qty="10", order=order, rs="FIRM_BOOKED")
    vendor = await add_vendor(db, tenant)
    await add_po(db, tenant, vendor, fab, "50", status="APPROVED", expected_date=today - timedelta(days=2))
    await db.flush()
    out = await assess_start_readiness(db, tenant.id, window_days=14, today=today)
    assert out[0].status == STATUS_AT_RISK
    assert out[0].short_items[0].shortfall == Decimal("10.0000")
    assert out[0].short_items[0].po_before_start is False


@pytest.mark.asyncio
async def test_shortfall_uses_clamped_available_when_pool_is_negative(db_session_integration):
    """Another order holds 100 of 50 on hand; a need of 30 has 0 available, so the shortfall is 30 (not 80)."""
    db = db_session_integration
    tenant, _u, cat, unit, customer, style = await _tenant(db)
    today = await tenant_today(db, tenant.id)
    fab, _o, _l, _c = await _plan(db, tenant, cat, unit, customer, style, code="FAB", stock="50", per_piece="1", qty=30, start_in=4)
    other = await add_order(db, tenant, customer, style, status="CONFIRMED", qty=10)
    await add_reservation(db, tenant, fab, "100", status="HARD", order=other)
    await db.flush()
    out = await assess_start_readiness(db, tenant.id, window_days=14, today=today)
    short = out[0].short_items[0]
    assert short.available == Decimal("0.0000")
    assert short.shortfall == Decimal("30.0000")


@pytest.mark.asyncio
async def test_hard_peg_of_other_unprocessed_order_removes_po_cover(db_session_integration):
    """A PO of 100 arrives before the start but is pegged to another order: it does not cover this line."""
    db = db_session_integration
    tenant, _u, cat, unit, customer, style = await _tenant(db)
    today = await tenant_today(db, tenant.id)
    fab = await add_item(db, tenant, cat, unit, "FAB", current_stock=Decimal("0"), safety_stock=Decimal("0"))
    order_x = await add_order(db, tenant, customer, style, status="CONFIRMED", qty=50)
    other = await add_order(db, tenant, customer, style, status="CONFIRMED", qty=10)
    await add_order_bom(db, tenant, order_x, [(fab, "1")])
    line = await add_line(db, tenant, code="LX")
    await add_plan(db, tenant, line, start=today + timedelta(days=4), qty="50", order=order_x, rs="FIRM_BOOKED")
    vendor = await add_vendor(db, tenant)
    _po, po_line = await add_po(db, tenant, vendor, fab, "100", status="APPROVED", expected_date=today + timedelta(days=2))
    await _hard_peg(db, tenant, other, fab, po_line, "100")
    await db.flush()
    out = await assess_start_readiness(db, tenant.id, window_days=14, today=today)
    assert out[0].status == STATUS_AT_RISK
    assert out[0].short_items[0].shortfall == Decimal("50.0000")


@pytest.mark.asyncio
async def test_own_hard_peg_does_not_reduce_own_po_cover(db_session_integration):
    db = db_session_integration
    tenant, _u, cat, unit, customer, style = await _tenant(db)
    today = await tenant_today(db, tenant.id)
    fab = await add_item(db, tenant, cat, unit, "FAB", current_stock=Decimal("0"), safety_stock=Decimal("0"))
    order_x = await add_order(db, tenant, customer, style, status="CONFIRMED", qty=50)
    await add_order_bom(db, tenant, order_x, [(fab, "1")])
    line = await add_line(db, tenant, code="LX")
    await add_plan(db, tenant, line, start=today + timedelta(days=4), qty="50", order=order_x, rs="FIRM_BOOKED")
    vendor = await add_vendor(db, tenant)
    _po, po_line = await add_po(db, tenant, vendor, fab, "100", status="APPROVED", expected_date=today + timedelta(days=2))
    await _hard_peg(db, tenant, order_x, fab, po_line, "100")
    await db.flush()
    out = await assess_start_readiness(db, tenant.id, window_days=14, today=today)
    assert out[0].status == STATUS_READY


@pytest.mark.asyncio
async def test_po_eta_equal_to_start_date_counts_as_cover(db_session_integration):
    db = db_session_integration
    tenant, _u, cat, unit, customer, style = await _tenant(db)
    today = await tenant_today(db, tenant.id)
    fab, _o, _l, config = await _plan(db, tenant, cat, unit, customer, style, code="FAB", stock="0", per_piece="1", qty=40, start_in=5)
    vendor = await add_vendor(db, tenant)
    await add_po(db, tenant, vendor, fab, "40", status="APPROVED", expected_date=config.start_date)
    await db.flush()
    out = await assess_start_readiness(db, tenant.id, window_days=14, today=today)
    assert out[0].status == STATUS_READY


@pytest.mark.asyncio
async def test_requirement_scales_with_planned_qty_not_order_qty(db_session_integration):
    """Order 100 pcs x 2 per piece; the line plans only 50 pcs, so the need is 100 (not 200)."""
    db = db_session_integration
    tenant, _u, cat, unit, customer, style = await _tenant(db)
    today = await tenant_today(db, tenant.id)
    fab = await add_item(db, tenant, cat, unit, "FAB", current_stock=Decimal("100"), safety_stock=Decimal("0"))
    order = await add_order(db, tenant, customer, style, status="CONFIRMED", qty=100)
    await add_order_bom(db, tenant, order, [(fab, "2")])
    line = await add_line(db, tenant, code="LS")
    await add_plan(db, tenant, line, start=today + timedelta(days=3), qty="50", order=order, rs="FIRM_BOOKED")
    await db.flush()
    out = await assess_start_readiness(db, tenant.id, window_days=14, today=today)
    assert out[0].status == STATUS_READY
    assert out[0].short_items == []


@pytest.mark.asyncio
async def test_window_status_and_zero_qty_filters(db_session_integration):
    db = db_session_integration
    tenant, _u, cat, unit, customer, style = await _tenant(db)
    today = await tenant_today(db, tenant.id)
    _fab, _o1, _l1, far = await _plan(db, tenant, cat, unit, customer, style, code="F1", stock="0", per_piece="1", qty=10, start_in=20)
    _fab2, _o2, _l2, done = await _plan(db, tenant, cat, unit, customer, style, code="F2", stock="0", per_piece="1", qty=10, start_in=3, line_status="completed")
    _fab3, _o3, _l3, past = await _plan(db, tenant, cat, unit, customer, style, code="F3", stock="0", per_piece="1", qty=10, start_in=-2)
    _fab4, _o4, _l4, zero = await _plan(db, tenant, cat, unit, customer, style, code="F4", stock="0", per_piece="1", qty=0, start_in=4)
    out = await assess_start_readiness(db, tenant.id, window_days=14, today=today)
    ids = {r.config_id for r in out}
    assert far.id not in ids and done.id not in ids and past.id not in ids and zero.id not in ids


@pytest.mark.asyncio
async def test_line_plan_without_bom_is_not_assessed(db_session_integration):
    db = db_session_integration
    tenant, _u, cat, unit, customer, style = await _tenant(db)
    today = await tenant_today(db, tenant.id)
    order = await add_order(db, tenant, customer, style, status="CONFIRMED", qty=10)
    line = await add_line(db, tenant, code="LX")
    await add_plan(db, tenant, line, start=today + timedelta(days=3), qty="10", order=order, rs="FIRM_BOOKED")
    await db.flush()
    out = await assess_start_readiness(db, tenant.id, window_days=14, today=today)
    assert out[0].status == STATUS_NOT_ASSESSED
    assert out[0].reason == "NO_ACTIVE_BOM"
    assert out[0].short_items == []


@pytest.mark.asyncio
async def test_tenant_isolation_in_assessment_and_alert(db_session_integration):
    db = db_session_integration
    t1, _u1, cat1, unit1, c1, s1 = await _tenant(db, flag=True)
    t2, _u2, cat2, unit2, c2, s2 = await _tenant(db, flag=True)
    today = await tenant_today(db, t1.id)
    await _plan(db, t1, cat1, unit1, c1, s1, code="T1", stock="0", per_piece="1", qty=10, start_in=3)
    out_t2 = await assess_start_readiness(db, t2.id, window_days=14, today=today)
    assert out_t2 == []
    alerts_t2 = await rule_material_short_before_line_start(db, t2.id, None)
    assert alerts_t2 == []


@pytest.mark.asyncio
async def test_alert_natural_key_severity_and_no_quantities_in_evidence(db_session_integration):
    db = db_session_integration
    tenant, _u, cat, unit, customer, style = await _tenant(db, flag=True)
    today = await tenant_today(db, tenant.id)
    fab, order, line, config = await _plan(db, tenant, cat, unit, customer, style, code="FAB", stock="0", per_piece="1", qty=40, start_in=2)
    alerts = await rule_material_short_before_line_start(db, tenant.id, None)
    assert len(alerts) == 1
    alert = alerts[0]
    assert alert["natural_key"] == f"mat_short:{config.id}:{fab.id}"
    assert alert["severity"] == "high"
    assert alert["entity_type"] == "order" and alert["entity_id"] == order.id
    evidence_text = json.dumps(alert["evidence_json"])
    assert "shortfall" not in evidence_text and "required" not in evidence_text and "available" not in evidence_text
    assert alert["evidence_json"]["facts"]["days_to_start"] == 2


@pytest.mark.asyncio
async def test_alert_severity_medium_when_start_is_further_away(db_session_integration):
    db = db_session_integration
    tenant, _u, cat, unit, customer, style = await _tenant(db, flag=True)
    await _plan(db, tenant, cat, unit, customer, style, code="FAB", stock="0", per_piece="1", qty=40, start_in=9)
    alerts = await rule_material_short_before_line_start(db, tenant.id, {"window_days": True})
    assert len(alerts) == 1 and alerts[0]["severity"] == "medium"


@pytest.mark.asyncio
async def test_alert_rule_returns_nothing_when_flag_is_off(db_session_integration):
    db = db_session_integration
    tenant, _u, cat, unit, customer, style = await _tenant(db, flag=False)
    await _plan(db, tenant, cat, unit, customer, style, code="FAB", stock="0", per_piece="1", qty=40, start_in=2)
    assert await rule_material_short_before_line_start(db, tenant.id, None) == []


@pytest.mark.asyncio
async def test_http_get_flag_off_returns_disabled_and_flag_on_returns_lines(db_session_integration):
    db = db_session_integration
    tenant, user, cat, unit, customer, style = await _tenant(db, flag=False)
    await _plan(db, tenant, cat, unit, customer, style, code="FAB", stock="0", per_piece="1", qty=40, start_in=2)
    await db.flush()

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        token = create_access_token(user.id, tenant_id=tenant.id, session_version=user.auth_session_version)
        headers = {"Authorization": f"Bearer {token}", "X-Tenant-Id": str(tenant.id)}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            off = await ac.get("/api/v1/inventory/start-readiness", headers=headers)
            assert off.status_code == 200
            assert off.json()["enabled"] is False
            assert off.json()["line_plans"] == []

            tenant.feature_flags = {**tenant.feature_flags, fk.START_READINESS_ALERTS_V1: True}
            await db.flush()
            on = await ac.get("/api/v1/inventory/start-readiness?days=14", headers=headers)
            assert on.status_code == 200
            body = on.json()
            assert body["enabled"] is True
            assert len(body["line_plans"]) == 1
            assert body["line_plans"][0]["status"] == STATUS_AT_RISK
            assert body["line_plans"][0]["short_items"][0]["item_code"].startswith("FAB-")

            bad = await ac.get("/api/v1/inventory/start-readiness?days=999", headers=headers)
            assert bad.status_code == 422
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_http_get_needs_production_planning_read_in_enforce_mode(db_session_integration):
    db = db_session_integration
    tenant, user, role = await create_merch_tenant_with_user(db, permissions={"inventory.access": True})
    tenant.feature_flags = {
        **(tenant.feature_flags or {}),
        fk.START_READINESS_ALERTS_V1: True,
        fk.RBAC_ENFORCEMENT: "enforce",
    }
    await db.flush()

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        token = create_access_token(user.id, tenant_id=tenant.id, session_version=user.auth_session_version)
        headers = {"Authorization": f"Bearer {token}", "X-Tenant-Id": str(tenant.id)}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            denied = await ac.get("/api/v1/inventory/start-readiness", headers=headers)
            assert denied.status_code == 403
            role.permissions = {**(role.permissions or {}), "production.planning.read": True}
            await db.flush()
            allowed = await ac.get("/api/v1/inventory/start-readiness", headers=headers)
            assert allowed.status_code == 200
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_http_get_denies_planning_reader_without_inventory_access(db_session_integration):
    """The other half of the pair: planning read granted, inventory.access explicitly denied -> 403."""
    db = db_session_integration
    tenant, user, role = await create_merch_tenant_with_user(db, permissions={"inventory.access": True})
    tenant.feature_flags = {
        **(tenant.feature_flags or {}),
        fk.START_READINESS_ALERTS_V1: True,
        fk.RBAC_ENFORCEMENT: "enforce",
    }
    role.permissions = {"inventory.access": False, "production.planning.read": True}
    await db.flush()

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        token = create_access_token(user.id, tenant_id=tenant.id, session_version=user.auth_session_version)
        headers = {"Authorization": f"Bearer {token}", "X-Tenant-Id": str(tenant.id)}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            denied = await ac.get("/api/v1/inventory/start-readiness", headers=headers)
            assert denied.status_code == 403
    finally:
        app.dependency_overrides.pop(get_db, None)

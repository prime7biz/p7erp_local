"""P1-7 dead-stock action list (dead_stock_actions_v1, strict OFF). Read-only rules on the stock aging report.

Covers: the rule table (old + never issued, old + idle, moving stock excluded, young excluded, open hard demand
covering the item excluded, tentative demand ignored), totals by action, tenant isolation, flag off, permission
denied in enforce mode, and day-range validation.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient

from app.common import tenant_feature_keys as fk
from app.common.auth import create_access_token
from app.database import get_db
from app.main import app
from app.models import Item, ItemCategory, ItemUnit
from app.models.inventory import StockBatch, StockMovement, Warehouse
from app.modules.inventory import dead_stock_action_service as svc
from app.modules.inventory.dead_stock_action_service import (
    ACTION_PLAN,
    ACTION_REVIEW,
    build_dead_stock_actions,
    clamp_days,
)
from app.modules.inventory.reservation_service import KIND_HARD_ATP, KIND_TENTATIVE, STATUS_ACTIVE, EffectiveHold
from tests.merch_fixtures import create_merch_tenant_with_user
from tests.mfg_alloc_fixtures import add_reservation


async def _build_stock(db, tenant) -> dict:
    """One warehouse, one unit/category and six items with one batch each (A-F). Returns a dict by label."""
    slug = uuid.uuid4().hex[:8]
    cat = ItemCategory(tenant_id=tenant.id, category_code=f"C{slug}"[:10], name="Yarn")
    db.add(cat)
    await db.flush()
    unit = ItemUnit(tenant_id=tenant.id, unit_code=f"U{slug}"[:8], name="Kg")
    db.add(unit)
    await db.flush()
    wh = Warehouse(tenant_id=tenant.id, warehouse_code=f"W{slug}"[:10], name="Store", is_store=True)
    db.add(wh)
    await db.flush()
    items: dict[str, Item] = {}
    for label in ("A", "B", "C", "D", "E", "F"):
        it = Item(
            tenant_id=tenant.id,
            item_code=f"{label}-{slug}"[:20],
            name=f"Item {label}",
            category_id=cat.id,
            unit_id=unit.id,
            default_cost=Decimal("10"),
            avg_cost=Decimal("10"),
            default_warehouse_id=wh.id,
            reorder_qty=Decimal("5"),
        )
        db.add(it)
        items[label] = it
    await db.flush()

    now = datetime.utcnow()
    spec = {"A": 400, "B": 100, "C": 100, "D": 400, "E": 20, "F": 120}
    batches: dict[str, StockBatch] = {}
    for label, days_old in spec.items():
        qty = Decimal("25")
        b = StockBatch(
            tenant_id=tenant.id,
            stock_item_id=items[label].id,
            batch_number=f"{label}-{uuid.uuid4().hex[:6]}",
            current_qty=qty,
            cost_per_unit=Decimal("10"),
            godown_id=wh.id,
            status="ACTIVE",
            created_at=now - timedelta(days=days_old),
        )
        db.add(b)
        batches[label] = b
    await db.flush()

    today = date.today()
    # B moved 10 days ago; F last moved 120 days ago; A, C, D, E never issued.
    db.add(
        StockMovement(
            tenant_id=tenant.id,
            item_id=items["B"].id,
            warehouse_id=wh.id,
            movement_type="OUT",
            quantity=Decimal("1"),
            movement_date=today - timedelta(days=10),
        )
    )
    db.add(
        StockMovement(
            tenant_id=tenant.id,
            item_id=items["F"].id,
            warehouse_id=wh.id,
            movement_type="OUT",
            quantity=Decimal("1"),
            movement_date=today - timedelta(days=120),
        )
    )
    await db.flush()
    return {"items": items, "warehouse": wh, "batches": batches}


def _hold(item_id: int, qty: str, category: str = "hard") -> EffectiveHold:
    return EffectiveHold(
        reservation_id=1,
        item_id=item_id,
        order_id=None,
        bom_item_id=None,
        warehouse_id=None,
        category=category,
        reserved_qty=Decimal(qty),
        consumed_qty=Decimal("0"),
        effective_qty=Decimal(qty),
    )


def _fake_holds(item_by_label: dict[str, Item], *, covered_label: str = "D"):
    """Hard demand 50 on D (on-hand 25 => covered). Tentative 999 on A must NOT count as demand."""

    async def _load(db, tenant_id, item_ids, **kwargs):
        assert tenant_id is not None
        return [
            _hold(item_by_label[covered_label].id, "50", "hard"),
            _hold(item_by_label["A"].id, "999", "tentative"),
        ]

    return _load


def test_clamp_days_keeps_inside_range_and_falls_back():
    assert clamp_days("abc", 90) == 90
    assert clamp_days(None, 90) == 90
    assert clamp_days(5, 90) == 30
    assert clamp_days(9999, 90) == 365
    assert clamp_days(120, 90) == 120


def test_action_table_is_fixed_and_labelled():
    assert svc.ACTION_META[ACTION_REVIEW]["severity"] == "high"
    assert svc.ACTION_META[ACTION_PLAN]["severity"] == "medium"
    assert svc.SEVERE_DAYS == 180


@pytest.mark.asyncio
async def test_rules_list_only_idle_old_stock_with_the_right_action(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, _user, _role = await create_merch_tenant_with_user(db, permissions={"inventory.access": True})
    stock = await _build_stock(db, tenant)
    items = stock["items"]
    monkeypatch.setattr(svc, "load_effective_holds", _fake_holds(items))

    report = await build_dead_stock_actions(db, tenant.id, aging_days=90, idle_days=90)

    got = {(r["item_code"][:1], r["action_code"]) for r in report["rows"]}
    # A: 400 days, never issued, tentative demand ignored -> REVIEW
    # C: 100 days, never issued -> PLAN
    # F: 120 days, last issued 120 days ago -> PLAN
    # B moved 10 days ago (moving), D is covered by hard demand, E is too young.
    assert got == {("A", ACTION_REVIEW), ("C", ACTION_PLAN), ("F", ACTION_PLAN)}
    assert report["items_covered_by_demand"] == 1
    by_code = {r["item_code"][:1]: r for r in report["rows"]}
    assert by_code["A"]["never_issued"] is True
    assert by_code["A"]["last_outflow_date"] is None
    assert by_code["A"]["open_hard_demand_qty"] == "0.0000"
    assert by_code["F"]["never_issued"] is False
    assert 119 <= by_code["F"]["days_since_outflow"] <= 121
    assert by_code["A"]["link"] == "/app/inventory/stock-aging"


@pytest.mark.asyncio
async def test_totals_by_action_match_the_rows(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, _user, _role = await create_merch_tenant_with_user(db, permissions={"inventory.access": True})
    stock = await _build_stock(db, tenant)
    monkeypatch.setattr(svc, "load_effective_holds", _fake_holds(stock["items"]))

    report = await build_dead_stock_actions(db, tenant.id, aging_days=90, idle_days=90)

    assert report["row_count"] == len(report["rows"]) == 3
    assert report["truncated"] is False
    counts = {x["action_code"]: x["row_count"] for x in report["by_action"]}
    assert counts == {ACTION_REVIEW: 1, ACTION_PLAN: 2}
    assert Decimal(report["total_value"]) == sum((Decimal(r["value"]) for r in report["rows"]), Decimal("0"))


@pytest.mark.asyncio
async def test_other_tenant_stock_is_never_listed(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, _user, _role = await create_merch_tenant_with_user(db, permissions={"inventory.access": True})
    other, _ou, _or = await create_merch_tenant_with_user(db, permissions={"inventory.access": True})
    mine = await _build_stock(db, tenant)
    theirs = await _build_stock(db, other)
    monkeypatch.setattr(svc, "load_effective_holds", _fake_holds(mine["items"]))

    report = await build_dead_stock_actions(db, tenant.id, aging_days=90, idle_days=90)

    listed_batches = {r["batch_id"] for r in report["rows"]}
    other_batch_ids = {b.id for b in theirs["batches"].values()}
    assert listed_batches.isdisjoint(other_batch_ids)
    assert listed_batches  # my own stock is still listed, so the check is not vacuous


@pytest.mark.asyncio
async def test_real_reservations_cover_demand_and_tentative_does_not(db_session_integration):
    """No mocks: a real hard hold (ACTIVE + HARD_ATP) covers item D; a real tentative hold on A is ignored."""
    db = db_session_integration
    tenant, _user, _role = await create_merch_tenant_with_user(db, permissions={"inventory.access": True})
    stock = await _build_stock(db, tenant)
    items = stock["items"]
    await add_reservation(db, tenant, items["D"], "50", status=STATUS_ACTIVE, kind=KIND_HARD_ATP)
    await add_reservation(db, tenant, items["A"], "999", status=STATUS_ACTIVE, kind=KIND_TENTATIVE)

    report = await build_dead_stock_actions(db, tenant.id, aging_days=90, idle_days=90)

    codes = {r["item_code"][:1] for r in report["rows"]}
    assert "D" not in codes  # covered by the real hard hold
    assert codes == {"A", "C", "F"}  # tentative hold on A does not hide it
    assert report["items_covered_by_demand"] == 1
    by_code = {r["item_code"][:1]: r for r in report["rows"]}
    assert by_code["A"]["open_hard_demand_qty"] == "0.0000"


@pytest.mark.asyncio
async def test_http_off_when_the_stock_aging_switch_is_off(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, user, _role = await create_merch_tenant_with_user(db, permissions={"inventory.access": True})
    await _build_stock(db, tenant)
    tenant.feature_flags = {
        **(tenant.feature_flags or {}),
        fk.DEAD_STOCK_ACTIONS_V1: True,
        fk.STOCK_AGING_ENABLED: False,
    }
    await db.flush()

    async def _must_not_run(*a, **k):
        raise AssertionError("build must not run while the stock aging switch is off")

    monkeypatch.setattr(svc, "build_dead_stock_actions", _must_not_run)
    r = await _call(db, tenant, user)
    assert r.status_code == 200
    assert r.json()["enabled"] is False


@pytest.mark.asyncio
async def test_no_old_stock_returns_an_empty_list(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, _user, _role = await create_merch_tenant_with_user(db, permissions={"inventory.access": True})

    async def _no_holds(db_, tenant_id, item_ids, **kwargs):
        return []

    monkeypatch.setattr(svc, "load_effective_holds", _no_holds)
    report = await build_dead_stock_actions(db, tenant.id, aging_days=90, idle_days=90)
    assert report["row_count"] == 0
    assert report["rows"] == []
    assert [x["row_count"] for x in report["by_action"]] == [0, 0]


async def _call(db, tenant, user, query: str = ""):
    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        token = create_access_token(user.id, tenant_id=user.tenant_id, session_version=user.auth_session_version)
        headers = {"Authorization": f"Bearer {token}", "X-Tenant-Id": str(tenant.id)}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            return await ac.get(f"/api/v1/inventory/reports/dead-stock-actions{query}", headers=headers)
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_http_flag_off_returns_disabled_without_computing(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, user, _role = await create_merch_tenant_with_user(db, permissions={"inventory.access": True})
    await _build_stock(db, tenant)

    async def _must_not_run(*a, **k):
        raise AssertionError("build must not run while the flag is off")

    monkeypatch.setattr(svc, "build_dead_stock_actions", _must_not_run)
    r = await _call(db, tenant, user)
    assert r.status_code == 200
    body = r.json()
    assert body["enabled"] is False
    assert body["rows"] == []


@pytest.mark.asyncio
async def test_http_flag_on_returns_rows(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, user, _role = await create_merch_tenant_with_user(db, permissions={"inventory.access": True})
    stock = await _build_stock(db, tenant)
    monkeypatch.setattr(svc, "load_effective_holds", _fake_holds(stock["items"]))
    tenant.feature_flags = {**(tenant.feature_flags or {}), fk.DEAD_STOCK_ACTIONS_V1: True}
    await db.flush()

    r = await _call(db, tenant, user, "?aging_days=90&idle_days=90")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["enabled"] is True
    assert body["row_count"] == 3
    assert {x["action_code"] for x in body["rows"]} == {ACTION_REVIEW, ACTION_PLAN}


@pytest.mark.asyncio
async def test_http_day_range_is_validated(db_session_integration):
    db = db_session_integration
    tenant, user, _role = await create_merch_tenant_with_user(db, permissions={"inventory.access": True})
    tenant.feature_flags = {**(tenant.feature_flags or {}), fk.DEAD_STOCK_ACTIONS_V1: True}
    await db.flush()
    r = await _call(db, tenant, user, "?aging_days=5")
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_http_denied_when_stock_aging_view_is_explicitly_false(db_session_integration):
    db = db_session_integration
    tenant, user, role = await create_merch_tenant_with_user(db, permissions={"inventory.access": True})
    tenant.feature_flags = {
        **(tenant.feature_flags or {}),
        fk.DEAD_STOCK_ACTIONS_V1: True,
        fk.RBAC_ENFORCEMENT: "enforce",
    }
    role.permissions = {"inventory.access": True, "inventory.stock_aging.view": False}
    await db.flush()
    r = await _call(db, tenant, user)
    assert r.status_code == 403

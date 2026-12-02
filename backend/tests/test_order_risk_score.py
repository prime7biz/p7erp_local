"""P1-3: order-risk score + TNA heatmap (read-only heuristic_v2, flag OFF by default)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from httpx import ASGITransport, AsyncClient

from app.common import tenant_feature_keys as fk
from app.common.auth import create_access_token
from app.common.business_date import tenant_today
from app.database import get_db
from app.main import app
from app.models import Order
from app.models.merch import OrderFollowupAction
from app.modules.merch.order_risk_service import (
    band_for,
    build_order_risk_detail,
    build_order_risk_list,
    build_tna_heatmap,
    score_order,
)
from tests.go_live_fixtures import create_admin_tenant_with_user
from tests.merch_fixtures import (
    create_customer,
    create_garment_style,
    create_merch_tenant_with_user,
    create_quotation_and_order,
)

TODAY = date(2026, 12, 1)


def test_order_risk_flag_strict_and_not_default_on():
    assert fk.ORDER_RISK_SCORE_V1 == "order_risk_score_enabled"
    assert fk.ORDER_RISK_SCORE_V1 not in fk.DEFAULT_ON_FEATURE_FLAGS
    for flags in (None, {}, {fk.ORDER_RISK_SCORE_V1: False}, {fk.ORDER_RISK_SCORE_V1: "true"}):
        assert fk.is_order_risk_score_enabled(flags) is False
    assert fk.is_order_risk_score_enabled({fk.ORDER_RISK_SCORE_V1: True}) is True


def test_band_boundaries():
    assert band_for(0.6) == "HIGH"
    assert band_for(0.3) == "MEDIUM"
    assert band_for(0.299) == "LOW"
    assert band_for(0.0) == "LOW"


def test_score_quiet_order_is_low_with_no_reasons():
    out = score_order(overdue_tna=[], delivery_date=TODAY + timedelta(days=60), today=TODAY)
    assert out["score"] == 0.0
    assert out["band"] == "LOW"
    assert out["reasons"] == []
    assert out["days_to_delivery"] == 60


def test_score_mandatory_late_milestone_past_delivery_is_high():
    overdue = [(TODAY - timedelta(days=14), True)]
    out = score_order(overdue_tna=overdue, delivery_date=TODAY - timedelta(days=2), today=TODAY)
    # heuristic_v2: TNA 4 of 6 points -> 0.667 (weight 0.4); time passed -> 1.0 (weight 0.2); production not
    # assessed. (0.4*0.667 + 0.2*1.0) / 0.6 = 0.778.
    assert out["score"] == 0.778
    assert out["band"] == "HIGH"
    assert out["days_to_delivery"] == -2
    # TNA and time contribute equally here (0.4 each), so check membership rather than order.
    assert "Delivery date passed 2 day(s) ago" in out["reasons"]
    assert "1 overdue TNA milestone(s), 1 mandatory, oldest 14 day(s) late" in out["reasons"]


def test_score_is_weighted_average_of_assessed_signals_only():
    out = score_order(overdue_tna=[], delivery_date=None, today=TODAY)
    # No delivery date: time pressure is not assessed, so the score is the TNA signal alone (0 here).
    assert out["score"] == 0.0
    by_code = {s["code"]: s for s in out["signals"]}
    assert by_code["TIME_PRESSURE"]["assessed"] is False
    assert by_code["TIME_PRESSURE"]["weight"] == 0.0
    assert by_code["MATERIAL"]["assessed"] is False
    assert by_code["PRODUCTION"]["assessed"] is False
    assert all(s["weight"] == 0.0 for s in out["signals"] if not s["assessed"])


def test_score_is_deterministic_and_reasons_capped_at_two():
    overdue = [(TODAY - timedelta(days=d), i % 2 == 0) for i, d in enumerate([1, 3, 9, 20])]
    a = score_order(overdue_tna=overdue, delivery_date=TODAY + timedelta(days=5), today=TODAY)
    b = score_order(overdue_tna=overdue, delivery_date=TODAY + timedelta(days=5), today=TODAY)
    assert a == b
    assert len(a["reasons"]) <= 2
    assert 0.0 <= a["score"] <= 1.0


async def _seed_order(
    db,
    tenant,
    customer,
    style,
    *,
    delivery: date | None,
    pipeline_status: str = "ORDER_CONFIRMED",
    status: str = "NEW",
    tna: list[tuple[date, bool, str]] | None = None,
    phase: str = "SAMPLING",
) -> Order:
    _q, order = await create_quotation_and_order(db, tenant, customer, style)
    order.delivery_date = delivery
    order.pipeline_status = pipeline_status
    order.status = status
    for planned, mandatory, action_status in tna or []:
        db.add(
            OrderFollowupAction(
                tenant_id=tenant.id,
                order_id=order.id,
                phase=phase,
                title="milestone",
                planned_date=planned,
                is_mandatory=mandatory,
                status=action_status,
                is_active=True,
            )
        )
    await db.flush()
    return order


def _enable(tenant, on: bool = True) -> None:
    tenant.feature_flags = {**(tenant.feature_flags or {}), fk.ORDER_RISK_SCORE_V1: on}


@pytest.mark.asyncio
async def test_list_ranks_open_orders_and_skips_closed_and_cancelled(db_session_integration):
    db = db_session_integration
    tenant, _user, _ = await create_admin_tenant_with_user(db)
    _enable(tenant)
    customer = await create_customer(db, tenant)
    style = await create_garment_style(db, tenant, customer)
    today = await tenant_today(db, tenant.id)
    risky = await _seed_order(
        db,
        tenant,
        customer,
        style,
        delivery=today - timedelta(days=1),
        tna=[(today - timedelta(days=10), True, "pending")],
    )
    calm = await _seed_order(db, tenant, customer, style, delivery=today + timedelta(days=90))
    await _seed_order(db, tenant, customer, style, delivery=today + timedelta(days=3), pipeline_status="SHIPPED")
    await _seed_order(db, tenant, customer, style, delivery=today + timedelta(days=3), status="CANCELLED")
    await db.flush()

    out = await build_order_risk_list(db, tenant_id=tenant.id, limit=20)
    assert out.enabled is True
    ids = [item.order_id for item in out.items]
    assert ids == [risky.id, calm.id]
    assert out.items[0].band == "HIGH"
    assert out.items[1].band == "LOW"
    assert out.signals_not_assessed == ["MATERIAL"]
    assert out.model_version == "heuristic_v2"


@pytest.mark.asyncio
async def test_list_respects_limit_and_tenant_isolation(db_session_integration):
    db = db_session_integration
    t1, _u1, _ = await create_admin_tenant_with_user(db)
    t2, _u2, _ = await create_admin_tenant_with_user(db)
    _enable(t1)
    _enable(t2)
    c1 = await create_customer(db, t1)
    s1 = await create_garment_style(db, t1, c1)
    today = await tenant_today(db, t1.id)
    for n in range(3):
        await _seed_order(db, t1, c1, s1, delivery=today + timedelta(days=n + 1))
    await db.flush()

    capped = await build_order_risk_list(db, tenant_id=t1.id, limit=2)
    assert len(capped.items) == 2
    other = await build_order_risk_list(db, tenant_id=t2.id, limit=20)
    assert other.items == []


@pytest.mark.asyncio
async def test_detail_closed_and_cross_tenant_orders(db_session_integration):
    db = db_session_integration
    t1, _u1, _ = await create_admin_tenant_with_user(db)
    t2, _u2, _ = await create_admin_tenant_with_user(db)
    _enable(t1)
    _enable(t2)
    c1 = await create_customer(db, t1)
    s1 = await create_garment_style(db, t1, c1)
    today = await tenant_today(db, t1.id)
    open_order = await _seed_order(db, t1, c1, s1, delivery=today + timedelta(days=4))
    shipped = await _seed_order(db, t1, c1, s1, delivery=today + timedelta(days=4), pipeline_status="SHIPPED")
    await db.flush()

    ok = await build_order_risk_detail(db, tenant_id=t1.id, order_id=open_order.id)
    assert ok is not None and ok.item is not None and ok.item.order_id == open_order.id
    closed = await build_order_risk_detail(db, tenant_id=t1.id, order_id=shipped.id)
    assert closed is not None and closed.item is None and closed.reason == "ORDER_CLOSED"
    # Another tenant's order id looks exactly like "not found".
    assert await build_order_risk_detail(db, tenant_id=t2.id, order_id=open_order.id) is None


@pytest.mark.asyncio
async def test_heatmap_buckets_overdue_weeks_and_window(db_session_integration):
    db = db_session_integration
    tenant, _user, _ = await create_admin_tenant_with_user(db)
    _enable(tenant)
    customer = await create_customer(db, tenant)
    style = await create_garment_style(db, tenant, customer)
    today = await tenant_today(db, tenant.id)
    monday = date.fromordinal(today.toordinal() - today.weekday())
    order = await _seed_order(
        db,
        tenant,
        customer,
        style,
        delivery=today + timedelta(days=60),
        tna=[
            (today - timedelta(days=3), False, "pending"),  # overdue column
            (today, False, "pending"),  # this week
            (monday + timedelta(days=7), False, "in_progress"),  # next week (week 1)
            (monday + timedelta(days=7 * 4 + 1), False, "pending"),  # outside a 4-week window
            (today - timedelta(days=5), False, "completed"),  # closed status: not counted
        ],
        phase="PRODUCTION",
    )
    assert order.id
    await db.flush()

    out = await build_tna_heatmap(db, tenant_id=tenant.id, weeks=4)
    assert out.enabled is True
    assert [c.key for c in out.columns][:2] == ["overdue", monday.isoformat()]
    assert len(out.columns) == 5
    row = next(r for r in out.rows if r.phase == "PRODUCTION")
    assert row.counts[0] == 1  # overdue
    assert row.counts[1] == 1  # this week
    assert row.counts[2] == 1  # next week
    assert sum(row.counts) == 3
    assert out.truncated is False


@pytest.mark.asyncio
async def test_heatmap_scoped_to_tenant(db_session_integration):
    db = db_session_integration
    t1, _u1, _ = await create_admin_tenant_with_user(db)
    t2, _u2, _ = await create_admin_tenant_with_user(db)
    _enable(t1)
    _enable(t2)
    c1 = await create_customer(db, t1)
    s1 = await create_garment_style(db, t1, c1)
    today = await tenant_today(db, t1.id)
    await _seed_order(db, t1, c1, s1, delivery=today + timedelta(days=9), tna=[(today, False, "pending")])
    await db.flush()
    other = await build_tna_heatmap(db, tenant_id=t2.id, weeks=4)
    assert other.rows == []


@pytest.mark.asyncio
async def test_http_flag_off_auth_and_not_found(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    _enable(tenant, on=False)
    customer = await create_customer(db, tenant)
    style = await create_garment_style(db, tenant, customer)
    order = await _seed_order(db, tenant, customer, style, delivery=None)
    await db.flush()

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        token = create_access_token(user.id, tenant_id=tenant.id, session_version=user.auth_session_version)
        headers = {"Authorization": f"Bearer {token}", "X-Tenant-Id": str(tenant.id)}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            bare = await ac.get("/api/v1/merch/order-risk")
            assert bare.status_code in (401, 403)

            off = await ac.get("/api/v1/merch/order-risk", headers=headers)
            assert off.status_code == 200
            assert off.json()["enabled"] is False
            assert off.json()["items"] == []

            off_heat = await ac.get("/api/v1/merch/tna-heatmap", headers=headers)
            assert off_heat.status_code == 200
            assert off_heat.json()["enabled"] is False

            off_detail = await ac.get(f"/api/v1/merch/order-risk/{order.id}", headers=headers)
            assert off_detail.status_code == 200
            assert off_detail.json()["enabled"] is False
            assert off_detail.json()["item"] is None

            _enable(tenant, on=True)
            await db.flush()
            on = await ac.get("/api/v1/merch/order-risk", headers=headers)
            assert on.status_code == 200
            assert on.json()["enabled"] is True

            missing = await ac.get("/api/v1/merch/order-risk/987654321", headers=headers)
            assert missing.status_code == 404
    finally:
        app.dependency_overrides.pop(get_db, None)


# ---- Review follow-ups (QA + security, 2026-12-01) -------------------------------------------------


def test_band_uses_the_rounded_score_so_shown_number_and_band_agree():
    # No overdue TNA (0.4 x 0), delivery already passed (0.2 x 1.0) and a LATE forecast (0.4 x 1.0):
    # total 0.6 exactly -> the displayed 0.6 must be HIGH, never MEDIUM.
    production = {"band": "LATE", "p50_date": TODAY + timedelta(days=3)}
    out = score_order(
        overdue_tna=[], delivery_date=TODAY - timedelta(days=1), today=TODAY, production=production
    )
    assert out["score"] == 0.6
    assert out["band"] == "HIGH"


@pytest.mark.parametrize(
    ("band", "expected_score", "assessed"),
    [
        ("LATE", 1.0, True),
        ("AT_RISK", 0.6, True),
        ("ON_TRACK", 0.0, True),
        ("UNKNOWN", 0.0, False),
        ("COMPLETE", 0.0, False),
        ("", 0.0, False),
    ],
)
def test_production_signal_maps_band_and_skips_unusable_bands(band, expected_score, assessed):
    out = score_order(
        overdue_tna=[],
        delivery_date=None,
        today=TODAY,
        production={"band": band, "p50_date": TODAY + timedelta(days=2)},
    )
    prod = next(s for s in out["signals"] if s["code"] == "PRODUCTION")
    assert prod["assessed"] is assessed
    assert prod["score"] == expected_score
    if not assessed:
        assert prod["weight"] == 0.0


def test_production_signal_is_labelled_uncalibrated_and_absent_without_snapshot():
    out = score_order(
        overdue_tna=[],
        delivery_date=TODAY + timedelta(days=20),
        today=TODAY,
        production={"band": "AT_RISK", "p50_date": TODAY + timedelta(days=25)},
    )
    prod = next(s for s in out["signals"] if s["code"] == "PRODUCTION")
    assert "not yet calibrated" in prod["detail"]
    assert "P50 " in prod["detail"]
    none_out = score_order(overdue_tna=[], delivery_date=TODAY + timedelta(days=20), today=TODAY)
    prod_none = next(s for s in none_out["signals"] if s["code"] == "PRODUCTION")
    assert prod_none["assessed"] is False
    # Without the production signal: TNA 0 (weight 0.4) and time 0.2 (weight 0.2) -> 0.04 / 0.6 = 0.067.
    assert none_out["score"] == 0.067


def test_production_signal_changes_score_only_when_assessed():
    base = score_order(overdue_tna=[], delivery_date=TODAY + timedelta(days=60), today=TODAY)
    late = score_order(
        overdue_tna=[],
        delivery_date=TODAY + timedelta(days=60),
        today=TODAY,
        production={"band": "LATE", "p50_date": TODAY + timedelta(days=70)},
    )
    assert base["score"] == 0.0
    # TNA 0.4 x 0 + time 0.2 x 0 + production 0.4 x 1 over assessed weights 0.4 + 0.2 + 0.4 = 0.4 / 1.0.
    assert late["score"] == 0.4
    assert late["band"] == "MEDIUM"


@pytest.mark.parametrize(
    ("days_left", "expected"),
    [(-1, 1.0), (0, 0.8), (7, 0.8), (8, 0.5), (14, 0.5), (15, 0.2), (30, 0.2), (31, 0.0)],
)
def test_time_pressure_bands(days_left, expected):
    out = score_order(overdue_tna=[], delivery_date=TODAY + timedelta(days=days_left), today=TODAY)
    time_sig = next(s for s in out["signals"] if s["code"] == "TIME_PRESSURE")
    assert time_sig["score"] == expected


def test_tna_signal_is_capped_at_one():
    overdue = [(TODAY - timedelta(days=30), True)] * 10
    out = score_order(overdue_tna=overdue, delivery_date=None, today=TODAY)
    tna_sig = next(s for s in out["signals"] if s["code"] == "TNA_OVERDUE")
    assert tna_sig["score"] == 1.0
    assert out["score"] == 1.0


@pytest.mark.asyncio
async def test_planned_today_is_not_overdue_and_inactive_actions_are_ignored(db_session_integration):
    db = db_session_integration
    tenant, _user, _ = await create_admin_tenant_with_user(db)
    _enable(tenant)
    customer = await create_customer(db, tenant)
    style = await create_garment_style(db, tenant, customer)
    today = await tenant_today(db, tenant.id)
    order = await _seed_order(
        db,
        tenant,
        customer,
        style,
        delivery=today + timedelta(days=40),
        tna=[(today, True, "pending")],
    )
    db.add(
        OrderFollowupAction(
            tenant_id=tenant.id,
            order_id=order.id,
            phase="SAMPLING",
            title="inactive",
            planned_date=today - timedelta(days=9),
            is_mandatory=True,
            status="pending",
            is_active=False,
        )
    )
    await db.flush()
    detail = await build_order_risk_detail(db, tenant_id=tenant.id, order_id=order.id)
    assert detail is not None and detail.item is not None
    tna_sig = next(s for s in detail.item.signals if s.code == "TNA_OVERDUE")
    assert tna_sig.score == 0.0
    assert tna_sig.detail == "No overdue open TNA milestones"


@pytest.mark.asyncio
async def test_list_tie_break_is_delivery_then_id(db_session_integration):
    db = db_session_integration
    tenant, _user, _ = await create_admin_tenant_with_user(db)
    _enable(tenant)
    customer = await create_customer(db, tenant)
    style = await create_garment_style(db, tenant, customer)
    today = await tenant_today(db, tenant.id)
    # Both more than 30 days out, so both score 0. The later delivery is created first (lower id)
    # to prove the delivery date decides the order, not the id.
    late_delivery = await _seed_order(db, tenant, customer, style, delivery=today + timedelta(days=60))
    early_delivery = await _seed_order(db, tenant, customer, style, delivery=today + timedelta(days=40))
    await db.flush()
    assert late_delivery.id < early_delivery.id
    out = await build_order_risk_list(db, tenant_id=tenant.id, limit=20)
    assert [i.score for i in out.items] == [0.0, 0.0]
    assert [i.order_id for i in out.items] == [early_delivery.id, late_delivery.id]


@pytest.mark.asyncio
async def test_heatmap_fixed_thursday_buckets_and_window(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, _user, _ = await create_admin_tenant_with_user(db)
    _enable(tenant)
    customer = await create_customer(db, tenant)
    style = await create_garment_style(db, tenant, customer)
    fixed_today = date(2026, 12, 3)  # Thursday; Monday of that week is 2026-11-30

    async def _fixed(_db, _tenant_id):
        return fixed_today

    monkeypatch.setattr("app.modules.merch.order_risk_service.tenant_today", _fixed)
    await _seed_order(
        db,
        tenant,
        customer,
        style,
        delivery=date(2027, 1, 20),
        tna=[
            (date(2026, 12, 1), False, "pending"),  # overdue (before today, same week)
            (date(2026, 12, 3), False, "pending"),  # this week
            (date(2026, 12, 7), False, "pending"),  # next week (Monday 7 Dec)
            (date(2026, 12, 28), False, "pending"),  # outside a 4-week window (ends 27 Dec)
            (date(2026, 12, 2), False, "completed"),  # closed: not counted
        ],
        phase="SAMPLING",
    )
    await db.flush()
    out = await build_tna_heatmap(db, tenant_id=tenant.id, weeks=4)
    assert out.today == fixed_today
    assert out.columns[1].start == date(2026, 11, 30)
    row = next(r for r in out.rows if r.phase == "SAMPLING")
    assert row.counts == [1, 1, 1, 0, 0]
    assert row.total == 3


@pytest.mark.asyncio
async def test_heatmap_truncates_phases_and_normalises_blank_phase(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, _user, _ = await create_admin_tenant_with_user(db)
    _enable(tenant)
    customer = await create_customer(db, tenant)
    style = await create_garment_style(db, tenant, customer)
    fixed_today = date(2026, 12, 3)

    async def _fixed(_db, _tenant_id):
        return fixed_today

    monkeypatch.setattr("app.modules.merch.order_risk_service.tenant_today", _fixed)
    for n in range(21):
        await _seed_order(
            db,
            tenant,
            customer,
            style,
            delivery=date(2027, 1, 20),
            tna=[(fixed_today, False, "pending")],
            phase=f"PHASE_{n:02d}",
        )
    # Two blank-phase milestones: total 2 sorts it to the top, so it stays inside the 20-row cap.
    for _ in range(2):
        await _seed_order(
            db,
            tenant,
            customer,
            style,
            delivery=date(2027, 1, 20),
            tna=[(fixed_today, False, "pending")],
            phase="   ",
        )
    await db.flush()
    out = await build_tna_heatmap(db, tenant_id=tenant.id, weeks=2)
    assert out.truncated is True
    assert len(out.rows) == 20
    assert out.rows[0].phase == "UNASSIGNED"
    assert out.rows[0].total == 2
    assert all(r.phase.startswith("PHASE_") or r.phase == "UNASSIGNED" for r in out.rows)


@pytest.mark.asyncio
async def test_http_permission_denied_without_merch_access(db_session_integration):
    db = db_session_integration
    tenant, user, role = await create_merch_tenant_with_user(db, permissions={"merch.access": False})
    tenant.feature_flags = {
        **(tenant.feature_flags or {}),
        fk.ORDER_RISK_SCORE_V1: True,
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
            for path in ("/api/v1/merch/order-risk", "/api/v1/merch/order-risk/1", "/api/v1/merch/tna-heatmap"):
                resp = await ac.get(path, headers=headers)
                assert resp.status_code == 403, path

            # Same user, same tenant, same flag: granting merch.access makes the list reachable (200),
            # so the 403 above really came from the permission and not from some other gate.
            role.permissions = {**(role.permissions or {}), "merch.access": True}
            await db.flush()
            allowed = await ac.get("/api/v1/merch/order-risk", headers=headers)
            assert allowed.status_code == 200
            assert allowed.json()["enabled"] is True
    finally:
        app.dependency_overrides.pop(get_db, None)

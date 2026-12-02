"""P1-3 production signal (heuristic_v2): reads the latest fresh Phase 4 snapshot, behind the Phase 4 gate.

Fail-closed rules under test:
- Phase 4 gate off (manufacturing_intelligence_v1 or mfg_predictive_intelligence_v1 not strictly true): the
  snapshot table is not read and the PRODUCTION signal stays not assessed.
- Snapshot older than FRESH_DAYS (2): ignored.
- Only the latest snapshot per order is used.
- A snapshot written under another tenant is never used.
"""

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
from app.models.mfg_predictive import MfgPredictionSnapshot
from app.modules.merch.order_risk_service import build_order_risk_list
from tests.go_live_fixtures import create_admin_tenant_with_user
from tests.merch_fixtures import (
    create_customer,
    create_garment_style,
    create_merch_tenant_with_user,
    create_quotation_and_order,
)

PHASE4_MODEL = "mi-forecast-4.0"


def _enable_order_risk(tenant, *, phase4: bool) -> None:
    flags = {**(tenant.feature_flags or {}), fk.ORDER_RISK_SCORE_V1: True}
    if phase4:
        flags[fk.MANUFACTURING_INTELLIGENCE_V1] = True
        flags[fk.MFG_PREDICTIVE_INTELLIGENCE_V1] = True
    else:
        flags.pop(fk.MANUFACTURING_INTELLIGENCE_V1, None)
        flags.pop(fk.MFG_PREDICTIVE_INTELLIGENCE_V1, None)
    tenant.feature_flags = flags


async def _order(db, tenant, customer, style, *, delivery: date) -> Order:
    _q, order = await create_quotation_and_order(db, tenant, customer, style)
    order.delivery_date = delivery
    order.pipeline_status = "ORDER_CONFIRMED"
    order.status = "NEW"
    await db.flush()
    return order


def _snap(tenant_id: int, order_id: int, as_of: date, band: str, *, model: str = PHASE4_MODEL):
    return MfgPredictionSnapshot(
        tenant_id=tenant_id,
        order_id=order_id,
        as_of_date=as_of,
        model_version=model,
        band=band,
        p50_date=as_of + timedelta(days=5),
    )


def _production_signal(item) -> dict:
    return next(s for s in item.signals if s.code == "PRODUCTION").model_dump()


@pytest.mark.asyncio
async def test_fresh_snapshot_is_used_only_when_phase4_gate_is_on(db_session_integration):
    db = db_session_integration
    tenant, _user, _ = await create_admin_tenant_with_user(db)
    customer = await create_customer(db, tenant)
    style = await create_garment_style(db, tenant, customer)
    today = await tenant_today(db, tenant.id)
    order = await _order(db, tenant, customer, style, delivery=today + timedelta(days=60))
    db.add(_snap(tenant.id, order.id, today, "LATE"))
    await db.flush()

    _enable_order_risk(tenant, phase4=True)
    await db.flush()
    on = await build_order_risk_list(db, tenant_id=tenant.id, limit=20, use_forecast=True)
    assert on.items[0].score == 0.4
    assert on.items[0].band == "MEDIUM"
    prod = _production_signal(on.items[0])
    assert prod["assessed"] is True
    assert "not yet calibrated" in prod["detail"]

    # Same data, Phase 4 gate passed as False by the caller: the snapshot is not read at all.
    off = await build_order_risk_list(db, tenant_id=tenant.id, limit=20, use_forecast=False)
    assert off.items[0].score == 0.0
    assert _production_signal(off.items[0])["assessed"] is False


@pytest.mark.asyncio
async def test_snapshot_older_than_two_days_is_ignored(db_session_integration):
    db = db_session_integration
    tenant, _user, _ = await create_admin_tenant_with_user(db)
    customer = await create_customer(db, tenant)
    style = await create_garment_style(db, tenant, customer)
    today = await tenant_today(db, tenant.id)
    stale = await _order(db, tenant, customer, style, delivery=today + timedelta(days=60))
    edge = await _order(db, tenant, customer, style, delivery=today + timedelta(days=61))
    db.add(_snap(tenant.id, stale.id, today - timedelta(days=3), "LATE"))
    db.add(_snap(tenant.id, edge.id, today - timedelta(days=2), "LATE"))
    _enable_order_risk(tenant, phase4=True)
    await db.flush()

    out = await build_order_risk_list(db, tenant_id=tenant.id, limit=20, use_forecast=True)
    by_id = {item.order_id: item for item in out.items}
    assert _production_signal(by_id[stale.id])["assessed"] is False
    assert _production_signal(by_id[edge.id])["assessed"] is True


@pytest.mark.asyncio
async def test_latest_snapshot_per_order_wins(db_session_integration):
    db = db_session_integration
    tenant, _user, _ = await create_admin_tenant_with_user(db)
    customer = await create_customer(db, tenant)
    style = await create_garment_style(db, tenant, customer)
    today = await tenant_today(db, tenant.id)
    order = await _order(db, tenant, customer, style, delivery=today + timedelta(days=60))
    db.add(_snap(tenant.id, order.id, today - timedelta(days=1), "LATE"))
    db.add(_snap(tenant.id, order.id, today, "ON_TRACK"))
    _enable_order_risk(tenant, phase4=True)
    await db.flush()

    out = await build_order_risk_list(db, tenant_id=tenant.id, limit=20, use_forecast=True)
    prod = _production_signal(out.items[0])
    assert prod["score"] == 0.0
    assert prod["assessed"] is True
    assert "on track" in prod["detail"]


@pytest.mark.asyncio
async def test_snapshot_from_another_tenant_is_never_used(db_session_integration):
    db = db_session_integration
    t1, _u1, _ = await create_admin_tenant_with_user(db)
    t2, _u2, _ = await create_admin_tenant_with_user(db)
    customer = await create_customer(db, t1)
    style = await create_garment_style(db, t1, customer)
    today = await tenant_today(db, t1.id)
    order = await _order(db, t1, customer, style, delivery=today + timedelta(days=60))
    # Row written under tenant t2 but pointing at t1's order id.
    db.add(_snap(t2.id, order.id, today, "LATE"))
    _enable_order_risk(t1, phase4=True)
    await db.flush()

    out = await build_order_risk_list(db, tenant_id=t1.id, limit=20, use_forecast=True)
    assert _production_signal(out.items[0])["assessed"] is False
    assert out.items[0].score == 0.0


@pytest.mark.asyncio
@pytest.mark.parametrize(("phase4", "expected_assessed"), [(True, True), (False, False)])
async def test_router_passes_phase4_gate_to_production_signal(db_session_integration, phase4, expected_assessed):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    customer = await create_customer(db, tenant)
    style = await create_garment_style(db, tenant, customer)
    today = await tenant_today(db, tenant.id)
    order = await _order(db, tenant, customer, style, delivery=today + timedelta(days=60))
    db.add(_snap(tenant.id, order.id, today, "LATE"))
    _enable_order_risk(tenant, phase4=phase4)
    await db.flush()

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        token = create_access_token(user.id, tenant_id=tenant.id, session_version=user.auth_session_version)
        headers = {"Authorization": f"Bearer {token}", "X-Tenant-Id": str(tenant.id)}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            resp = await ac.get("/api/v1/merch/order-risk", headers=headers)
            assert resp.status_code == 200
            body = resp.json()
            assert body["enabled"] is True
            item = next(i for i in body["items"] if i["order_id"] == order.id)
            prod = next(s for s in item["signals"] if s["code"] == "PRODUCTION")
            assert prod["assessed"] is expected_assessed
            assert item["score"] == (0.4 if expected_assessed else 0.0)

            detail = await ac.get(f"/api/v1/merch/order-risk/{order.id}", headers=headers)
            assert detail.status_code == 200
            d_prod = next(s for s in detail.json()["item"]["signals"] if s["code"] == "PRODUCTION")
            assert d_prod["assessed"] is expected_assessed
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
@pytest.mark.parametrize(("phase4_flags", "rbac_mode"), [(True, "enforce"), (False, "enforce")])
async def test_phase4_forecast_needs_production_planning_read_in_enforce_mode(
    db_session_integration, phase4_flags, rbac_mode
):
    """merch.access alone must not expose the Phase 4 forecast band or P50 date (security finding, 2026-12-01)."""
    db = db_session_integration
    tenant, user, role = await create_merch_tenant_with_user(db, permissions={"merch.access": True})
    customer = await create_customer(db, tenant)
    style = await create_garment_style(db, tenant, customer)
    today = await tenant_today(db, tenant.id)
    order = await _order(db, tenant, customer, style, delivery=today + timedelta(days=60))
    db.add(_snap(tenant.id, order.id, today, "LATE"))
    _enable_order_risk(tenant, phase4=phase4_flags)
    tenant.feature_flags = {**tenant.feature_flags, fk.RBAC_ENFORCEMENT: rbac_mode}
    role.permissions = {**(role.permissions or {}), "merch.access": True}
    await db.flush()

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        token = create_access_token(user.id, tenant_id=tenant.id, session_version=user.auth_session_version)
        headers = {"Authorization": f"Bearer {token}", "X-Tenant-Id": str(tenant.id)}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            # Without production.planning.read: no forecast in either route, even with the Phase 4 gate on.
            denied = await ac.get("/api/v1/merch/order-risk", headers=headers)
            assert denied.status_code == 200
            d_item = next(i for i in denied.json()["items"] if i["order_id"] == order.id)
            assert next(s for s in d_item["signals"] if s["code"] == "PRODUCTION")["assessed"] is False
            assert d_item["score"] == 0.0

            role.permissions = {**role.permissions, "production.planning.read": True}
            await db.flush()
            granted = await ac.get("/api/v1/merch/order-risk", headers=headers)
            g_item = next(i for i in granted.json()["items"] if i["order_id"] == order.id)
            prod = next(s for s in g_item["signals"] if s["code"] == "PRODUCTION")
            # The Phase 4 gate still decides: only when it is on does the granted user see the forecast.
            assert prod["assessed"] is phase4_flags
            assert g_item["score"] == (0.4 if phase4_flags else 0.0)
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
@pytest.mark.parametrize(("production_grant", "expected_assessed"), [(False, False), (True, True)])
async def test_forecast_needs_production_module_grant_when_authority_classes_on(
    db_session_integration, production_grant, expected_assessed
):
    """With user_authority_classes_v1 ON the Phase 4 routes also need the production module grant."""
    from app.common.authority.module_access import module_code_for_permission
    from app.common.tenant_feature_keys import USER_AUTHORITY_CLASSES_V1
    from app.models.user_authority import UserModuleGrant

    db = db_session_integration
    tenant, user, role = await create_merch_tenant_with_user(db, permissions={"merch.access": True})
    customer = await create_customer(db, tenant)
    style = await create_garment_style(db, tenant, customer)
    today = await tenant_today(db, tenant.id)
    order = await _order(db, tenant, customer, style, delivery=today + timedelta(days=60))
    db.add(_snap(tenant.id, order.id, today, "LATE"))
    _enable_order_risk(tenant, phase4=True)
    tenant.feature_flags = {
        **tenant.feature_flags,
        USER_AUTHORITY_CLASSES_V1: True,
        fk.RBAC_ENFORCEMENT: "enforce",
    }
    role.permissions = {
        **(role.permissions or {}),
        "merch.access": True,
        "production.planning.read": True,
    }
    db.add(UserModuleGrant(tenant_id=tenant.id, user_id=user.id, module_code=module_code_for_permission("merch.access")))
    if production_grant:
        db.add(
            UserModuleGrant(
                tenant_id=tenant.id,
                user_id=user.id,
                module_code=module_code_for_permission("production.planning.read"),
            )
        )
    await db.flush()

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        token = create_access_token(user.id, tenant_id=tenant.id, session_version=user.auth_session_version)
        headers = {"Authorization": f"Bearer {token}", "X-Tenant-Id": str(tenant.id)}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            resp = await ac.get("/api/v1/merch/order-risk", headers=headers)
            assert resp.status_code == 200, resp.text
            item = next(i for i in resp.json()["items"] if i["order_id"] == order.id)
            prod = next(s for s in item["signals"] if s["code"] == "PRODUCTION")
            assert prod["assessed"] is expected_assessed
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_future_dated_and_other_model_snapshots_are_ignored(db_session_integration):
    db = db_session_integration
    tenant, _user, _ = await create_admin_tenant_with_user(db)
    customer = await create_customer(db, tenant)
    style = await create_garment_style(db, tenant, customer)
    today = await tenant_today(db, tenant.id)
    future = await _order(db, tenant, customer, style, delivery=today + timedelta(days=60))
    other_model = await _order(db, tenant, customer, style, delivery=today + timedelta(days=61))
    db.add(_snap(tenant.id, future.id, today + timedelta(days=1), "LATE"))
    db.add(_snap(tenant.id, other_model.id, today, "LATE", model="mi-forecast-3.0"))
    _enable_order_risk(tenant, phase4=True)
    await db.flush()

    out = await build_order_risk_list(db, tenant_id=tenant.id, limit=20, use_forecast=True)
    by_id = {item.order_id: item for item in out.items}
    assert _production_signal(by_id[future.id])["assessed"] is False
    assert _production_signal(by_id[other_model.id])["assessed"] is False

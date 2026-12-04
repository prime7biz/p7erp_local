"""P1-4 completion and shipment delay forecast: database and HTTP tests (flag completion_forecast_v1).

Covered: flag OFF hides both GETs (404); the EWMA end date for a known output history; LATE against the shipment
target; INSUFFICIENT_DATA with too little output (no invented date); COMPLETE and NO_PLAN; another tenant's order
looks like "not found"; the line-plan list status filter; the agent tool (flag off / on).

Run: docker compose exec -T backend pytest tests/test_completion_forecast_integration.py -q
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest

from app.common.business_date import today_local
from app.models.production import HourlyProductionEntry
from app.modules.ai_tool.agent import catalog
from app.modules.ai_tool.agent.catalog import AgentContext
from app.modules.mfg_intelligence.calendar_helpers import CalendarContext
from app.modules.production.calendar_service import add_working_days
from app.modules.production.completion_forecast_service import working_day_end
from tests.mfg_intel_fixtures import add_order, add_plan, client_for, new_tenant, seed_basic_factory

API = "/api/v1/production/forecast"
FLAG = {"completion_forecast_v1": True}
WEEKEND = ["saturday", "sunday"]


async def _seed_output(db, tenant, cfg, line, order, as_of, values_by_days_back):
    """values_by_days_back: {days_before_as_of: good_qty}. Entries are written for completed days only."""
    for back, qty in values_by_days_back.items():
        db.add(
            HourlyProductionEntry(
                tenant_id=tenant.id,
                department_type="sewing",
                line_id=line.id,
                line_style_config_id=cfg.id,
                order_id=order.id,
                production_date=as_of - timedelta(days=back),
                hour_slot=1,
                good_qty=Decimal(str(qty)),
            )
        )
    await db.flush()


async def _setup(db, *, flags=FLAG, planned="100", done="0", delivery_offset=40):
    tenant, user, _role = await new_tenant(db, flags=flags)
    fx = await seed_basic_factory(db, tenant)
    as_of = today_local(tenant)
    order = await add_order(
        db, tenant, fx.customer, fx.style, qty=100, delivery=as_of + timedelta(days=delivery_offset)
    )
    cfg = await add_plan(
        db, tenant, fx.line, start=as_of - timedelta(days=10), end=as_of + timedelta(days=30),
        qty=planned, done=done, order=order, style=fx.style, ob=fx.ob,
    )
    return tenant, user, fx, as_of, order, cfg


@pytest.mark.asyncio
async def test_flag_off_hides_both_endpoints(db_session_integration):
    db = db_session_integration
    tenant, user, _fx, _as_of, order, _cfg = await _setup(db, flags={})
    await db.commit()
    async with client_for(db, tenant, user) as c:
        assert (await c.get(f"{API}/line-plans")).status_code == 404
        assert (await c.get(f"{API}/orders/{order.id}")).status_code == 404


@pytest.mark.asyncio
async def test_ewma_end_date_matches_the_known_output_history(db_session_integration):
    db = db_session_integration
    tenant, user, fx, as_of, order, cfg = await _setup(db)
    # Oldest to newest: 10, 20, 30 pieces. EWMA(0.3) = 18.1 per production day.
    await _seed_output(db, tenant, cfg, fx.line, order, as_of, {3: 10, 2: 20, 1: 30})
    await db.commit()

    # Match service semantics: N-th working day on/after tomorrow (weekends do not count as day 1).
    expected_end = working_day_end(as_of + timedelta(days=1), 6, CalendarContext(weekend_days=WEEKEND))
    assert expected_end is not None
    async with client_for(db, tenant, user) as c:
        body = (await c.get(f"{API}/orders/{order.id}")).json()
    assert body["status"] == "ON_TRACK"
    assert body["forecast_end_date"] == expected_end.isoformat()
    line = body["lines"][0]
    assert line["daily_rate"] == pytest.approx(18.1)
    assert line["working_days_needed"] == 6
    assert line["data_days"] == 3
    assert line["confidence"] == "LOW"
    assert line["remaining_qty"] == pytest.approx(100.0)


@pytest.mark.asyncio
async def test_order_finishing_after_the_shipment_target_is_late(db_session_integration):
    db = db_session_integration
    # Delivery in 3 days, target (3-day buffer) is today; 6 more production days cannot finish by then.
    tenant, user, fx, as_of, order, cfg = await _setup(db, delivery_offset=3)
    await _seed_output(db, tenant, cfg, fx.line, order, as_of, {3: 10, 2: 20, 1: 30})
    await db.commit()

    async with client_for(db, tenant, user) as c:
        body = (await c.get(f"{API}/orders/{order.id}")).json()
    assert body["status"] == "LATE"
    assert body["shipment_target_date"] == (as_of + timedelta(days=3 - 3)).isoformat()
    assert body["delay_days"] > 0


@pytest.mark.asyncio
async def test_too_little_history_gives_no_date(db_session_integration):
    db = db_session_integration
    tenant, user, fx, as_of, order, cfg = await _setup(db)
    await _seed_output(db, tenant, cfg, fx.line, order, as_of, {1: 30, 2: 20})  # only 2 production days
    await db.commit()

    async with client_for(db, tenant, user) as c:
        body = (await c.get(f"{API}/orders/{order.id}")).json()
    assert body["status"] == "INSUFFICIENT_DATA"
    assert body["forecast_end_date"] is None
    assert body["delay_days"] is None
    line = body["lines"][0]
    assert line["forecast_end_date"] is None
    assert line["reason"] == "FEWER_THAN_3_PRODUCTION_DAYS"


@pytest.mark.asyncio
async def test_completed_plan_and_order_without_a_plan(db_session_integration):
    db = db_session_integration
    tenant, user, fx, as_of, order, _cfg = await _setup(db, planned="100", done="100")
    lonely = await add_order(db, tenant, fx.customer, fx.style, qty=50, delivery=as_of + timedelta(days=20))
    await db.commit()

    async with client_for(db, tenant, user) as c:
        done = (await c.get(f"{API}/orders/{order.id}")).json()
        none = (await c.get(f"{API}/orders/{lonely.id}")).json()
    assert done["status"] == "COMPLETE"
    assert none["status"] == "NO_PLAN"
    assert none["lines"] == []


@pytest.mark.asyncio
async def test_another_tenants_order_looks_like_not_found(db_session_integration):
    db = db_session_integration
    tenant_a, user_a, _fx_a, _as_of_a, _order_a, _cfg_a = await _setup(db)
    _tenant_b, _user_b, fx_b, as_of_b, order_b, _cfg_b = await _setup(db)
    await db.commit()

    async with client_for(db, tenant_a, user_a) as c:
        foreign = await c.get(f"{API}/orders/{order_b.id}")
        missing = await c.get(f"{API}/orders/999999999")
    assert foreign.status_code == 404 and missing.status_code == 404
    assert foreign.json() == missing.json()


@pytest.mark.asyncio
async def test_line_plan_list_only_returns_the_requested_line_status(db_session_integration):
    db = db_session_integration
    tenant, user, fx, as_of, order, cfg_in_progress = await _setup(db)
    cfg_in_progress.status = "in_progress"
    cfg_planned = await add_plan(
        db, tenant, fx.line, start=as_of + timedelta(days=5), end=as_of + timedelta(days=15),
        qty="50", done="0", order=order, style=fx.style, ob=fx.ob,
    )
    await db.commit()

    async with client_for(db, tenant, user) as c:
        in_progress = (await c.get(f"{API}/line-plans", params={"status": "in_progress"})).json()
        planned = (await c.get(f"{API}/line-plans", params={"status": "planned"})).json()
    ids_in_progress = [it["line_style_config_id"] for it in in_progress["items"]]
    ids_planned = [it["line_style_config_id"] for it in planned["items"]]
    assert cfg_in_progress.id in ids_in_progress and cfg_planned.id not in ids_in_progress
    assert cfg_planned.id in ids_planned and cfg_in_progress.id not in ids_planned
    assert in_progress["model_version"] == "ewma_v1"


@pytest.mark.asyncio
async def test_agent_tool_reports_the_order_forecast_only_when_the_flag_is_on(db_session_integration):
    db = db_session_integration
    tenant, user, fx, as_of, order, cfg = await _setup(db, flags={})
    await _seed_output(db, tenant, cfg, fx.line, order, as_of, {3: 10, 2: 20, 1: 30})
    await db.commit()

    ctx = AgentContext(db=db, tenant=tenant, user=user, session_id=0, message_id=None, request_id="t")
    off = await catalog._completion_forecast(ctx, {"order_id": order.id})
    assert off["data"] == {"enabled": False}

    tenant.feature_flags = dict(FLAG)
    await db.flush()
    on = await catalog._completion_forecast(ctx, {"order_id": order.id})
    assert on["data"]["enabled"] is True
    assert on["data"]["status"] == "ON_TRACK"
    assert on["data"]["lines"][0]["daily_rate"] == pytest.approx(18.1)

    missing = await catalog._completion_forecast(ctx, {"order_id": 999999999})
    assert missing["summary"] == "Order not found."
    assert missing["data"] == {}

    as_bool = await catalog._completion_forecast(ctx, {"order_id": True})
    assert as_bool["summary"] == "order_id must be a whole number."


@pytest.mark.asyncio
async def test_today_and_old_output_do_not_change_the_rate(db_session_integration):
    db = db_session_integration
    tenant, user, fx, as_of, order, cfg = await _setup(db)
    # Today (in progress) and 15 days back (outside the 14-day window) must be ignored.
    await _seed_output(db, tenant, cfg, fx.line, order, as_of, {3: 10, 2: 20, 1: 30, 0: 999, 15: 999})
    await db.commit()

    async with client_for(db, tenant, user) as c:
        body = (await c.get(f"{API}/orders/{order.id}")).json()
    line = body["lines"][0]
    assert line["data_days"] == 3
    assert line["daily_rate"] == pytest.approx(18.1)


@pytest.mark.asyncio
async def test_closed_plan_row_is_never_forecast(db_session_integration):
    db = db_session_integration
    tenant, user, fx, as_of, order, cfg = await _setup(db, planned="100", done="40")
    cfg.reservation_status = "COMPLETED"  # closed short of the planned quantity
    await _seed_output(db, tenant, cfg, fx.line, order, as_of, {3: 10, 2: 20, 1: 30})
    await db.commit()

    async with client_for(db, tenant, user) as c:
        body = (await c.get(f"{API}/orders/{order.id}")).json()
    assert body["lines"][0]["status"] == "CLOSED"
    assert body["lines"][0]["forecast_end_date"] is None
    assert body["status"] == "COMPLETE"
    assert body["forecast_end_date"] is None


@pytest.mark.asyncio
async def test_rate_too_small_for_the_calendar_horizon_gives_no_date(db_session_integration):
    db = db_session_integration
    tenant, user, fx, as_of, order, cfg = await _setup(db)
    # 0.001 pieces per day: 100 pieces need 100000 production days, far beyond the calendar horizon.
    await _seed_output(db, tenant, cfg, fx.line, order, as_of, {3: 0.001, 2: 0.001, 1: 0.001})
    await db.commit()

    async with client_for(db, tenant, user) as c:
        body = (await c.get(f"{API}/orders/{order.id}")).json()
    assert body["status"] == "BEYOND_HORIZON"
    assert body["forecast_end_date"] is None
    assert body["lines"][0]["reason"] == "BEYOND_CALENDAR_HORIZON"


def test_forecast_routes_carry_the_production_planning_permission():
    from fastapi.routing import APIRoute

    from app.main import app
    from tests.test_route_permission_inventory import _permission_keys

    routes = [r for r in app.routes if isinstance(r, APIRoute) and r.path.startswith(f"{API}")]
    assert len(routes) == 2
    for route in routes:
        assert "production.planning.read" in _permission_keys(route), route.path

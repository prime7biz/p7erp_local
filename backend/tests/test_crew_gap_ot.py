"""P2-7: crew gap + advisory OT hours (flag OFF, read-only, no money)."""

from __future__ import annotations

import uuid
from datetime import date, time
from decimal import Decimal

import pytest

from app.models.hr_attendance import OvertimeEntry
from app.models.hr import Employee
from app.models.production import LineCrewDaily, ProductionCrewRole, ProductionShift, SewingLine
from app.modules.production.crew_gap_ot_service import (
    build_crew_gap_ot_report,
    net_shift_hours,
    score_band,
)
from tests.bd_hr_fixtures import api_client
from tests.merch_fixtures import create_merch_tenant_with_user

MP = "/api/v1/production/manpower"


def test_score_band_and_shift_hours():
    assert score_band(shortfall=0, planned=10) == "COVERED"
    assert score_band(shortfall=1, planned=20) == "LIGHT_GAP"
    assert score_band(shortfall=5, planned=20) == "GAP"
    assert score_band(shortfall=10, planned=20) == "CRITICAL_GAP"
    shift = ProductionShift(
        tenant_id=1,
        shift_code="D",
        name="Day",
        start_time=time(8, 0),
        end_time=time(17, 0),
        break_minutes=60,
    )
    assert net_shift_hours(shift) == Decimal("8.00")
    assert net_shift_hours(None) == Decimal("8.00")


@pytest.mark.asyncio
async def test_crew_gap_ot_report_math_and_ot_hours(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await create_merch_tenant_with_user(
        db,
        permissions={
            "hr.access": True,
            "hr.manpower.read": True,
            "production.planning.read": True,
        },
    )
    tenant.feature_flags = {**(tenant.feature_flags or {}), "crew_gap_ot_v1": True}
    await db.flush()
    slug = uuid.uuid4().hex[:6]
    today = date.today()
    role = ProductionCrewRole(
        tenant_id=tenant.id,
        department_type="sewing",
        role_key="sewing_operator",
        role_name="Operator",
        sort_order=1,
        is_active=True,
    )
    line = SewingLine(
        tenant_id=tenant.id,
        line_code=f"L{slug}"[:16],
        name="Gap Line",
        is_active=True,
    )
    shift = ProductionShift(
        tenant_id=tenant.id,
        shift_code=f"S{slug}"[:16],
        name="Day",
        start_time=time(8, 0),
        end_time=time(17, 0),
        break_minutes=60,
        is_active=True,
    )
    db.add_all([role, line, shift])
    await db.flush()
    db.add(
        LineCrewDaily(
            tenant_id=tenant.id,
            sewing_line_id=line.id,
            shift_id=shift.id,
            production_date=today,
            crew_role_id=role.id,
            planned_count=20,
            actual_present=16,  # 20% shortfall → GAP band
        )
    )
    emp = Employee(
        tenant_id=tenant.id,
        employee_code=f"E{slug}",
        first_name="Ot",
        last_name="Worker",
        is_active=True,
    )
    db.add(emp)
    await db.flush()
    db.add(
        OvertimeEntry(
            tenant_id=tenant.id,
            employee_id=emp.id,
            work_date=today,
            ot_hours=Decimal("3.5000"),
            status="APPROVED",
        )
    )
    # Other tenant must not leak
    other, _, _ = await create_merch_tenant_with_user(db)
    await db.commit()

    payload = await build_crew_gap_ot_report(db, tenant, production_date=today)
    assert payload["classic_optimiser"] is False
    assert payload["total_shortfall_heads"] == 4
    assert payload["total_advisory_ot_hours"] == "32.00"  # 4 * 8
    assert payload["recorded_approved_ot_hours"] == "3.50"
    assert len(payload["rows"]) == 1
    row = payload["rows"][0]
    assert row["shortfall"] == 4
    assert row["score_band"] == "GAP"
    assert "amount" not in row

    empty = await build_crew_gap_ot_report(db, other, production_date=today)
    assert empty["rows"] == []
    assert empty["recorded_approved_ot_hours"] == "0.00"


@pytest.mark.asyncio
async def test_crew_gap_ot_http_flag_off_404(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await create_merch_tenant_with_user(
        db,
        permissions={"hr.manpower.read": True, "production.planning.read": True},
    )
    async with api_client(db, tenant, user) as c:
        r = await c.get(f"{MP}/crew-gap-ot")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_crew_gap_ot_http_flag_on(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await create_merch_tenant_with_user(
        db,
        permissions={"hr.manpower.read": True, "production.planning.read": True},
    )
    tenant.feature_flags = {**(tenant.feature_flags or {}), "crew_gap_ot_v1": True}
    await db.commit()
    async with api_client(db, tenant, user) as c:
        r = await c.get(f"{MP}/crew-gap-ot", params={"production_date": date.today().isoformat()})
        assert r.status_code == 200
        body = r.json()
        assert body["classic_optimiser"] is False
        assert "rows" in body

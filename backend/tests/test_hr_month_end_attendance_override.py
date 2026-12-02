"""Month-end attendance override: flag gate, tenancy, legacy workflow, payroll calc, stale-run guards.

Run: docker compose exec backend pytest tests/test_hr_month_end_attendance_override.py -q --tb=short
"""

from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.common.authority.attendance_override_workflow import assert_can_class1_approve
from app.common.authority.constants import CLASS1_APPROVAL_APPROVED, CLASS1_APPROVAL_PENDING
from app.common.permissions import PERMISSION_HR_ATTENDANCE_MANAGE
from app.models.hr import Employee
from app.models.hr_attendance import AttendanceEntry
from app.models.hr_attendance_override import AttendanceOverrideLine, AttendanceOverrideSheet
from app.models.hr_leave import LeaveRequest, LeaveType
from app.models.hr_payroll import (
    PayrollCalculationSnapshot,
    PayrollPeriod,
    PayrollRun,
    PayrollRunLine,
    PayrollStructure,
)
from app.modules.hr_attendance.override_service import (
    is_effective_override_for_payroll,
    is_effective_override_row,
)
from tests.bd_hr_fixtures import api_client
from tests.merch_fixtures import create_merch_tenant_with_user

BD = "/api/v1/hr/localization/bd-rmg"
HR = "/api/v1/hr"
PAY = "/api/v1/hr/payroll"
OV = "/api/v1/hr/attendance/overrides"
MANUAL = "/api/v1/hr/attendance/manual"

PERIOD_BODY = {
    "period_code": "2026-11",
    "start_date": "2026-11-01",
    "end_date": "2026-11-30",
    "payment_date": "2026-12-05",
}

BASE_FLAGS = {
    "hr_month_end_attendance_override_v1": True,
    "payroll_auto_calculate_enabled": True,
    "payroll_ot_from_salary_enabled": True,
}


async def _hr_manager(db, *, flags: dict | None = None, role_name: str = "manager"):
    perms = {"hr.access": True, PERMISSION_HR_ATTENDANCE_MANAGE: True}
    tenant, user, role = await create_merch_tenant_with_user(db, permissions=perms)
    role.name = role_name
    await db.commit()
    merged = {**(flags if flags is not None else BASE_FLAGS)}
    authority_on = bool(merged.pop("user_authority_classes_v1", False))
    tenant.feature_flags = {**(tenant.feature_flags or {}), **merged}
    await db.commit()
    async with api_client(db, tenant, user) as c:
        assert (await c.post(f"{BD}/apply")).status_code == 200
    if authority_on:
        tenant.feature_flags = {**(tenant.feature_flags or {}), "user_authority_classes_v1": True}
        await db.commit()
    return tenant, user, role


async def _structure(db, tenant) -> PayrollStructure:
    return (
        await db.execute(
            select(PayrollStructure).where(
                PayrollStructure.tenant_id == tenant.id,
                PayrollStructure.code == "BD-W-G4",
            )
        )
    ).scalar_one()


async def _employee_with_pay(db, tenant, user, *, code: str = "EMP-OV-001", **emp_kw) -> Employee:
    st = await _structure(db, tenant)
    emp = Employee(
        tenant_id=tenant.id,
        employee_code=code,
        first_name="Override",
        joining_date=date(2024, 1, 1),
        is_active=True,
        **emp_kw,
    )
    db.add(emp)
    await db.commit()
    async with api_client(db, tenant, user) as c:
        r = await c.post(
            f"{PAY}/assignments",
            json={
                "employee_id": emp.id,
                "structure_id": st.id,
                "effective_from": "2024-01-01",
                "base_salary": "7050",
            },
        )
        assert r.status_code == 201, r.text
    return emp


async def _period_and_run(c):
    period = (await c.post(f"{PAY}/periods", json=PERIOD_BODY)).json()
    run = (await c.post(f"{PAY}/runs", json={"period_id": period["id"], "run_date": "2026-11-30"})).json()
    return period, run


def _employee_row(preview_body: dict, emp_id: int) -> dict:
    for row in preview_body["employees"]:
        if row["employee_id"] == emp_id:
            return row
    raise AssertionError(f"employee {emp_id} not in preview")


async def _latest_snapshot_trace(db, tenant_id: int, run_id: int, employee_id: int) -> dict:
    line = (
        await db.execute(
            select(PayrollRunLine).where(
                PayrollRunLine.tenant_id == tenant_id,
                PayrollRunLine.run_id == run_id,
                PayrollRunLine.employee_id == employee_id,
            )
        )
    ).scalar_one()
    snap = (
        await db.execute(
            select(PayrollCalculationSnapshot)
            .where(
                PayrollCalculationSnapshot.tenant_id == tenant_id,
                PayrollCalculationSnapshot.payroll_run_line_id == line.id,
            )
            .order_by(PayrollCalculationSnapshot.id.desc())
        )
    ).scalars().first()
    assert snap is not None and isinstance(snap.trace_json, dict)
    return snap.trace_json


@pytest.mark.asyncio
async def test_flag_off_api_404_and_payroll_uses_daily_attendance(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await _hr_manager(db, flags={**BASE_FLAGS, "hr_month_end_attendance_override_v1": False})
    emp = await _employee_with_pay(db, tenant, user)
    period = PayrollPeriod(
        tenant_id=tenant.id,
        period_code="2026-11",
        start_date=date(2026, 11, 1),
        end_date=date(2026, 11, 30),
        payment_date=date(2026, 12, 5),
        status="OPEN",
        is_locked=False,
    )
    db.add(period)
    await db.flush()
    sheet = AttendanceOverrideSheet(
        tenant_id=tenant.id,
        period_id=period.id,
        status="ACTIVE",
        working_days_count=Decimal("26"),
        activated_at=datetime.utcnow(),
        created_by=user.id,
    )
    db.add(sheet)
    await db.flush()
    db.add(
        AttendanceOverrideLine(
            tenant_id=tenant.id,
            sheet_id=sheet.id,
            employee_id=emp.id,
            working_days_in_window=Decimal("26"),
            absent_days=Decimal("10"),
            ot_hours=Decimal("20"),
            updated_by=user.id,
            updated_at=datetime.utcnow(),
        )
    )
    db.add(
        AttendanceEntry(
            tenant_id=tenant.id,
            employee_id=emp.id,
            attendance_date=date(2026, 11, 3),
            in_time=time(8, 0),
            out_time=time(17, 0),
            status="PRESENT",
            source="MANUAL",
        )
    )
    await db.commit()

    async with api_client(db, tenant, user) as c:
        assert (await c.get(OV)).status_code == 404
        assert (await c.post(OV, json={"period_id": period.id})).status_code == 404
        run = (await c.post(f"{PAY}/runs", json={"period_id": period.id, "run_date": "2026-11-30"})).json()
        preview = (await c.post(f"{PAY}/runs/{run['id']}/auto-calculate/preview")).json()
        row = _employee_row(preview, emp.id)
        trace = row.get("trace") or {}
        assert trace.get("attendance_source") != "MONTH_END_OVERRIDE"
        assert Decimal(row["absent_days"]) != Decimal("10")


@pytest.mark.asyncio
async def test_cross_tenant_denial(db_session_integration):
    db = db_session_integration
    tenant_a, user_a, _ = await _hr_manager(db)
    emp_a = await _employee_with_pay(db, tenant_a, user_a, code="EMP-OV-A1")
    tenant_b, user_b, _ = await _hr_manager(db)
    await _employee_with_pay(db, tenant_b, user_b, code="EMP-OV-B1")

    async with api_client(db, tenant_a, user_a) as c:
        period, _run = await _period_and_run(c)
        sheet = (await c.post(OV, json={"period_id": period["id"]})).json()
        sheet_id = sheet["id"]

    async with api_client(db, tenant_b, user_b) as c:
        assert (await c.get(f"{OV}/{sheet_id}")).status_code == 404
        assert (await c.patch(f"{OV}/{sheet_id}/lines/{emp_a.id}", json={"absent_days": "1"})).status_code == 404
        assert (await c.post(OV, json={"period_id": period["id"]})).status_code == 404


@pytest.mark.asyncio
async def test_legacy_override_workflow_and_payroll(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await _hr_manager(db)
    emp = await _employee_with_pay(db, tenant, user)
    lt = LeaveType(tenant_id=tenant.id, name="Annual", code="ANN", is_paid=True)
    db.add(lt)
    await db.flush()
    db.add(
        LeaveRequest(
            tenant_id=tenant.id,
            employee_id=emp.id,
            leave_type_id=lt.id,
            from_date=date(2026, 11, 10),
            to_date=date(2026, 11, 10),
            days_requested="1",
            status="APPROVED",
            requested_by=user.id,
        )
    )
    db.add(
        AttendanceEntry(
            tenant_id=tenant.id,
            employee_id=emp.id,
            attendance_date=date(2026, 11, 4),
            in_time=time(8, 0),
            out_time=time(17, 0),
            status="PRESENT",
            source="MANUAL",
        )
    )
    await db.commit()

    async with api_client(db, tenant, user) as c:
        period, run = await _period_and_run(c)
        created = await c.post(OV, json={"period_id": period["id"]})
        assert created.status_code == 200, created.text
        sheet = created.json()
        sheet_id = sheet["id"]
        again = await c.post(OV, json={"period_id": period["id"]})
        assert again.status_code == 200
        assert again.json()["id"] == sheet_id

        assert (
            await c.patch(
                f"{OV}/{sheet_id}/lines/{emp.id}",
                json={"absent_days": "5", "ot_hours": "12", "remarks": "DR"},
            )
        ).status_code == 200
        assert (
            await c.post(f"{OV}/{sheet_id}/activate", json={"reason": "Server down for two weeks"})
        ).status_code == 200

        preview = (await c.post(f"{PAY}/runs/{run['id']}/auto-calculate/preview")).json()
        row = _employee_row(preview, emp.id)
        assert preview["attendance_override_active"] is True
        assert Decimal(row["absent_days"]) == Decimal("5")
        assert Decimal(row["ot_hours"]) == Decimal("12")
        assert Decimal(row["paid_leave_days"]) == 0
        assert any("Month-end attendance override is ACTIVE" in w for w in preview.get("warnings", []))

        await c.post(
            f"{MANUAL}/in",
            json={"employee_id": emp.id, "work_date": "2026-11-20", "in_time": "08:00", "reason": "Still open"},
        )
        assert (await c.post(f"{PAY}/runs/{run['id']}/auto-calculate/apply", json={})).status_code == 200
        trace = await _latest_snapshot_trace(db, tenant.id, run["id"], emp.id)
        assert trace.get("attendance_source") == "MONTH_END_OVERRIDE"
        assert (await c.post(f"{PAY}/runs/{run['id']}/finalize")).status_code == 200

        assert (await c.post(f"{PAY}/runs/{run['id']}/reject", json={"note": "Reopen for inactive override test"})).status_code == 200
        assert (
            await c.post(f"{OV}/{sheet_id}/deactivate", json={"reason": "Back to daily attendance"})
        ).status_code == 200
        await c.post(
            f"{MANUAL}/out",
            json={"employee_id": emp.id, "work_date": "2026-11-20", "out_time": "17:00", "reason": "Close first open"},
        )
        run2 = (await c.post(f"{PAY}/runs", json={"period_id": period["id"], "run_date": "2026-11-30"})).json()
        await c.post(
            f"{MANUAL}/in",
            json={"employee_id": emp.id, "work_date": "2026-11-21", "in_time": "08:00", "reason": "Open again"},
        )
        assert (await c.post(f"{PAY}/runs/{run2['id']}/auto-calculate/apply", json={})).status_code == 200
        fin2 = await c.post(f"{PAY}/runs/{run2['id']}/finalize")
        assert fin2.status_code == 409 and "Missing OUT" in fin2.text

        await c.post(
            f"{MANUAL}/out",
            json={"employee_id": emp.id, "work_date": "2026-11-21", "out_time": "17:00", "reason": "Closed"},
        )
        assert (await c.post(f"{PAY}/runs/{run2['id']}/auto-calculate/apply", json={})).status_code == 200
        assert (await c.post(f"{PAY}/runs/{run2['id']}/finalize")).status_code == 200


@pytest.mark.asyncio
async def test_seed_includes_mid_period_leaver_excludes_long_inactive(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await _hr_manager(db)
    await _employee_with_pay(db, tenant, user, code="EMP-OV-MAIN")
    st = await _structure(db, tenant)
    leaver = Employee(
        tenant_id=tenant.id,
        employee_code="EMP-OV-LEAVE",
        first_name="Leaver",
        joining_date=date(2024, 1, 1),
        exit_date=date(2026, 11, 15),
        is_active=False,
    )
    ghost = Employee(
        tenant_id=tenant.id,
        employee_code="EMP-OV-GHOST",
        first_name="Ghost",
        joining_date=date(2024, 1, 1),
        is_active=False,
        exit_date=None,
    )
    db.add_all([leaver, ghost])
    await db.commit()
    async with api_client(db, tenant, user) as c:
        await c.post(
            f"{PAY}/assignments",
            json={"employee_id": leaver.id, "structure_id": st.id, "effective_from": "2024-01-01", "base_salary": "6000"},
        )
        period = (await c.post(f"{PAY}/periods", json=PERIOD_BODY)).json()
        sheet = (await c.post(OV, json={"period_id": period["id"]})).json()
        detail = (await c.get(f"{OV}/{sheet['id']}")).json()
        codes = {ln["employee_code"] for ln in detail["lines"]}
        assert "EMP-OV-MAIN" in codes
        assert "EMP-OV-LEAVE" in codes
        assert "EMP-OV-GHOST" not in codes


@pytest.mark.asyncio
async def test_missing_override_line_warning_and_zeros(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await _hr_manager(db)
    main = await _employee_with_pay(db, tenant, user, code="EMP-OV-M1")
    st = await _structure(db, tenant)
    async with api_client(db, tenant, user) as c:
        period, run = await _period_and_run(c)
        sheet = (await c.post(OV, json={"period_id": period["id"]})).json()
    late = Employee(
        tenant_id=tenant.id,
        employee_code="EMP-OV-LATE",
        first_name="LateHire",
        joining_date=date(2026, 11, 1),
        is_active=True,
    )
    db.add(late)
    await db.commit()
    async with api_client(db, tenant, user) as c:
        await c.post(
            f"{PAY}/assignments",
            json={"employee_id": late.id, "structure_id": st.id, "effective_from": "2026-11-01", "base_salary": "6000"},
        )
        await c.post(f"{OV}/{sheet['id']}/activate", json={"reason": "Disaster recovery month"})
        preview = (await c.post(f"{PAY}/runs/{run['id']}/auto-calculate/preview")).json()
        row = _employee_row(preview, late.id)
        assert Decimal(row["absent_days"]) == 0 and Decimal(row["ot_hours"]) == 0
        assert any("No month-end override line" in w for w in row.get("warnings", []))
        assert preview["attendance_override_active"] is True
        assert Decimal(_employee_row(preview, main.id)["absent_days"]) == 0


@pytest.mark.asyncio
async def test_overtime_off_and_ot_from_salary_paths(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await _hr_manager(db)
    emp = await _employee_with_pay(db, tenant, user)
    async with api_client(db, tenant, user) as c:
        period, run = await _period_and_run(c)
        sheet = (await c.post(OV, json={"period_id": period["id"]})).json()
        await c.patch(f"{OV}/{sheet['id']}/lines/{emp.id}", json={"ot_hours": "8"})
        await c.post(f"{OV}/{sheet['id']}/activate", json={"reason": "OT path test"})
        prev_on = (await c.post(f"{PAY}/runs/{run['id']}/auto-calculate/preview")).json()
        row_on = _employee_row(prev_on, emp.id)
        assert prev_on["attendance_override_active"] is True
        assert Decimal(row_on["ot_hours"]) == Decimal("8")
        assert Decimal(row_on["overtime_amount"]) > 0

        await c.put(
            f"{HR}/employees/{emp.id}/pay-benefits",
            json={"benefits": [{"benefit_code": "OVERTIME", "enabled": False}]},
        )
        prev_off = (await c.post(f"{PAY}/runs/{run['id']}/auto-calculate/preview")).json()
        row_off = _employee_row(prev_off, emp.id)
        assert Decimal(row_off["overtime_amount"]) == 0
        assert Decimal(row_off["ot_hours"]) == 0
        assert any("Overtime is switched off" in w for w in row_off.get("warnings", []))


@pytest.mark.asyncio
async def test_blocking_payroll_run_blocks_line_edit_and_deactivate(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await _hr_manager(db)
    emp = await _employee_with_pay(db, tenant, user)
    async with api_client(db, tenant, user) as c:
        period, run = await _period_and_run(c)
        sheet = (await c.post(OV, json={"period_id": period["id"]})).json()
        await c.post(f"{OV}/{sheet['id']}/activate", json={"reason": "Blocker test"})
        assert (await c.post(f"{PAY}/runs/{run['id']}/auto-calculate/apply", json={})).status_code == 200
        assert (await c.post(f"{PAY}/runs/{run['id']}/finalize")).status_code == 200

        patch = await c.patch(f"{OV}/{sheet['id']}/lines/{emp.id}", json={"absent_days": "1"})
        assert patch.status_code == 409 and "finalized" in patch.text.lower()
        deact = await c.post(f"{OV}/{sheet['id']}/deactivate", json={"reason": "Try undo"})
        assert deact.status_code == 409 and "blocks" in deact.text.lower()


@pytest.mark.asyncio
async def test_stale_run_guard_after_deactivate_requires_recalculate(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await _hr_manager(db)
    emp = await _employee_with_pay(db, tenant, user)
    async with api_client(db, tenant, user) as c:
        period, run = await _period_and_run(c)
        sheet = (await c.post(OV, json={"period_id": period["id"]})).json()
        await c.patch(f"{OV}/{sheet['id']}/lines/{emp.id}", json={"absent_days": "2"})
        await c.post(f"{OV}/{sheet['id']}/activate", json={"reason": "Stale guard"})
        assert (await c.post(f"{PAY}/runs/{run['id']}/auto-calculate/apply", json={})).status_code == 200

        await c.post(f"{OV}/{sheet['id']}/deactivate", json={"reason": "Revert override"})
        stale = await c.post(f"{PAY}/runs/{run['id']}/finalize")
        assert stale.status_code == 409 and "no longer active" in stale.text.lower()

        assert (await c.post(f"{PAY}/runs/{run['id']}/auto-calculate/apply", json={"force": True})).status_code == 200
        assert (await c.post(f"{PAY}/runs/{run['id']}/finalize")).status_code == 200


@pytest.mark.asyncio
async def test_period_finalize_seals_override_sheets(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await _hr_manager(db)
    await _employee_with_pay(db, tenant, user)

    async with api_client(db, tenant, user) as c:
        pending_period = (await c.post(f"{PAY}/periods", json={**PERIOD_BODY, "period_code": "2026-10"})).json()
        pending_sheet = (await c.post(OV, json={"period_id": pending_period["id"]})).json()
        await c.post(f"{OV}/{pending_sheet['id']}/activate", json={"reason": "Pending class1"})
        row = await db.get(AttendanceOverrideSheet, pending_sheet["id"])
        row.class1_approval_status = CLASS1_APPROVAL_PENDING
        await db.commit()
        blocked = await c.post(f"{PAY}/periods/{pending_period['id']}/finalize")
        assert blocked.status_code == 409 and "Class 1" in blocked.text

        approved_period = (await c.post(f"{PAY}/periods", json={**PERIOD_BODY, "period_code": "2026-09"})).json()
        approved_sheet = (await c.post(OV, json={"period_id": approved_period["id"]})).json()
        await c.post(f"{OV}/{approved_sheet['id']}/activate", json={"reason": "Approved path"})
        appr_row = await db.get(AttendanceOverrideSheet, approved_sheet["id"])
        appr_row.class1_approval_status = CLASS1_APPROVAL_APPROVED
        await db.commit()
        out = await c.post(f"{PAY}/periods/{approved_period['id']}/finalize")
        assert out.status_code == 200
        body = out.json()
        assert body["attendance_override_active"] is True
        sealed = await db.get(AttendanceOverrideSheet, approved_sheet["id"])
        assert sealed.status == "LOCKED"

        draft_period = (await c.post(f"{PAY}/periods", json={**PERIOD_BODY, "period_code": "2026-08"})).json()
        draft_sheet = (await c.post(OV, json={"period_id": draft_period["id"]})).json()
        assert draft_sheet["status"] == "DRAFT"
        closed = await c.post(f"{PAY}/periods/{draft_period['id']}/finalize")
        assert closed.status_code == 200
        assert closed.json()["attendance_override_active"] is False
        unused = await db.get(AttendanceOverrideSheet, draft_sheet["id"])
        assert unused.status == "CLOSED"
        assert unused.activated_at is None


@pytest.mark.asyncio
async def test_authority_chain_double_recommend_blocked(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await _hr_manager(
        db,
        flags={**BASE_FLAGS, "user_authority_classes_v1": True},
    )
    user.is_tenant_super_admin = True
    user.authority_class = "CLASS_2"
    await db.commit()
    await _employee_with_pay(db, tenant, user)
    async with api_client(db, tenant, user) as c:
        period = (await c.post(f"{PAY}/periods", json={**PERIOD_BODY, "period_code": "2026-07"})).json()
        sheet = (await c.post(OV, json={"period_id": period["id"]})).json()
        await c.post(f"{OV}/{sheet['id']}/submit", json={"reason": "Authority chain test"})
        await c.post(f"{OV}/{sheet['id']}/check")
        assert (await c.post(f"{OV}/{sheet['id']}/recommend")).status_code == 200
        again = await c.post(f"{OV}/{sheet['id']}/recommend")
        assert again.status_code == 409
        legacy = await c.post(f"{OV}/{sheet['id']}/activate", json={"reason": "Bypass"})
        assert legacy.status_code == 409 and "class approval" in legacy.text.lower()


def test_effective_override_predicate_unit():
    draft = SimpleNamespace(status="DRAFT", activated_at=None)
    active = SimpleNamespace(status="ACTIVE", activated_at=datetime.utcnow())
    locked_used = SimpleNamespace(status="LOCKED", activated_at=datetime.utcnow())
    locked_unused = SimpleNamespace(status="LOCKED", activated_at=None)
    assert is_effective_override_row(None) is False
    assert is_effective_override_row(draft) is False
    assert is_effective_override_row(active) is True
    assert is_effective_override_row(locked_used) is True
    assert is_effective_override_row(locked_unused) is False
    flags_on = {"hr_month_end_attendance_override_v1": True}
    flags_off = {"hr_month_end_attendance_override_v1": False}
    assert is_effective_override_for_payroll(flags_on, active) is True
    assert is_effective_override_for_payroll(flags_off, active) is False
    assert is_effective_override_for_payroll(flags_on, draft) is False


@pytest.mark.asyncio
async def test_class1_approve_sod_blocks_prior_actor():
    sheet = SimpleNamespace(
        status="ACTIVE",
        class1_approval_status=CLASS1_APPROVAL_PENDING,
        entered_by=10,
        checked_by=11,
        recommended_by=99,
    )
    user = SimpleNamespace(
        id=99,
        tenant_id=1,
        is_tenant_super_admin=False,
        authority_class="CLASS_1",
    )
    with patch(
        "app.common.authority.attendance_override_workflow._require_hr_module",
        new_callable=AsyncMock,
    ):
        with pytest.raises(HTTPException) as exc:
            await assert_can_class1_approve(
                None,
                user=user,
                sheet=sheet,
                feature_flags={"user_authority_classes_v1": True},
            )
    assert exc.value.status_code == 403
    assert "Separation of duties" in exc.value.detail
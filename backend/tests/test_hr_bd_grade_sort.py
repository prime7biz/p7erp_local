"""Step 0: set current Gazette wage grades for existing workers from job titles.

Run: docker compose exec backend pytest tests/test_hr_bd_grade_sort.py -q
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import func, select

from app.models.hr import Designation, Employee
from app.models.hr_bd import HrBdEmployeeWageAssignment, HrBdWageScheduleRate
from app.models.hr_payroll import PayrollStructure
from app.modules.hr_localization.grade_sort_service import suggest
from tests.bd_hr_fixtures import api_client
from tests.merch_fixtures import create_merch_tenant_with_user

URL = "/api/v1/hr/localization/bd-rmg"
PAY = "/api/v1/hr/payroll"


# --- Pure title rules (no database) ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("title", "category", "rate"),
    [
        ("Sewing Operator", "WORKER", "W-G2"),
        ("Machine Operator", "WORKER", "W-G2"),
        ("Quality Inspector", "WORKER", "W-G2"),
        ("Iron Man", "WORKER", "W-G2"),
        ("Packing Man", "WORKER", "W-G2"),
        ("Folding Man", "WORKER", "W-G2"),
        ("Senior Operator", "WORKER", "W-G1"),
        ("Junior Operator", "WORKER", "W-G3"),
        ("Helper", "WORKER", "W-G4"),
        ("Sewing Helper", "WORKER", "W-G4"),
        ("Assistant Operator", "WORKER", "W-G4"),
        ("Apprentice Worker", "WORKER", "W-APP"),
        ("HR Manager", "MANAGEMENT", None),
        ("Merchandiser", "MANAGEMENT", None),
        ("Production Supervisor", "MANAGEMENT", None),
        ("Line Incharge", "MANAGEMENT", None),
        ("Lab Technician", "MANAGEMENT", None),
    ],
)
def test_title_suggestions_for_worker_and_management_titles(title, category, rate):
    result = suggest(title)
    assert result.category == category
    assert result.rate_code == rate


@pytest.mark.parametrize("title", ["Assistant Store Keeper", "Store Keeper", "Driver", "Random Thing", None, ""])
def test_unclear_titles_are_left_for_hr(title):
    result = suggest(title)
    assert result.category is None
    assert result.rate_code is None


# --- Database helpers ------------------------------------------------------------------------------


async def _setup(db, *, role_name="manager"):
    tenant, user, role = await create_merch_tenant_with_user(db, permissions={"hr.access": True})
    role.name = "manager"
    await db.commit()
    async with api_client(db, tenant, user) as c:
        assert (await c.post(f"{URL}/apply")).status_code == 200
        rs_id = (await c.post(f"{URL}/rules/seed-official")).json()["rule_set"]["id"]
        assert (await c.post(f"{URL}/rules/{rs_id}/approve")).status_code == 200
    role.name = role_name
    await db.commit()
    await db.refresh(tenant)
    return tenant, user, role


async def _designation(db, tenant, code, title):
    row = Designation(tenant_id=tenant.id, code=code, title=title, is_active=True)
    db.add(row)
    await db.commit()
    return row


async def _employee(db, tenant, code, designation=None, joined=date(2024, 3, 1), category=None):
    emp = Employee(
        tenant_id=tenant.id,
        employee_code=code,
        first_name=code,
        joining_date=joined,
        is_active=True,
        designation_id=designation.id if designation else None,
        employee_category=category,
    )
    db.add(emp)
    await db.commit()
    return emp


async def _rate(db, tenant, code):
    return (
        await db.execute(
            select(HrBdWageScheduleRate).where(HrBdWageScheduleRate.tenant_id == tenant.id, HrBdWageScheduleRate.rate_code == code)
        )
    ).scalar_one()


async def _assignment_count(db, tenant, emp):
    return (
        await db.execute(
            select(func.count()).select_from(HrBdEmployeeWageAssignment).where(
                HrBdEmployeeWageAssignment.tenant_id == tenant.id, HrBdEmployeeWageAssignment.employee_id == emp.id
            )
        )
    ).scalar_one()


# --- Preview and apply -----------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_preview_suggests_grades_and_flags_structure_mismatch(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await _setup(db)
    sew = await _designation(db, tenant, "DS-T1", "Sewing Operator")
    helper = await _designation(db, tenant, "DS-T2", "Helper")
    hr_mgr = await _designation(db, tenant, "DS-T3", "HR Manager")
    worker = await _employee(db, tenant, "W-SEW", sew, joined=date(2024, 3, 1))
    old_helper = await _employee(db, tenant, "W-HLP", helper, joined=date(2018, 1, 1))
    manager = await _employee(db, tenant, "M-HR", hr_mgr)
    mismatch = await _employee(db, tenant, "W-MIS", sew, joined=date(2024, 2, 1))
    g4 = await _rate(db, tenant, "W-G4")
    st_g2 = (await db.execute(select(PayrollStructure).where(PayrollStructure.tenant_id == tenant.id, PayrollStructure.code == "BD-W-G2"))).scalar_one()
    async with api_client(db, tenant, user) as c:
        assert (await c.post(f"{URL}/wage-assignments", json={"employee_id": mismatch.id, "wage_rate_id": g4.id, "effective_from": "2024-02-01"})).status_code == 201
        assert (await c.post(f"{PAY}/assignments", json={"employee_id": mismatch.id, "structure_id": st_g2.id, "effective_from": "2024-02-01", "base_salary": "7882"})).status_code == 201
        r = await c.get(f"{URL}/grade-sort/preview")
        assert r.status_code == 200, r.text
        body = r.json()
    rows = {row["employee_code"]: row for row in body["rows"]}
    assert rows["W-SEW"]["suggested_action"] == "GRADE" and rows["W-SEW"]["suggested_rate_code"] == "W-G2"
    assert rows["W-SEW"]["start_date"] == "2024-03-01"
    assert rows["W-HLP"]["suggested_rate_code"] == "W-G4" and rows["W-HLP"]["start_date"] == "2023-12-01"
    assert rows["M-HR"]["suggested_action"] == "MANAGEMENT_EXEMPT"
    assert rows["W-MIS"]["suggested_action"] == "HAS_GRADE" and rows["W-MIS"]["grade_structure_mismatch"] is True
    assert body["truncated"] is False and body["total_active"] == len(body["rows"])
    assert worker.id and old_helper.id and manager.id


@pytest.mark.asyncio
async def test_preview_reports_truncation_when_limit_is_small(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await _setup(db)
    await _employee(db, tenant, "T-1")
    await _employee(db, tenant, "T-2")
    async with api_client(db, tenant, user) as c:
        body = (await c.get(f"{URL}/grade-sort/preview", params={"limit": 1})).json()
    assert len(body["rows"]) == 1
    assert body["truncated"] is True and body["total_active"] >= 2


@pytest.mark.asyncio
async def test_apply_writes_grades_once_and_repeat_is_skipped(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await _setup(db)
    sew = await _designation(db, tenant, "DS-A1", "Sewing Operator")
    hr_mgr = await _designation(db, tenant, "DS-A2", "HR Manager")
    worker = await _employee(db, tenant, "A-W1", sew, joined=date(2024, 3, 1))
    manager = await _employee(db, tenant, "A-M1", hr_mgr)
    g2 = await _rate(db, tenant, "W-G2")
    body = {
        "request_id": "grade-sort-test-001",
        "items": [
            {"employee_id": worker.id, "action": "GRADE", "wage_rate_id": g2.id},
            {"employee_id": manager.id, "action": "MANAGEMENT_EXEMPT"},
        ],
    }
    async with api_client(db, tenant, user) as c:
        first = await c.post(f"{URL}/grade-sort/apply", json=body)
        assert first.status_code == 200, first.text
        assert first.json()["assigned"] == ["A-W1"] and first.json()["management_exempt"] == ["A-M1"]
        again = await c.post(f"{URL}/grade-sort/apply", json={**body, "request_id": "grade-sort-test-002"})
        assert again.status_code == 200, again.text
        assert set(again.json()["skipped"]) == {"A-W1", "A-M1"}
    assert await _assignment_count(db, tenant, worker) == 1
    await db.refresh(manager)
    assert manager.employee_category == "MANAGEMENT"


@pytest.mark.asyncio
async def test_apply_is_all_or_nothing_on_bad_input(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await _setup(db)
    sew = await _designation(db, tenant, "DS-B1", "Sewing Operator")
    worker = await _employee(db, tenant, "B-W1", sew)
    other = await _employee(db, tenant, "B-W2", sew)
    g2 = await _rate(db, tenant, "W-G2")
    async with api_client(db, tenant, user) as c:
        duplicate = await c.post(
            f"{URL}/grade-sort/apply",
            json={"request_id": "grade-sort-dup-001", "items": [
                {"employee_id": worker.id, "action": "GRADE", "wage_rate_id": g2.id},
                {"employee_id": worker.id, "action": "GRADE", "wage_rate_id": g2.id},
            ]},
        )
        assert duplicate.status_code == 400
        missing_rate = await c.post(
            f"{URL}/grade-sort/apply",
            json={"request_id": "grade-sort-bad-002", "items": [
                {"employee_id": worker.id, "action": "GRADE", "wage_rate_id": g2.id},
                {"employee_id": other.id, "action": "GRADE", "wage_rate_id": 999999},
            ]},
        )
        assert missing_rate.status_code == 404
    assert await _assignment_count(db, tenant, worker) == 0


@pytest.mark.asyncio
async def test_apply_refuses_another_tenants_employee_and_grade(db_session_integration):
    db = db_session_integration
    tenant, _, _ = await _setup(db)
    other, other_user, _ = await _setup(db)
    sew = await _designation(db, tenant, "DS-X1", "Sewing Operator")
    worker = await _employee(db, tenant, "X-W1", sew)
    g2 = await _rate(db, tenant, "W-G2")
    async with api_client(db, other, other_user) as c:
        r = await c.post(
            f"{URL}/grade-sort/apply",
            json={"request_id": "grade-sort-xt-001", "items": [{"employee_id": worker.id, "action": "GRADE", "wage_rate_id": g2.id}]},
        )
    assert r.status_code == 404
    assert await _assignment_count(db, tenant, worker) == 0


@pytest.mark.asyncio
async def test_clerk_cannot_preview_or_apply(db_session_integration):
    db = db_session_integration
    tenant, user, role = await _setup(db, role_name="clerk")
    async with api_client(db, tenant, user) as c:
        assert (await c.get(f"{URL}/grade-sort/preview")).status_code == 403
        r = await c.post(f"{URL}/grade-sort/apply", json={"request_id": "grade-sort-perm-01", "items": [{"employee_id": 1, "action": "SKIP"}]})
        assert r.status_code == 403


@pytest.mark.asyncio
async def test_apply_is_refused_while_change_approval_is_on(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await _setup(db)
    sew = await _designation(db, tenant, "DS-C1", "Sewing Operator")
    worker = await _employee(db, tenant, "C-W1", sew)
    tenant.feature_flags = {**(tenant.feature_flags or {}), "hr_employee_change_approval": True}
    await db.commit()
    g2 = await _rate(db, tenant, "W-G2")
    async with api_client(db, tenant, user) as c:
        r = await c.post(
            f"{URL}/grade-sort/apply",
            json={"request_id": "grade-sort-cr-0001", "items": [{"employee_id": worker.id, "action": "GRADE", "wage_rate_id": g2.id}]},
        )
    assert r.status_code == 409
    assert await _assignment_count(db, tenant, worker) == 0


@pytest.mark.asyncio
async def test_minimum_wage_check_exempts_management_without_grade(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await _setup(db)
    hr_mgr = await _designation(db, tenant, "DS-M1", "HR Manager")
    manager = await _employee(db, tenant, "MW-M1", hr_mgr, category="MANAGEMENT")
    async with api_client(db, tenant, user) as c:
        body = (await c.get(f"{URL}/rules/preview/minimum-wage")).json()
    row = next(r for r in body["employees"] if r["employee_id"] == manager.id)
    assert row["status"] == "exempt_management"
    assert body["truncated"] is False

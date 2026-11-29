"""HR salary cost: monthly bill of active staff and month-to-date accrual (read-only).

Run: docker compose exec backend pytest tests/test_hr_salary_cost.py -q
"""

from __future__ import annotations

import calendar
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.common.business_date import today_local
from app.models.hr import Employee
from app.models.hr_allowance import HrAllowanceEntry, HrAllowanceRule
from app.models.hr_payroll import PayrollStructure
from tests.bd_hr_fixtures import api_client
from tests.merch_fixtures import create_merch_tenant_with_user

URL = "/api/v1/hr/dashboard/salary-cost"
BD = "/api/v1/hr/localization/bd-rmg"
PAY = "/api/v1/hr/payroll"
W_G2_GROSS = Decimal("14273")  # Gazette grade W-G2 gross; the BD-W-G2 structure reproduces it


async def _setup(db, *, role_name="manager"):
    tenant, user, role = await create_merch_tenant_with_user(db, permissions={"hr.access": True})
    role.name = "manager"
    await db.commit()
    async with api_client(db, tenant, user) as c:
        assert (await c.post(f"{BD}/apply")).status_code == 200
        rs_id = (await c.post(f"{BD}/rules/seed-official")).json()["rule_set"]["id"]
        assert (await c.post(f"{BD}/rules/{rs_id}/approve")).status_code == 200
    role.name = role_name
    await db.commit()
    await db.refresh(tenant)
    return tenant, user, role


async def _worker(db, tenant, code, *, joined=date(2020, 1, 1)):
    emp = Employee(tenant_id=tenant.id, employee_code=code, first_name=code, joining_date=joined, is_active=True)
    db.add(emp)
    await db.commit()
    st = (
        await db.execute(select(PayrollStructure).where(PayrollStructure.tenant_id == tenant.id, PayrollStructure.code == "BD-W-G2"))
    ).scalar_one()
    return emp, st


def _expected_accrued(as_of: date, gross: Decimal) -> str:
    days_in_month = calendar.monthrange(as_of.year, as_of.month)[1]
    return str((gross * (Decimal(as_of.day) / Decimal(days_in_month))).quantize(Decimal("0.0001")))


@pytest.mark.asyncio
async def test_monthly_bill_and_accrual_to_date(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await _setup(db)
    emp, st = await _worker(db, tenant, "SC-W1")
    async with api_client(db, tenant, user) as c:
        assert (await c.post(f"{PAY}/assignments", json={"employee_id": emp.id, "structure_id": st.id, "effective_from": "2020-01-01", "base_salary": "7882"})).status_code == 201
        r = await c.get(URL)
        assert r.status_code == 200, r.text
        body = r.json()
    as_of = today_local(tenant)
    assert body["allowed"] is True
    assert body["totals"]["monthly_salary_bill"] == str(W_G2_GROSS.quantize(Decimal("0.0001")))
    assert body["totals"]["accrued_salary_to_date"] == _expected_accrued(as_of, W_G2_GROSS)
    assert body["headcount_costed"] == 1 and body["headcount_without_salary"] == 0
    assert body["by_grade"] == [
        {
            "name": "W-G2",
            "headcount": 1,
            "monthly_salary": str(W_G2_GROSS.quantize(Decimal("0.0001"))),
            "accrued_salary": _expected_accrued(as_of, W_G2_GROSS),
            "overtime_to_date": "0.0000",
            "allowances_to_date": "0.0000",
        }
    ]
    assert body["days_elapsed"] == as_of.day


@pytest.mark.asyncio
async def test_employee_without_salary_is_counted_but_not_costed(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await _setup(db)
    db.add(Employee(tenant_id=tenant.id, employee_code="SC-NOPAY", first_name="NoPay", joining_date=date(2020, 1, 1), is_active=True))
    await db.commit()
    async with api_client(db, tenant, user) as c:
        body = (await c.get(URL)).json()
    assert body["headcount_active"] == 1
    assert body["headcount_without_salary"] == 1
    assert body["totals"]["monthly_salary_bill"] == "0.0000"


@pytest.mark.asyncio
async def test_only_approved_allowances_count_to_date(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await _setup(db)
    emp, st = await _worker(db, tenant, "SC-AL1")
    rule = HrAllowanceRule(
        tenant_id=tenant.id, code="TIFFIN", name="Tiffin", bill_type="TIFFIN", eligibility_basis="PRESENT",
        amount=Decimal("50"), effective_from=date(2020, 1, 1), status="APPROVED",
    )
    db.add(rule)
    await db.flush()
    as_of = today_local(tenant)
    db.add_all([
        HrAllowanceEntry(tenant_id=tenant.id, employee_id=emp.id, work_date=as_of, rule_id=rule.id, amount=Decimal("50"), status="APPROVED"),
    ])
    await db.commit()
    rule2 = HrAllowanceRule(
        tenant_id=tenant.id, code="LUNCH", name="Lunch", bill_type="LUNCH", eligibility_basis="PRESENT",
        amount=Decimal("70"), effective_from=date(2020, 1, 1), status="APPROVED",
    )
    db.add(rule2)
    await db.flush()
    db.add(HrAllowanceEntry(tenant_id=tenant.id, employee_id=emp.id, work_date=as_of, rule_id=rule2.id, amount=Decimal("70"), status="PENDING"))
    await db.commit()
    async with api_client(db, tenant, user) as c:
        assert (await c.post(f"{PAY}/assignments", json={"employee_id": emp.id, "structure_id": st.id, "effective_from": "2020-01-01", "base_salary": "7882"})).status_code == 201
        body = (await c.get(URL)).json()
    assert body["totals"]["allowances_to_date"] == "50.0000"


@pytest.mark.asyncio
async def test_clerk_gets_no_money(db_session_integration):
    db = db_session_integration
    tenant, user, role = await _setup(db)
    emp, st = await _worker(db, tenant, "SC-CLK")
    async with api_client(db, tenant, user) as c:
        assert (await c.post(f"{PAY}/assignments", json={"employee_id": emp.id, "structure_id": st.id, "effective_from": "2020-01-01", "base_salary": "7882"})).status_code == 201
    role.name = "clerk"
    await db.commit()
    async with api_client(db, tenant, user) as c:
        r = await c.get(URL)
        assert r.status_code == 200, r.text
        body = r.json()
    assert body == {"allowed": False}


@pytest.mark.asyncio
async def test_salary_cost_is_tenant_isolated(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await _setup(db)
    other, other_user, _ = await _setup(db)
    emp, st = await _worker(db, tenant, "SC-ISO")
    async with api_client(db, tenant, user) as c:
        assert (await c.post(f"{PAY}/assignments", json={"employee_id": emp.id, "structure_id": st.id, "effective_from": "2020-01-01", "base_salary": "7882"})).status_code == 201
    async with api_client(db, other, other_user) as c:
        body = (await c.get(URL)).json()
    assert body["headcount_active"] == 0
    assert body["totals"]["monthly_salary_bill"] == "0.0000"

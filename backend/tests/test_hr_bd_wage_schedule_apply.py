"""Bulk 'Apply new wage schedule': preview, all-or-nothing apply, idempotent re-apply, pay never goes down.

Run: docker compose exec backend pytest tests/test_hr_bd_wage_schedule_apply.py -q
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.models.hr import Employee
from app.models.hr_bd import HrBdEmployeeWageAssignment
from app.models.hr_payroll import PayrollStructure
from app.modules.hr_localization.employee_pay import pay_snapshot
from app.modules.hr_payroll import compensation_service as comp
from tests.bd_hr_fixtures import api_client
from tests.merch_fixtures import create_merch_tenant_with_user

BD = "/api/v1/hr/localization/bd-rmg"
PAY = "/api/v1/hr/payroll"
NEW_FROM = date(2026, 12, 1)
JOINED = "2024-03-01"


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
    return tenant, user, role, rs_id


async def _rates(c, rs_id):
    return (await c.get(f"{BD}/rules/{rs_id}")).json()["rates"]


def _bumped(rates, bump=Decimal("1000")):
    out = []
    for r in rates:
        basic = Decimal(r["basic"]) + bump
        rest = [Decimal(r[k]) for k in ("house_rent", "medical", "transport", "food", "other_allowance")]
        out.append(
            {
                "rate_code": r["rate_code"],
                "basic": str(basic),
                "house_rent": str(rest[0]),
                "medical": str(rest[1]),
                "transport": str(rest[2]),
                "food": str(rest[3]),
                "gross": str(basic + sum(rest)),
            }
        )
    return out


async def _employee(db, tenant, code):
    emp = Employee(tenant_id=tenant.id, employee_code=code, first_name=code, joining_date=date(2024, 3, 1), is_active=True)
    db.add(emp)
    await db.commit()
    return emp


async def _structure_id(db, tenant, code):
    return (
        await db.execute(select(PayrollStructure.id).where(PayrollStructure.tenant_id == tenant.id, PayrollStructure.code == code))
    ).scalar_one()


async def _wage_rows(db, tenant, emp):
    return (
        await db.execute(
            select(func.count()).select_from(HrBdEmployeeWageAssignment).where(
                HrBdEmployeeWageAssignment.tenant_id == tenant.id, HrBdEmployeeWageAssignment.employee_id == emp.id
            )
        )
    ).scalar_one()


async def _seed_staff(db, tenant, user, rs_2023):
    """W1: explicit 2023 grade W-G2 and salary 7882. W2: salary only (grade read from structure).
    W3: salary above the new minimum. S1: no salary structure at all."""
    w1 = await _employee(db, tenant, "AP-W1")
    w2 = await _employee(db, tenant, "AP-W2")
    w3 = await _employee(db, tenant, "AP-W3")
    s1 = await _employee(db, tenant, "AP-S1")
    struct = await _structure_id(db, tenant, "BD-W-G2")
    async with api_client(db, tenant, user) as c:
        g2_2023 = next(r["id"] for r in await _rates(c, rs_2023) if r["rate_code"] == "W-G2")
        assert (
            await c.post(
                f"{BD}/grade-sort/apply",
                json={"request_id": "apply-setup-0001", "items": [{"employee_id": w1.id, "action": "GRADE", "wage_rate_id": g2_2023}]},
            )
        ).status_code == 200
        for emp, base in ((w1, "7882"), (w2, "7882"), (w3, "9000")):
            r = await c.post(
                f"{PAY}/assignments",
                json={"employee_id": emp.id, "structure_id": struct, "effective_from": JOINED, "base_salary": base},
            )
            assert r.status_code == 201, r.text
    return w1, w2, w3, s1


async def _new_approved_version(c, rs_2023):
    rows = _bumped(await _rates(c, rs_2023))
    draft = (
        await c.post(f"{BD}/rules/new-version", json={"effective_from": "2026-12-01", "circular_reference": "Apply test circular", "rates": rows})
    ).json()
    assert (await c.post(f"{BD}/rules/{draft['id']}/approve")).status_code == 200
    return draft["id"]


@pytest.mark.asyncio
async def test_preview_lists_the_move_and_the_blocked_rows(db_session_integration):
    db = db_session_integration
    tenant, user, _, rs_2023 = await _setup(db)
    await _seed_staff(db, tenant, user, rs_2023)
    async with api_client(db, tenant, user) as c:
        new_id = await _new_approved_version(c, rs_2023)
        r = await c.get(f"{BD}/rules/{new_id}/apply-preview")
        assert r.status_code == 200, r.text
        rows = {x["employee_code"]: x for x in r.json()["rows"]}
    w1, w2, w3, s1 = rows["AP-W1"], rows["AP-W2"], rows["AP-W3"], rows["AP-S1"]
    assert w1["suggested_action"] == "APPLY" and w1["current_grade"] == "W-G2" and w1["target_grade"] == "W-G2"
    assert w1["start_date"] == "2026-12-01"
    assert Decimal(w1["new_basic"]) == Decimal("8882")
    assert w2["suggested_action"] == "APPLY" and w2["current_grade"] == "W-G2"
    assert w3["above_new_minimum"] is True
    assert Decimal(w3["new_basic"]) == Decimal("9000"), "pay must never go down"
    assert s1["suggested_action"] == "SKIP" and "No salary structure" in s1["reason"]


@pytest.mark.asyncio
async def test_apply_moves_staff_on_the_date_and_a_repeat_creates_nothing(db_session_integration):
    db = db_session_integration
    tenant, user, _, rs_2023 = await _setup(db)
    w1, w2, w3, s1 = await _seed_staff(db, tenant, user, rs_2023)
    async with api_client(db, tenant, user) as c:
        new_id = await _new_approved_version(c, rs_2023)
        new_g2 = next(r["id"] for r in await _rates(c, new_id) if r["rate_code"] == "W-G2")
        body = {
            "request_id": "apply-run-0001",
            "items": [
                {"employee_id": w1.id, "action": "APPLY", "wage_rate_id": new_g2},
                {"employee_id": w2.id, "action": "APPLY", "wage_rate_id": new_g2},
                {"employee_id": w3.id, "action": "APPLY", "wage_rate_id": new_g2},
                {"employee_id": s1.id, "action": "SKIP"},
            ],
        }
        r = await c.post(f"{BD}/rules/{new_id}/apply", json=body)
        assert r.status_code == 200, r.text
        assert sorted(r.json()["applied"]) == ["AP-W1", "AP-W2", "AP-W3"]
        assert r.json()["skipped"] == ["AP-S1"]

        wage_count_after_first = await _wage_rows(db, tenant, w1)
        again = await c.post(f"{BD}/rules/{new_id}/apply", json={**body, "request_id": "apply-run-0002"})
        assert again.status_code == 200, again.text
        assert again.json()["applied"] == []
        assert await _wage_rows(db, tenant, w1) == wage_count_after_first, "a repeat must not create duplicate rows"

    await db.commit()
    before = await pay_snapshot(db, tenant.id, w2, date(2026, 11, 30), {})
    on_day = await pay_snapshot(db, tenant.id, w2, date(2026, 12, 1), {})
    assert before.basic == Decimal("7882")
    assert on_day.basic == Decimal("8882")
    assert (await comp.wage_rate_in_force(db, tenant.id, w1.id, date(2026, 11, 30)))[1].rate_code == "W-G2"
    _, rate_on_day = await comp.wage_rate_in_force(db, tenant.id, w1.id, date(2026, 12, 1))
    assert rate_on_day.id == new_g2
    assert (await pay_snapshot(db, tenant.id, w3, date(2026, 12, 1), {})).basic == Decimal("9000")


@pytest.mark.asyncio
async def test_one_bad_row_writes_nothing(db_session_integration):
    db = db_session_integration
    tenant, user, _, rs_2023 = await _setup(db)
    w1, w2, w3, s1 = await _seed_staff(db, tenant, user, rs_2023)
    before_w2 = await _wage_rows(db, tenant, w2)
    async with api_client(db, tenant, user) as c:
        new_id = await _new_approved_version(c, rs_2023)
        new_g2 = next(r["id"] for r in await _rates(c, new_id) if r["rate_code"] == "W-G2")
        r = await c.post(
            f"{BD}/rules/{new_id}/apply",
            json={
                "request_id": "apply-bad-0001",
                "items": [
                    {"employee_id": w2.id, "action": "APPLY", "wage_rate_id": new_g2},
                    {"employee_id": s1.id, "action": "APPLY", "wage_rate_id": new_g2},
                ],
            },
        )
        assert r.status_code == 400
        assert "AP-S1" in r.json()["detail"] and "No salary structure" in r.json()["detail"]
    assert await _wage_rows(db, tenant, w2) == before_w2, "all-or-nothing: no row may be written"


@pytest.mark.asyncio
async def test_a_grade_from_another_schedule_is_refused(db_session_integration):
    db = db_session_integration
    tenant, user, _, rs_2023 = await _setup(db)
    w1, *_ = await _seed_staff(db, tenant, user, rs_2023)
    async with api_client(db, tenant, user) as c:
        new_id = await _new_approved_version(c, rs_2023)
        old_g2 = next(r["id"] for r in await _rates(c, rs_2023) if r["rate_code"] == "W-G2")
        r = await c.post(
            f"{BD}/rules/{new_id}/apply",
            json={"request_id": "apply-wrong-0001", "items": [{"employee_id": w1.id, "action": "APPLY", "wage_rate_id": old_g2}]},
        )
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_only_an_approved_schedule_can_be_applied(db_session_integration):
    db = db_session_integration
    tenant, user, _, rs_2023 = await _setup(db)
    await _seed_staff(db, tenant, user, rs_2023)
    async with api_client(db, tenant, user) as c:
        rows = _bumped(await _rates(c, rs_2023))
        draft = (
            await c.post(f"{BD}/rules/new-version", json={"effective_from": "2026-12-01", "circular_reference": "Draft only", "rates": rows})
        ).json()
        assert (await c.get(f"{BD}/rules/{draft['id']}/apply-preview")).status_code == 409


@pytest.mark.asyncio
async def test_clerk_cannot_preview_or_apply(db_session_integration):
    db = db_session_integration
    tenant, user, role, rs_2023 = await _setup(db)
    w1, *_ = await _seed_staff(db, tenant, user, rs_2023)
    async with api_client(db, tenant, user) as c:
        new_id = await _new_approved_version(c, rs_2023)
    role.name = "clerk"
    await db.commit()
    async with api_client(db, tenant, user) as c:
        assert (await c.get(f"{BD}/rules/{new_id}/apply-preview")).status_code == 403
        r = await c.post(f"{BD}/rules/{new_id}/apply", json={"request_id": "apply-clerk-01", "items": [{"employee_id": w1.id, "action": "SKIP"}]})
        assert r.status_code == 403


@pytest.mark.asyncio
async def test_another_tenant_cannot_apply_this_schedule(db_session_integration):
    db = db_session_integration
    tenant, user, _, rs_2023 = await _setup(db)
    other, other_user, _, _ = await _setup(db)
    await _seed_staff(db, tenant, user, rs_2023)
    other_emp = await _employee(db, other, "AP-OTHER")
    async with api_client(db, tenant, user) as c:
        new_id = await _new_approved_version(c, rs_2023)
    async with api_client(db, other, other_user) as c:
        r = await c.post(f"{BD}/rules/{new_id}/apply", json={"request_id": "apply-other-01", "items": [{"employee_id": other_emp.id, "action": "SKIP"}]})
        assert r.status_code == 404

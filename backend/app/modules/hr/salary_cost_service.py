"""HR salary cost: the monthly salary bill of active staff and the month-to-date accrual.

Read-only. It previews what the payroll would cost today. It writes no run, no voucher and no line.

- Monthly bill: each active employee's current gross from the salary structure (overrides included).
- Accrued to date: gross x (days employed this month up to today / days in the month). Calendar-day pro-rated.
- Overtime to date: approved / posted overtime priced the same way payroll prices it (skipped if overtime is off).
- Allowances to date: approved / paid allowance entries and approved production bonus entries that overlap the month-to-date.
Money is returned as 4-decimal strings, never floats.
"""

from __future__ import annotations

import calendar
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Tenant
from app.models.hr import Department, Employee
from app.models.hr_allowance import HrAllowanceEntry, HrProductionBonusEntry
from app.modules.hr_allowances.pay_benefits import is_employee_overtime_enabled
from app.modules.hr_localization.employee_pay import pay_snapshot
from app.modules.hr_localization.rules_service import effective_rates, effective_rules
from app.modules.hr_payroll import compensation_service as comp
from app.modules.hr_payroll.payroll_calculation_service import compute_salary_overtime

SALARY_COST_CAP = 2000
PAID_OR_APPROVED = ("APPROVED", "PAID")
ZERO = Decimal("0")
MONEY_QUANT = Decimal("0.0001")


def _money(value: Decimal) -> str:
    return str(value.quantize(MONEY_QUANT))


class _Bucket:
    __slots__ = ("headcount", "monthly", "accrued", "overtime", "allowances")

    def __init__(self) -> None:
        self.headcount = 0
        self.monthly = ZERO
        self.accrued = ZERO
        self.overtime = ZERO
        self.allowances = ZERO

    def add(self, monthly: Decimal, accrued: Decimal, overtime: Decimal, allowances: Decimal) -> None:
        self.headcount += 1
        self.monthly += monthly
        self.accrued += accrued
        self.overtime += overtime
        self.allowances += allowances

    def as_row(self, name: str) -> dict[str, Any]:
        return {
            "name": name,
            "headcount": self.headcount,
            "monthly_salary": _money(self.monthly),
            "accrued_salary": _money(self.accrued),
            "overtime_to_date": _money(self.overtime),
            "allowances_to_date": _money(self.allowances),
        }


async def _allowances_to_date(db: AsyncSession, tenant_id: int, employee_id: int, start: date, end: date) -> Decimal:
    allowance = (
        await db.execute(
            select(func.coalesce(func.sum(HrAllowanceEntry.amount), 0)).where(
                HrAllowanceEntry.tenant_id == tenant_id,
                HrAllowanceEntry.employee_id == employee_id,
                HrAllowanceEntry.work_date >= start,
                HrAllowanceEntry.work_date <= end,
                HrAllowanceEntry.status.in_(PAID_OR_APPROVED),
            )
        )
    ).scalar_one()
    bonus = (
        await db.execute(
            select(func.coalesce(func.sum(HrProductionBonusEntry.amount), 0)).where(
                HrProductionBonusEntry.tenant_id == tenant_id,
                HrProductionBonusEntry.employee_id == employee_id,
                HrProductionBonusEntry.period_end >= start,
                HrProductionBonusEntry.period_start <= end,
                HrProductionBonusEntry.status.in_(PAID_OR_APPROVED),
            )
        )
    ).scalar_one()
    return Decimal(str(allowance)) + Decimal(str(bonus))


async def build_salary_cost(db: AsyncSession, tenant: Tenant, as_of: date) -> dict[str, Any]:
    month_start = as_of.replace(day=1)
    days_in_month = calendar.monthrange(as_of.year, as_of.month)[1]

    eff = await effective_rules(db, tenant.id, as_of)
    rates = await effective_rates(db, tenant.id, eff.rule_set.id, as_of) if eff.rule_set else []
    by_code = {r.rate_code: r for r in rates}

    total_active = int(
        await db.scalar(
            select(func.count()).select_from(Employee).where(Employee.tenant_id == tenant.id, Employee.is_active.is_(True))
        )
        or 0
    )
    employees = (
        await db.execute(
            select(Employee)
            .where(Employee.tenant_id == tenant.id, Employee.is_active.is_(True))
            .order_by(Employee.employee_code)
            .limit(SALARY_COST_CAP)
        )
    ).scalars().all()
    dept_ids = {e.department_id for e in employees if e.department_id}
    dept_names: dict[int, str] = {}
    if dept_ids:
        dept_names = {
            d.id: d.name
            for d in (await db.execute(select(Department).where(Department.tenant_id == tenant.id, Department.id.in_(dept_ids)))).scalars()
        }

    monthly_gross = monthly_basic = accrued_gross = accrued_basic = ZERO
    overtime_total = allowance_total = ZERO
    costed = 0
    without_salary = 0
    by_dept: dict[str, _Bucket] = {}
    by_grade: dict[str, _Bucket] = {}

    for emp in employees:
        snap = await pay_snapshot(db, tenant.id, emp, as_of, by_code)
        if snap.assignment_id is None:
            without_salary += 1
            continue
        costed += 1
        _, explicit = await comp.wage_rate_in_force(db, tenant.id, emp.id, as_of)
        grade = explicit.rate_code if explicit else (snap.wage_rate.rate_code if snap.wage_rate else None)
        grade = grade or "No grade"

        start = max(month_start, emp.joining_date) if emp.joining_date else month_start
        end = min(as_of, emp.exit_date) if emp.exit_date else as_of
        employed_days = max(0, (end - start).days + 1)
        ratio = Decimal(employed_days) / Decimal(days_in_month)
        accrued = snap.gross * ratio
        accrued_basic_emp = snap.basic * ratio

        overtime = ZERO
        if employed_days > 0 and await is_employee_overtime_enabled(db, tenant.id, emp.id):
            salary_ot = await compute_salary_overtime(
                db, tenant=tenant, employee=emp, start=month_start, end=as_of, display_base=snap.basic
            )
            overtime = salary_ot.amount
        allowances = await _allowances_to_date(db, tenant.id, emp.id, month_start, as_of)

        monthly_gross += snap.gross
        monthly_basic += snap.basic
        accrued_gross += accrued
        accrued_basic += accrued_basic_emp
        overtime_total += overtime
        allowance_total += allowances

        dept_name = dept_names.get(emp.department_id, "Unassigned") if emp.department_id else "Unassigned"
        by_dept.setdefault(dept_name, _Bucket()).add(snap.gross, accrued, overtime, allowances)
        by_grade.setdefault(grade, _Bucket()).add(snap.gross, accrued, overtime, allowances)

    def _rows(buckets: dict[str, _Bucket]) -> list[dict[str, Any]]:
        rows = [b.as_row(name) for name, b in buckets.items()]
        return sorted(rows, key=lambda r: Decimal(r["monthly_salary"]), reverse=True)

    out = {
        "allowed": True,
        "as_of": as_of.isoformat(),
        "month_start": month_start.isoformat(),
        "days_in_month": days_in_month,
        "days_elapsed": as_of.day,
        "rule_set_status": eff.rule_set.status if eff.rule_set else None,
        "headcount_active": total_active,
        "headcount_costed": costed,
        "headcount_without_salary": without_salary,
        "truncated": total_active > SALARY_COST_CAP,
        "totals": {
            "monthly_salary_bill": _money(monthly_gross),
            "monthly_basic_bill": _money(monthly_basic),
            "accrued_salary_to_date": _money(accrued_gross),
            "accrued_basic_to_date": _money(accrued_basic),
            "overtime_to_date": _money(overtime_total),
            "allowances_to_date": _money(allowance_total),
            "overtime_and_allowances_to_date": _money(overtime_total + allowance_total),
        },
        "by_department": _rows(by_dept),
        "by_grade": _rows(by_grade),
        "basis": (
            "Accrual is calendar-day pro-rated: days employed this month up to today divided by days in the month. "
            "Overtime counts approved or posted entries. Allowances count approved or paid entries; production bonuses "
            "count when their period overlaps the month to date. Preview only: nothing is posted."
        ),
    }
    out["narration"] = narrate_salary_cost(out)
    return out


def narrate_salary_cost(payload: dict[str, Any]) -> dict[str, Any]:
    """Rules-only brief over salary-cost counts (Wave 1B). Repeats server totals; never invents money."""
    if not payload.get("allowed"):
        return {"summary": "Salary cost is hidden for this role.", "findings": [], "source": "rules"}
    totals = payload.get("totals") or {}
    findings: list[str] = []
    without = int(payload.get("headcount_without_salary") or 0)
    if without:
        findings.append(f"{without} active employee(s) have no salary assignment yet.")
    if payload.get("truncated"):
        findings.append("Headcount list was capped; totals use the first costed employees only.")
    depts = list(payload.get("by_department") or [])
    if depts:
        top = depts[0]
        findings.append(
            f"Largest department by monthly bill: {top.get('name') or 'Unassigned'} "
            f"({top.get('monthly_salary') or '0'})."
        )
    bill = totals.get("monthly_salary_bill") or "0"
    accrued = totals.get("accrued_salary_to_date") or "0"
    costed = int(payload.get("headcount_costed") or 0)
    summary = (
        f"Salary cost as of {payload.get('as_of')}: monthly bill {bill} across {costed} costed employee(s); "
        f"accrued to date {accrued}."
    )
    return {"summary": summary, "findings": findings[:6], "source": "rules"}

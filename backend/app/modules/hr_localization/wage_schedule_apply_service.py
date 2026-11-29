"""Bulk move of active employees to an APPROVED wage schedule, effective from its start date.

- Preview is read-only. It shows the current grade and pay, the grade on the new schedule (same grade
  number by default), the new pay and why a row is blocked.
- Apply writes through the existing salary writer (``replace_employee_compensation``), so locks, the
  payroll-lock check, approved-rule-set check, overlap closing and audit rows still apply.
- Pay never goes down: the new basic is the higher of the current basic and the new grade's basic.
- All-or-nothing: any validation error writes nothing.
- Idempotent: an employee already on the target grade on the start date is skipped, so a repeat or a
  double click creates no duplicate rows. The request id is written to the audit trail.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.business_date import today_local
from app.database import safe_async_session_rollback
from app.models import Tenant, User
from app.models.hr import Employee
from app.models.hr_bd import HrBdRuleSet, HrBdWageScheduleRate
from app.models.hr_payroll import PayrollEmployeeStructureAssignment
from app.modules.audit.service import log_action
from app.modules.hr_localization.employee_pay import pay_snapshot
from app.modules.hr_localization.rules_service import effective_rates, effective_rules
from app.modules.hr_localization.wage_schedule_service import rates_of
from app.modules.hr_payroll import compensation_service as comp
from app.modules.hr_payroll.payroll_calculation_service import resolve_assignment

ACTION_APPLY = "APPLY"
ACTION_SKIP = "SKIP"
CHANGE_TYPE = "INCREMENT"


def _name(emp: Employee) -> str:
    return " ".join(p for p in (emp.first_name, emp.last_name) if p)


def _start_for(emp: Employee, target: HrBdRuleSet) -> date:
    return max(emp.joining_date, target.effective_from) if emp.joining_date else target.effective_from


async def _already_on(db: AsyncSession, tenant_id: int, employee_id: int, start: date, rate_id: int) -> bool:
    _, rate = await comp.wage_rate_in_force(db, tenant_id, employee_id, start)
    return rate is not None and rate.id == rate_id


async def _figures(
    db: AsyncSession, tenant_id: int, emp: Employee, start: date, rate: HrBdWageScheduleRate
) -> dict[str, Any]:
    """Validate the move for one employee and price it. Raises HTTPException(400) with a plain reason."""
    asgn: PayrollEmployeeStructureAssignment | None = await resolve_assignment(
        db, tenant_id=tenant_id, employee_id=emp.id, as_of=start
    )
    if asgn is None:
        raise HTTPException(status_code=400, detail="No salary structure on the start date. Set a salary first.")
    snap = await pay_snapshot(db, tenant_id, emp, start, {})
    current_basic: Decimal = snap.basic
    new_basic = max(current_basic, Decimal(rate.basic))
    overrides = asgn.component_overrides if isinstance(asgn.component_overrides, dict) else None
    basic, gross = await comp.preview_compensation(
        db,
        tenant_id=tenant_id,
        structure_id=asgn.structure_id,
        rate=rate,
        base_salary=new_basic,
        component_overrides=overrides,
    )
    return {
        "structure_id": asgn.structure_id,
        "overrides": overrides,
        "current_basic": current_basic,
        "current_gross": snap.gross,
        "new_basic": basic,
        "new_gross": gross,
    }


async def build_apply_preview(db: AsyncSession, tenant: Tenant, target: HrBdRuleSet, limit: int) -> dict[str, Any]:
    tenant_id = tenant.id
    as_of = today_local(tenant)
    target_rates = await rates_of(db, tenant_id, target.id)

    eff = await effective_rules(db, tenant_id, as_of)
    current_rates = (
        {r.rate_code: r for r in await effective_rates(db, tenant_id, eff.rule_set.id, as_of)} if eff.rule_set else {}
    )

    total = (
        await db.execute(select(func.count()).select_from(Employee).where(Employee.tenant_id == tenant_id, Employee.is_active.is_(True)))
    ).scalar_one()
    employees = (
        await db.execute(
            select(Employee)
            .where(Employee.tenant_id == tenant_id, Employee.is_active.is_(True))
            .order_by(Employee.employee_code)
            .limit(limit)
        )
    ).scalars().all()

    rows: list[dict[str, Any]] = []
    counts = {ACTION_APPLY: 0, ACTION_SKIP: 0}
    for emp in employees:
        start = _start_for(emp, target)
        snap = await pay_snapshot(db, tenant_id, emp, as_of, current_rates)
        _, explicit = await comp.wage_rate_in_force(db, tenant_id, emp.id, as_of)
        current_code = explicit.rate_code if explicit else (snap.wage_rate.rate_code if snap.wage_rate else None)
        target_rate = target_rates.get(current_code) if current_code else None

        action, reason, figures = ACTION_SKIP, None, None
        if snap.assignment_id is None:
            reason = "No salary structure. Set a salary first."
        elif emp.exit_date is not None and emp.exit_date < start:
            reason = "Leaves before the new schedule starts"
        elif target_rate is None:
            reason = (
                "No wage grade on record. Choose one." if current_code is None
                else f"Grade {current_code} is not in the new schedule"
            )
        elif await _already_on(db, tenant_id, emp.id, start, target_rate.id):
            reason = "Already on this schedule"
        else:
            try:
                figures = await _figures(db, tenant_id, emp, start, target_rate)
                action = ACTION_APPLY
                reason = "Move to the new grade"
            except HTTPException as exc:
                reason = str(exc.detail)
        counts[action] += 1
        rows.append(
            {
                "employee_id": emp.id,
                "employee_code": emp.employee_code,
                "name": _name(emp),
                "current_grade": current_code,
                "current_basic": str(snap.basic),
                "current_gross": str(snap.gross),
                "target_wage_rate_id": target_rate.id if target_rate else None,
                "target_grade": target_rate.rate_code if target_rate else None,
                "start_date": start.isoformat(),
                "new_basic": str(figures["new_basic"]) if figures else None,
                "new_gross": str(figures["new_gross"]) if figures else None,
                "above_new_minimum": bool(target_rate and snap.basic > Decimal(target_rate.basic)),
                "suggested_action": action,
                "reason": reason,
            }
        )
    return {
        "rule_set_id": target.id,
        "catalog_version": target.catalog_version,
        "effective_from": target.effective_from.isoformat(),
        "as_of": as_of.isoformat(),
        "total_active": total,
        "limit": limit,
        "truncated": total > len(rows),
        "counts": counts,
        "grades": [
            {"id": r.id, "rate_code": r.rate_code, "basic": str(r.basic), "gross": str(r.gross)}
            for r in sorted(target_rates.values(), key=lambda r: r.rate_code)
        ],
        "rows": rows,
    }


async def apply_items(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    target: HrBdRuleSet,
    request_id: str,
    items: list[tuple[int, str, int | None]],
) -> dict[str, Any]:
    if target.status != "APPROVED":
        raise HTTPException(status_code=409, detail="Only an approved wage schedule can be applied")
    tenant_id = tenant.id
    employee_ids = {eid for eid, _, _ in items}
    if len(employee_ids) != len(items):
        raise HTTPException(status_code=400, detail="Each employee may appear only once in one request")
    target_rates = await rates_of(db, tenant_id, target.id)

    employees = {
        e.id: e
        for e in (await db.execute(select(Employee).where(Employee.tenant_id == tenant_id, Employee.id.in_(employee_ids)))).scalars()
    }
    if len(employees) != len(employee_ids):
        raise HTTPException(status_code=404, detail="Employee not found")

    rates_by_id = {r.id: r for r in target_rates.values()}
    errors: list[str] = []
    planned: list[tuple[Employee, HrBdWageScheduleRate, date, dict[str, Any]]] = []
    skipped: list[str] = []
    for eid, action, rate_id in items:
        emp = employees[eid]
        if action == ACTION_SKIP:
            skipped.append(emp.employee_code)
            continue
        if action != ACTION_APPLY or rate_id is None:
            errors.append(f"{emp.employee_code}: unknown action {action}")
            continue
        rate = rates_by_id.get(rate_id)
        if rate is None:
            raise HTTPException(status_code=404, detail="Wage grade not found in this schedule")
        if not emp.is_active:
            errors.append(f"{emp.employee_code}: employee is not active")
            continue
        start = _start_for(emp, target)
        try:
            await comp.approved_wage_rate(db, tenant_id, rate.id, start)
            if await _already_on(db, tenant_id, emp.id, start, rate.id):
                skipped.append(emp.employee_code)
                continue
            figures = await _figures(db, tenant_id, emp, start, rate)
        except HTTPException as exc:
            errors.append(f"{emp.employee_code}: {exc.detail}")
            continue
        planned.append((emp, rate, start, figures))
    if errors:
        raise HTTPException(status_code=400, detail="; ".join(errors))

    applied: list[str] = []
    stale_runs = 0
    try:
        for emp, rate, start, figures in planned:
            await comp.lock_employee(db, tenant_id, emp.id)
            if await _already_on(db, tenant_id, emp.id, start, rate.id):
                skipped.append(emp.employee_code)
                continue
            result = await comp.replace_employee_compensation(
                db,
                tenant=tenant,
                employee_id=emp.id,
                structure_id=figures["structure_id"],
                bd_wage_rate_id=rate.id,
                base_salary=figures["new_basic"],
                effective_from=start,
                actor_id=user.id,
                component_overrides=figures["overrides"],
                change_type=CHANGE_TYPE,
                change_note=f"Wage schedule {target.catalog_version} (request {request_id})",
            )
            stale_runs += len(result.stale_runs)
            await log_action(
                db, tenant_id=tenant_id, user_id=user.id, action="HR_BD_WAGE_SCHEDULE_APPLIED",
                resource=f"hr.employee:{emp.id}",
                details=f"{rate.rate_code} from {start.isoformat()} basic {figures['current_basic']} -> {figures['new_basic']} (request {request_id})",
            )
            applied.append(emp.employee_code)
        await log_action(
            db, tenant_id=tenant_id, user_id=user.id, action="HR_BD_WAGE_SCHEDULE_APPLY_RUN",
            resource=f"hr.bd.rule_set:{target.id}",
            details=f"request {request_id}: applied {len(applied)}, skipped {len(skipped)}",
        )
        await db.commit()
    except HTTPException:
        await safe_async_session_rollback(db)
        raise
    except Exception:
        await safe_async_session_rollback(db)
        raise
    return {
        "request_id": request_id,
        "applied": applied,
        "skipped": skipped,
        "stale_payroll_runs": stale_runs,
    }

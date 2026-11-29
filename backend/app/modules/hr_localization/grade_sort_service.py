"""Step 0: set current Gazette wage grades for existing workers from their job designation.

Preview is read-only. Apply writes through the existing wage-grade writer (``compensation_service``), so
overlap checks, the approved-rule-set check and audit rows still apply. Suggestions are only suggestions:
HR confirms every row before anything is saved.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import safe_async_session_rollback
from app.models import Tenant
from app.models.hr import Designation, Employee
from app.models.hr_bd import HrBdWageScheduleRate
from app.modules.audit.service import log_action
from app.modules.hr_localization.employee_pay import pay_snapshot
from app.modules.hr_localization.rules_service import effective_rates, effective_rules
from app.modules.hr_payroll import compensation_service as comp

CATEGORY_MANAGEMENT = "MANAGEMENT"
CATEGORY_WORKER = "WORKER"

ACTION_GRADE = "GRADE"
ACTION_MANAGEMENT_EXEMPT = "MANAGEMENT_EXEMPT"
ACTION_SKIP = "SKIP"

# Office, management and technical titles sit outside the Gazette worker grades (HR decision 2026-11-29).
MANAGEMENT_TITLE = re.compile(
    r"\b(manager|merchandiser|supervisor|in[- ]?charge|executive|officer|director|accountant|engineer|planner|"
    r"administrator|admin|lab technician)\b",
    re.IGNORECASE,
)
# Non-worker support titles: the worker rules below must not guess for these (HR chooses by hand).
NON_WORKER_TITLE = re.compile(
    r"\b(store|accounts?|clerk|cashier|driver|security|guard|cook|peon|sweeper|cleaner|boiler|generator|nurse|"
    r"medical|computer|gardener|darwan|aya|bua|fireman|lift|ac|etp|wtp|telephone|time keeper|caretaker|photocopy)\b",
    re.IGNORECASE,
)
# Ordered worker rules: first match wins. Mirrors the Gazette worker titles in bd_rmg_catalog.py.
WORKER_RULES: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (re.compile(r"\bapprentice\b", re.I), "W-APP", "apprentice"),
    (re.compile(r"\bsenior\b", re.I), "W-G1", "senior"),
    (re.compile(r"\bjunior\b", re.I), "W-G3", "junior"),
    (re.compile(r"\b(helper|assistant)\b", re.I), "W-G4", "helper / assistant"),
    (
        re.compile(
            r"\b(operator|cutter|cutterman|cutting|needle|needleman|sewing|machine|marker|drawingman|inspector|"
            r"iron|ironman|press|pressingman|folding|folder|packing|polyman|poly|tagman|bundle|issueman|input|"
            r"spreader|line leader|leader|finishing|trimming|mechanic|electrician|welder|fitter|sampleman|sample|"
            r"printer|screen|distributor|tag|receiveman)\b",
            re.I,
        ),
        "W-G2",
        "skilled worker title",
    ),
)


@dataclass(frozen=True)
class Suggestion:
    category: str | None
    rate_code: str | None
    reason: str


def suggest(title: str | None) -> Suggestion:
    """Suggest a category and a Gazette worker grade from a designation title. Pure function, no DB."""
    text = (title or "").strip()
    if not text:
        return Suggestion(None, None, "No designation set")
    if MANAGEMENT_TITLE.search(text):
        return Suggestion(CATEGORY_MANAGEMENT, None, "Management or office title: outside the worker wage schedule")
    if NON_WORKER_TITLE.search(text):
        return Suggestion(None, None, "Support or office title: HR chooses the grade")
    for pattern, rate_code, label in WORKER_RULES:
        if pattern.search(text):
            return Suggestion(CATEGORY_WORKER, rate_code, f"Title matches {label} rule: {rate_code}")
    return Suggestion(None, None, "No rule matched this title: HR chooses the grade")


def _name(emp: Employee) -> str:
    return " ".join(p for p in (emp.first_name, emp.last_name) if p)


def _grade_out(rate: HrBdWageScheduleRate) -> dict[str, Any]:
    return {
        "id": rate.id,
        "rate_code": rate.rate_code,
        "schedule_class": rate.schedule_class,
        "basic": str(rate.basic),
        "gross": str(rate.gross),
        "effective_from": rate.effective_from.isoformat(),
    }


async def build_preview(db: AsyncSession, tenant_id: int, as_of: date, limit: int) -> dict[str, Any]:
    """Read-only: one row per active employee with the current grade and the suggested action."""
    eff = await effective_rules(db, tenant_id, as_of)
    rule_set = eff.rule_set
    rates = await effective_rates(db, tenant_id, rule_set.id if rule_set else None, as_of) if rule_set else []
    by_code = {r.rate_code: r for r in rates}

    total = (
        await db.execute(
            select(func.count()).select_from(Employee).where(Employee.tenant_id == tenant_id, Employee.is_active.is_(True))
        )
    ).scalar_one()
    employees = (
        await db.execute(
            select(Employee)
            .where(Employee.tenant_id == tenant_id, Employee.is_active.is_(True))
            .order_by(Employee.employee_code)
            .limit(limit)
        )
    ).scalars().all()

    designation_ids = {e.designation_id for e in employees if e.designation_id}
    titles: dict[int, str] = {}
    if designation_ids:
        titles = {
            d.id: d.title
            for d in (
                await db.execute(select(Designation).where(Designation.tenant_id == tenant_id, Designation.id.in_(designation_ids)))
            ).scalars()
        }

    rows: list[dict[str, Any]] = []
    counts = {ACTION_GRADE: 0, ACTION_MANAGEMENT_EXEMPT: 0, ACTION_SKIP: 0, "HAS_GRADE": 0}
    for emp in employees:
        snap = await pay_snapshot(db, tenant_id, emp, as_of, by_code)
        _, explicit = await comp.wage_rate_in_force(db, tenant_id, emp.id, as_of)
        title = titles.get(emp.designation_id) if emp.designation_id else None
        sug = suggest(title)
        suggested_rate = by_code.get(sug.rate_code) if sug.rate_code else None
        structure_code = snap.structure_code
        structure_grade = snap.wage_rate.rate_code if snap.wage_rate else None
        mismatch = bool(explicit and structure_code and structure_code.startswith("BD-") and structure_code[3:] != explicit.rate_code)

        if explicit is not None:
            action, target, reason = "HAS_GRADE", explicit, "Explicit wage grade already set"
            counts["HAS_GRADE"] += 1
        elif sug.category == CATEGORY_MANAGEMENT:
            action, target, reason = ACTION_MANAGEMENT_EXEMPT, None, sug.reason
            counts[ACTION_MANAGEMENT_EXEMPT] += 1
        elif suggested_rate is not None:
            action, target, reason = ACTION_GRADE, suggested_rate, sug.reason
            counts[ACTION_GRADE] += 1
        elif snap.wage_rate is not None:
            action, target, reason = ACTION_GRADE, snap.wage_rate, f"Salary structure {structure_code} gives this grade"
            counts[ACTION_GRADE] += 1
        else:
            action, target, reason = ACTION_SKIP, None, sug.reason
            counts[ACTION_SKIP] += 1

        start = max(emp.joining_date, rule_set.effective_from) if rule_set and emp.joining_date else None
        rows.append(
            {
                "employee_id": emp.id,
                "employee_code": emp.employee_code,
                "name": _name(emp),
                "designation": title,
                "employee_category": emp.employee_category,
                "current_grade": explicit.rate_code if explicit else None,
                "current_grade_source": "explicit" if explicit else None,
                "structure_code": structure_code,
                "structure_grade": structure_grade,
                "basic": str(snap.basic),
                "gross": str(snap.gross),
                "suggested_action": action,
                "suggested_wage_rate_id": target.id if target else None,
                "suggested_rate_code": target.rate_code if target else None,
                "reason": reason,
                "start_date": start.isoformat() if start else None,
                "grade_structure_mismatch": mismatch,
            }
        )

    return {
        "as_of": as_of.isoformat(),
        "rule_set_id": rule_set.id if rule_set else None,
        "rule_set_effective_from": rule_set.effective_from.isoformat() if rule_set else None,
        "rule_set_status": rule_set.status if rule_set else None,
        "total_active": total,
        "limit": limit,
        "truncated": total > len(rows),
        "counts": counts,
        "grades": [_grade_out(r) for r in rates],
        "rows": rows,
    }


@dataclass
class _Planned:
    employee: Employee
    action: str
    rate: HrBdWageScheduleRate | None
    start: date | None


async def apply_items(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user_id: int | None,
    request_id: str,
    items: list[tuple[int, str, int | None]],
) -> dict[str, Any]:
    """Apply HR's confirmed choices. All-or-nothing: any validation error writes nothing.

    Idempotent: an employee who already has a wage grade on the start date is skipped, so re-sending the
    same request (or a double click) creates no duplicate rows.
    """
    tenant_id = tenant.id
    employee_ids = {eid for eid, _, _ in items}
    if len(employee_ids) != len(items):
        raise HTTPException(status_code=400, detail="Each employee may appear only once in one request")

    employees = {
        e.id: e
        for e in (
            await db.execute(select(Employee).where(Employee.tenant_id == tenant_id, Employee.id.in_(employee_ids)))
        ).scalars()
    }
    if len(employees) != len(employee_ids):
        raise HTTPException(status_code=404, detail="Employee not found")

    rate_ids = {rid for _, action, rid in items if action == ACTION_GRADE and rid is not None}
    rates = {
        r.id: r
        for r in (
            await db.execute(
                select(HrBdWageScheduleRate).where(HrBdWageScheduleRate.tenant_id == tenant_id, HrBdWageScheduleRate.id.in_(rate_ids))
            )
        ).scalars()
    } if rate_ids else {}
    if len(rates) != len(rate_ids):
        raise HTTPException(status_code=404, detail="Wage grade not found")

    errors: list[str] = []
    planned: list[_Planned] = []
    for eid, action, rid in items:
        emp = employees[eid]
        if action == ACTION_SKIP:
            continue
        if not emp.is_active:
            errors.append(f"{emp.employee_code}: employee is not active")
            continue
        if action == ACTION_MANAGEMENT_EXEMPT:
            planned.append(_Planned(emp, action, None, None))
            continue
        if action != ACTION_GRADE or rid is None:
            errors.append(f"{emp.employee_code}: unknown action {action}")
            continue
        rate = rates[rid]
        start = max(emp.joining_date, rate.effective_from) if emp.joining_date else rate.effective_from
        try:
            await comp.approved_wage_rate(db, tenant_id, rate.id, start)
        except HTTPException as exc:
            errors.append(f"{emp.employee_code}: {exc.detail}")
            continue
        planned.append(_Planned(emp, action, rate, start))
    if errors:
        raise HTTPException(status_code=400, detail="; ".join(errors))

    assigned: list[str] = []
    exempted: list[str] = []
    skipped: list[str] = []
    try:
        for p in planned:
            emp = await comp.lock_employee(db, tenant_id, p.employee.id)
            if p.action == ACTION_MANAGEMENT_EXEMPT:
                if (emp.employee_category or "").strip().upper() == CATEGORY_MANAGEMENT:
                    skipped.append(emp.employee_code)
                    continue
                emp.employee_category = CATEGORY_MANAGEMENT
                exempted.append(emp.employee_code)
                await log_action(
                    db, tenant_id=tenant_id, user_id=user_id, action="HR_BD_GRADE_SORT_MANAGEMENT_EXEMPT",
                    resource=f"hr.employee:{emp.id}", details=f"request {request_id}",
                )
                continue
            _, existing = await comp.wage_rate_in_force(db, tenant_id, emp.id, p.start)
            if existing is not None:
                skipped.append(emp.employee_code)
                continue
            await comp.insert_wage_assignment(
                db, tenant_id=tenant_id, employee_id=emp.id, rate=p.rate, effective_from=p.start, created_by=user_id,
            )
            await log_action(
                db, tenant_id=tenant_id, user_id=user_id, action="HR_BD_WAGE_GRADE_ASSIGNED",
                resource=f"hr.employee:{emp.id}", details=f"{p.rate.rate_code} from {p.start} (request {request_id})",
            )
            assigned.append(emp.employee_code)
        await log_action(
            db, tenant_id=tenant_id, user_id=user_id, action="HR_BD_GRADE_SORT_APPLIED",
            resource="hr.bd.grade_sort",
            details=f"request {request_id}: assigned {len(assigned)}, exempt {len(exempted)}, skipped {len(skipped)}",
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
        "assigned": assigned,
        "management_exempt": exempted,
        "skipped": skipped,
    }

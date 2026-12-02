"""Month-end attendance override sheet service."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.authority.attendance_override_workflow import (
    apply_check,
    apply_class1_approve,
    apply_class1_reject,
    apply_deactivate,
    apply_recommend_activate,
    apply_return,
    apply_submit,
    assert_can_check,
    assert_can_class1_approve,
    assert_can_class1_reject,
    assert_can_deactivate_authority,
    assert_can_edit_lines_authority,
    assert_can_recommend_activate,
    assert_can_return,
    assert_can_submit,
    assert_legacy_activate_blocked,
)
from app.common.authority.policy import (
    is_authority_classes_enabled_for_tenant,
    load_user_module_codes,
    user_has_module,
)
from app.common.ownership import ensure_owned
from app.common.pagination import HR_LIST_DEFAULT_LIMIT, HR_LIST_MAX_LIMIT, MAX_PAGE_SIZE
from app.common.permissions import (
    PERMISSION_HR_ATTENDANCE_MANAGE,
    PERMISSION_HR_PAYROLL_MANAGE,
    assert_hr_manager_or_permission,
    require_hr_manager_or_admin,
)
from app.common.tenant_feature_keys import is_hr_month_end_attendance_override_v1_enabled
from app.database import safe_async_session_rollback
from app.models import Tenant, User
from app.models.hr import Employee
from app.models.hr_attendance_override import AttendanceOverrideLine, AttendanceOverrideSheet
from app.models.hr_payroll import PayrollPeriod, PayrollRun
from app.modules.audit.service import log_action
from app.modules.hr_attendance.override_schemas import decimal_str, sheet_to_dict
from app.modules.hr_leave.leave_days import each_date, non_working_dates

LIVE_RUN_EXCLUDE = ("REJECTED", "CANCELLED")
BLOCKING_RUN_STATUSES = ("FINALIZED", "APPROVED", "POSTED")
EDITABLE_SHEET_STATUSES = ("DRAFT", "ACTIVE")
MAX_OT_HOURS = Decimal("400")


def is_effective_override_row(sheet: AttendanceOverrideSheet | None) -> bool:
    """Whether payroll should treat this sheet as active (flag check is separate)."""
    if sheet is None:
        return False
    st = (sheet.status or "").upper()
    if st == "ACTIVE":
        return True
    if st == "LOCKED":
        return sheet.activated_at is not None
    return False


def is_effective_override_for_payroll(feature_flags: Any, sheet: AttendanceOverrideSheet | None) -> bool:
    return is_hr_month_end_attendance_override_v1_enabled(feature_flags) and is_effective_override_row(sheet)


def _validate_reason(reason: str) -> str:
    text = (reason or "").strip()
    if len(text) < 3 or len(text) > 1000:
        raise HTTPException(status_code=400, detail="reason must be between 3 and 1000 characters")
    return text


def _ensure_tenant(user: User, tenant: Tenant) -> None:
    if user.tenant_id != tenant.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant mismatch")


def _assert_period_unlocked(period: PayrollPeriod) -> None:
    if period.is_locked or (period.status or "").upper() == "FINALIZED":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Payroll period is locked")


def _eligible_employee_stmt(tenant_id: int, period: PayrollPeriod):
    """Exact predicate from hr_payroll/service.py auto-calculate (apply_lop branch)."""
    return (
        select(Employee)
        .where(Employee.tenant_id == tenant_id)
        .where(
            or_(Employee.joining_date.is_(None), Employee.joining_date <= period.end_date),
            or_(
                and_(
                    Employee.is_active.is_(True),
                    or_(Employee.exit_date.is_(None), Employee.exit_date >= period.start_date),
                ),
                and_(
                    Employee.exit_date.is_not(None),
                    Employee.exit_date >= period.start_date,
                    Employee.exit_date <= period.end_date,
                ),
            ),
        )
        .order_by(Employee.id)
    )


async def _period_working_days(db: AsyncSession, tenant: Tenant, period: PayrollPeriod) -> Decimal:
    off = await non_working_dates(db, tenant, period.start_date, period.end_date)
    days = sum(1 for d in each_date(period.start_date, period.end_date) if d not in off)
    return Decimal(days)


async def _employee_working_days_in_window(
    db: AsyncSession, tenant: Tenant, employee: Employee, period: PayrollPeriod
) -> Decimal:
    start, end = period.start_date, period.end_date
    employed_from = max(start, employee.joining_date) if employee.joining_date else start
    employed_to = min(end, employee.exit_date) if employee.exit_date else end
    if employed_to < employed_from:
        return Decimal("0")
    off = await non_working_dates(db, tenant, employed_from, employed_to)
    return Decimal(sum(1 for d in each_date(employed_from, employed_to) if d not in off))


async def assert_override_read_access(
    db: AsyncSession,
    user: User,
    tenant: Tenant,
    feature_flags: Any,
) -> None:
    if is_authority_classes_enabled_for_tenant(feature_flags):
        if bool(getattr(user, "is_tenant_super_admin", False)):
            return
        modules = await load_user_module_codes(db, tenant_id=tenant.id, user_id=user.id)
        if user_has_module(modules, "hr"):
            return
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="HR module required to view override sheets")
    try:
        await require_hr_manager_or_admin(db, user, tenant.id)
        return
    except HTTPException:
        pass
    for perm in (PERMISSION_HR_ATTENDANCE_MANAGE, PERMISSION_HR_PAYROLL_MANAGE):
        try:
            await assert_hr_manager_or_permission(db, user, tenant.id, permission_key=perm)
            return
        except HTTPException:
            continue
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not allowed to view attendance override")


async def assert_blocking_payroll_runs(
    db: AsyncSession,
    tenant_id: int,
    period_id: int,
) -> None:
    row = (
        await db.execute(
            select(PayrollRun.id)
            .where(
                PayrollRun.tenant_id == tenant_id,
                PayrollRun.period_id == period_id,
                PayrollRun.status.not_in(LIVE_RUN_EXCLUDE),
                PayrollRun.status.in_(BLOCKING_RUN_STATUSES),
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if row is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A finalized, approved, or posted payroll run blocks this action",
        )


async def _load_sheet_for_update(
    db: AsyncSession,
    tenant_id: int,
    sheet_id: int,
) -> AttendanceOverrideSheet:
    row = (
        await db.execute(
            select(AttendanceOverrideSheet)
            .where(AttendanceOverrideSheet.id == sheet_id, AttendanceOverrideSheet.tenant_id == tenant_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Attendance override sheet not found")
    return row


async def _load_period_for_update(db: AsyncSession, tenant_id: int, period_id: int) -> PayrollPeriod:
    row = (
        await db.execute(
            select(PayrollPeriod)
            .where(PayrollPeriod.id == period_id, PayrollPeriod.tenant_id == tenant_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Payroll period not found")
    return row


async def get_sheet_by_period(
    db: AsyncSession,
    tenant_id: int,
    period_id: int,
) -> AttendanceOverrideSheet | None:
    return (
        await db.execute(
            select(AttendanceOverrideSheet).where(
                AttendanceOverrideSheet.tenant_id == tenant_id,
                AttendanceOverrideSheet.period_id == period_id,
            )
        )
    ).scalar_one_or_none()


async def get_effective_sheet_for_period(
    db: AsyncSession,
    tenant_id: int,
    period_id: int,
) -> AttendanceOverrideSheet | None:
    sheet = await get_sheet_by_period(db, tenant_id, period_id)
    if sheet is None or not is_effective_override_row(sheet):
        return None
    return sheet


def _assert_line_editable(
    sheet: AttendanceOverrideSheet,
    *,
    authority_on: bool,
    blocking_runs: bool,
) -> None:
    st = (sheet.status or "").upper()
    if authority_on:
        if st != "DRAFT":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Only draft sheets can be edited")
        return
    if st not in EDITABLE_SHEET_STATUSES:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Sheet is not editable")
    if st == "ACTIVE" and blocking_runs:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot edit lines while a payroll run is finalized, approved, or posted",
        )


def _validate_absent_ot(
    absent_days: Decimal,
    ot_hours: Decimal,
    working_days_in_window: Decimal,
) -> None:
    if absent_days < 0 or absent_days > working_days_in_window:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="absent_days must be between 0 and working days in window",
        )
    if ot_hours < 0 or ot_hours > MAX_OT_HOURS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"ot_hours must be between 0 and {MAX_OT_HOURS}",
        )


async def seed_lines_for_sheet(
    db: AsyncSession,
    tenant: Tenant,
    sheet: AttendanceOverrideSheet,
    period: PayrollPeriod,
    *,
    user_id: int,
    overwrite_existing: bool = False,
) -> int:
    employees = (await db.execute(_eligible_employee_stmt(tenant.id, period))).scalars().all()
    existing = (
        await db.execute(
            select(AttendanceOverrideLine.employee_id).where(
                AttendanceOverrideLine.tenant_id == tenant.id,
                AttendanceOverrideLine.sheet_id == sheet.id,
            )
        )
    ).scalars().all()
    existing_set = set(existing)
    added = 0
    for emp in employees:
        if emp.id in existing_set and not overwrite_existing:
            continue
        wd = await _employee_working_days_in_window(db, tenant, emp, period)
        if emp.id in existing_set:
            ln = (
                await db.execute(
                    select(AttendanceOverrideLine).where(
                        AttendanceOverrideLine.tenant_id == tenant.id,
                        AttendanceOverrideLine.sheet_id == sheet.id,
                        AttendanceOverrideLine.employee_id == emp.id,
                    )
                )
            ).scalar_one()
            ln.working_days_in_window = wd
        else:
            db.add(
                AttendanceOverrideLine(
                    tenant_id=tenant.id,
                    sheet_id=sheet.id,
                    employee_id=emp.id,
                    working_days_in_window=wd,
                    absent_days=Decimal("0"),
                    ot_hours=Decimal("0"),
                    updated_by=user_id,
                )
            )
            added += 1
    return added


async def assert_override_write_access(
    db: AsyncSession,
    user: User,
    tenant: Tenant,
    feature_flags: Any,
) -> None:
    if is_authority_classes_enabled_for_tenant(feature_flags):
        await assert_can_edit_lines_authority(db, user=user, feature_flags=feature_flags)
        return
    try:
        await require_hr_manager_or_admin(db, user, tenant.id)
    except HTTPException:
        await assert_hr_manager_or_permission(
            db, user, tenant.id, permission_key=PERMISSION_HR_ATTENDANCE_MANAGE
        )


async def create_or_get_sheet(
    db: AsyncSession,
    tenant: Tenant,
    user: User,
    period_id: int,
) -> tuple[AttendanceOverrideSheet, PayrollPeriod, bool]:
    period = await ensure_owned(db, PayrollPeriod, period_id, tenant.id, "Payroll period", status_code=404)
    assert period is not None
    _assert_period_unlocked(period)
    await assert_override_write_access(db, user, tenant, tenant.feature_flags)
    existing = await get_sheet_by_period(db, tenant.id, period_id)
    if existing is not None:
        await _load_period_for_update(db, tenant.id, period_id)
        return existing, period, False

    working_days = await _period_working_days(db, tenant, period)
    sheet = AttendanceOverrideSheet(
        tenant_id=tenant.id,
        period_id=period.id,
        status="DRAFT",
        working_days_count=working_days,
        created_by=user.id,
    )
    db.add(sheet)
    try:
        await db.flush()
    except IntegrityError:
        await safe_async_session_rollback(db)
        dup = await get_sheet_by_period(db, tenant.id, period_id)
        if dup is None:
            raise
        return dup, period, False

    await seed_lines_for_sheet(db, tenant, sheet, period, user_id=user.id)
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="CREATE",
        resource=f"hr.attendance_override:{sheet.id}",
        details=f"Created override sheet for period {period.period_code}",
    )
    return sheet, period, True


async def list_sheets(
    db: AsyncSession,
    tenant: Tenant,
    *,
    period_id: int | None,
    limit: int,
    offset: int,
) -> tuple[list[dict], int]:
    stmt = select(AttendanceOverrideSheet, PayrollPeriod).join(
        PayrollPeriod,
        and_(
            PayrollPeriod.id == AttendanceOverrideSheet.period_id,
            PayrollPeriod.tenant_id == AttendanceOverrideSheet.tenant_id,
        ),
    ).where(AttendanceOverrideSheet.tenant_id == tenant.id)
    if period_id is not None:
        stmt = stmt.where(AttendanceOverrideSheet.period_id == period_id)
    if period_id is not None:
        count_stmt = select(func.count(AttendanceOverrideSheet.id)).where(
            AttendanceOverrideSheet.tenant_id == tenant.id,
            AttendanceOverrideSheet.period_id == period_id,
        )
    else:
        count_stmt = select(func.count(AttendanceOverrideSheet.id)).where(
            AttendanceOverrideSheet.tenant_id == tenant.id,
        )
    total = (await db.execute(count_stmt)).scalar_one()
    rows = (
        await db.execute(stmt.order_by(AttendanceOverrideSheet.id.desc()).limit(limit).offset(offset))
    ).all()
    items = []
    for sheet, period in rows:
        eff = is_effective_override_for_payroll(tenant.feature_flags, sheet)
        items.append(sheet_to_dict(sheet, period=period, effective=eff))
    return items, int(total)


async def get_sheet_detail(
    db: AsyncSession,
    tenant: Tenant,
    sheet_id: int,
    *,
    q: str | None,
    department_id: int | None,
    limit: int,
    offset: int,
) -> dict:
    sheet = (
        await db.execute(
            select(AttendanceOverrideSheet).where(
                AttendanceOverrideSheet.id == sheet_id,
                AttendanceOverrideSheet.tenant_id == tenant.id,
            )
        )
    ).scalar_one_or_none()
    if sheet is None:
        raise HTTPException(status_code=404, detail="Attendance override sheet not found")
    period = await db.get(PayrollPeriod, sheet.period_id)
    if period is None or period.tenant_id != tenant.id:
        raise HTTPException(status_code=404, detail="Payroll period not found")

    line_stmt = (
        select(AttendanceOverrideLine, Employee)
        .join(Employee, Employee.id == AttendanceOverrideLine.employee_id)
        .where(
            AttendanceOverrideLine.tenant_id == tenant.id,
            AttendanceOverrideLine.sheet_id == sheet.id,
            Employee.tenant_id == tenant.id,
        )
    )
    if department_id is not None:
        line_stmt = line_stmt.where(Employee.department_id == department_id)
    if q and q.strip():
        like = f"%{q.strip()}%"
        line_stmt = line_stmt.where(
            or_(
                Employee.employee_code.ilike(like),
                Employee.first_name.ilike(like),
                Employee.last_name.ilike(like),
            )
        )
    total = (await db.execute(select(func.count()).select_from(line_stmt.subquery()))).scalar_one()
    rows = (await db.execute(line_stmt.order_by(Employee.employee_code).limit(limit).offset(offset))).all()

    lines = []
    for ln, emp in rows:
        name = " ".join(p for p in (emp.first_name, emp.last_name) if p)
        lines.append(
            {
                "id": ln.id,
                "employee_id": ln.employee_id,
                "employee_code": emp.employee_code,
                "employee_name": name,
                "department_id": emp.department_id,
                "working_days_in_window": decimal_str(ln.working_days_in_window),
                "absent_days": decimal_str(ln.absent_days),
                "ot_hours": decimal_str(ln.ot_hours),
                "remarks": ln.remarks,
            }
        )
    eff = is_effective_override_for_payroll(tenant.feature_flags, sheet)
    out = sheet_to_dict(sheet, period=period, effective=eff)
    out["lines"] = lines
    out["total"] = int(total)
    out["limit"] = limit
    out["offset"] = offset
    return out


async def patch_line(
    db: AsyncSession,
    tenant: Tenant,
    user: User,
    sheet_id: int,
    employee_id: int,
    *,
    absent_days: Decimal | None,
    ot_hours: Decimal | None,
    remarks: str | None,
) -> dict:
    sheet = await _load_sheet_for_update(db, tenant.id, sheet_id)
    period = await _load_period_for_update(db, tenant.id, sheet.period_id)
    _assert_period_unlocked(period)
    await ensure_owned(db, Employee, employee_id, tenant.id, "Employee", status_code=404)
    authority_on = is_authority_classes_enabled_for_tenant(tenant.feature_flags)
    if authority_on:
        await assert_can_edit_lines_authority(db, user=user, feature_flags=tenant.feature_flags)
        _assert_line_editable(sheet, authority_on=True, blocking_runs=False)
    else:
        await assert_hr_manager_or_permission(
            db, user, tenant.id, permission_key=PERMISSION_HR_ATTENDANCE_MANAGE
        )
        blocking = await _has_blocking_runs(db, tenant.id, sheet.period_id)
        _assert_line_editable(sheet, authority_on=False, blocking_runs=blocking)

    ln = (
        await db.execute(
            select(AttendanceOverrideLine).where(
                AttendanceOverrideLine.tenant_id == tenant.id,
                AttendanceOverrideLine.sheet_id == sheet.id,
                AttendanceOverrideLine.employee_id == employee_id,
            )
        )
    ).scalar_one_or_none()
    if ln is None:
        raise HTTPException(status_code=404, detail="Override line not found for this employee")

    new_absent = ln.absent_days if absent_days is None else absent_days
    new_ot = ln.ot_hours if ot_hours is None else ot_hours
    _validate_absent_ot(new_absent, new_ot, ln.working_days_in_window)
    if absent_days is not None:
        ln.absent_days = new_absent
    if ot_hours is not None:
        ln.ot_hours = new_ot
    if remarks is not None:
        ln.remarks = remarks.strip() or None
    ln.updated_by = user.id
    if (sheet.status or "").upper() == "ACTIVE":
        sheet.updated_at = datetime.utcnow()
        sheet.activated_at = datetime.utcnow()
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="UPDATE",
        resource=f"hr.attendance_override_line:{ln.id}",
        details=f"Updated override line employee_id={employee_id}",
    )
    return {"ok": True}


async def _has_blocking_runs(db: AsyncSession, tenant_id: int, period_id: int) -> bool:
    row = (
        await db.execute(
            select(PayrollRun.id)
            .where(
                PayrollRun.tenant_id == tenant_id,
                PayrollRun.period_id == period_id,
                PayrollRun.status.not_in(LIVE_RUN_EXCLUDE),
                PayrollRun.status.in_(BLOCKING_RUN_STATUSES),
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    return row is not None


async def patch_lines_bulk(
    db: AsyncSession,
    tenant: Tenant,
    user: User,
    sheet_id: int,
    items: list[dict],
) -> dict:
    if len(items) > MAX_PAGE_SIZE:
        raise HTTPException(status_code=400, detail=f"At most {MAX_PAGE_SIZE} lines per bulk update")
    updated = 0
    for item in items:
        await patch_line(
            db,
            tenant,
            user,
            sheet_id,
            item["employee_id"],
            absent_days=item.get("absent_days"),
            ot_hours=item.get("ot_hours"),
            remarks=item.get("remarks"),
        )
        updated += 1
    return {"updated": updated}


async def refresh_employees(
    db: AsyncSession,
    tenant: Tenant,
    user: User,
    sheet_id: int,
) -> dict:
    sheet = await _load_sheet_for_update(db, tenant.id, sheet_id)
    period = await _load_period_for_update(db, tenant.id, sheet.period_id)
    _assert_period_unlocked(period)
    authority_on = is_authority_classes_enabled_for_tenant(tenant.feature_flags)
    if authority_on:
        await assert_can_edit_lines_authority(db, user=user, feature_flags=tenant.feature_flags)
        _assert_line_editable(sheet, authority_on=True, blocking_runs=False)
    else:
        await assert_hr_manager_or_permission(
            db, user, tenant.id, permission_key=PERMISSION_HR_ATTENDANCE_MANAGE
        )
        blocking = await _has_blocking_runs(db, tenant.id, sheet.period_id)
        _assert_line_editable(sheet, authority_on=False, blocking_runs=blocking)
    added = await seed_lines_for_sheet(db, tenant, sheet, period, user_id=user.id)
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="UPDATE",
        resource=f"hr.attendance_override:{sheet.id}",
        details=f"Refresh employees added={added}",
    )
    return {"added": added}


async def submit_sheet(db: AsyncSession, tenant: Tenant, user: User, sheet_id: int, reason: str) -> dict:
    reason = _validate_reason(reason)
    sheet = await _load_sheet_for_update(db, tenant.id, sheet_id)
    period = await _load_period_for_update(db, tenant.id, sheet.period_id)
    _assert_period_unlocked(period)
    await assert_can_submit(db, user=user, sheet=sheet, feature_flags=tenant.feature_flags)
    when = datetime.utcnow()
    apply_submit(sheet, user_id=user.id, when=when, reason=reason)
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="SUBMIT",
        resource=f"hr.attendance_override:{sheet.id}",
        details=reason[:500],
    )
    return {"ok": True}


async def check_sheet(db: AsyncSession, tenant: Tenant, user: User, sheet_id: int) -> dict:
    sheet = await _load_sheet_for_update(db, tenant.id, sheet_id)
    period = await _load_period_for_update(db, tenant.id, sheet.period_id)
    _assert_period_unlocked(period)
    await assert_can_check(db, user=user, sheet=sheet, feature_flags=tenant.feature_flags)
    apply_check(sheet, user_id=user.id, when=datetime.utcnow())
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="CHECK",
        resource=f"hr.attendance_override:{sheet.id}",
        details="Verified attendance override sheet",
    )
    return {"ok": True}


async def recommend_sheet(db: AsyncSession, tenant: Tenant, user: User, sheet_id: int) -> dict:
    sheet = await _load_sheet_for_update(db, tenant.id, sheet_id)
    period = await _load_period_for_update(db, tenant.id, sheet.period_id)
    _assert_period_unlocked(period)
    await assert_can_recommend_activate(db, user=user, sheet=sheet, feature_flags=tenant.feature_flags)
    when = datetime.utcnow()
    apply_recommend_activate(sheet, user_id=user.id, when=when)
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="RECOMMEND",
        resource=f"hr.attendance_override:{sheet.id}",
        details="Recommended and activated attendance override sheet",
    )
    return {"ok": True}


async def return_sheet(db: AsyncSession, tenant: Tenant, user: User, sheet_id: int, reason: str) -> dict:
    reason = _validate_reason(reason)
    sheet = await _load_sheet_for_update(db, tenant.id, sheet_id)
    period = await _load_period_for_update(db, tenant.id, sheet.period_id)
    _assert_period_unlocked(period)
    await assert_can_return(db, user=user, sheet=sheet, feature_flags=tenant.feature_flags)
    apply_return(sheet, reason=reason)
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="RETURN",
        resource=f"hr.attendance_override:{sheet.id}",
        details=reason[:500],
    )
    return {"ok": True}


async def class1_approve_sheet(db: AsyncSession, tenant: Tenant, user: User, sheet_id: int) -> dict:
    sheet = await _load_sheet_for_update(db, tenant.id, sheet_id)
    await _load_period_for_update(db, tenant.id, sheet.period_id)
    await assert_can_class1_approve(db, user=user, sheet=sheet, feature_flags=tenant.feature_flags)
    apply_class1_approve(sheet, user_id=user.id, when=datetime.utcnow())
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="CLASS1_APPROVE",
        resource=f"hr.attendance_override:{sheet.id}",
        details="Class 1 approved attendance override sheet",
    )
    return {"ok": True}


async def class1_reject_sheet(db: AsyncSession, tenant: Tenant, user: User, sheet_id: int, reason: str) -> dict:
    reason = _validate_reason(reason)
    sheet = await _load_sheet_for_update(db, tenant.id, sheet_id)
    period = await _load_period_for_update(db, tenant.id, sheet.period_id)
    _assert_period_unlocked(period)
    await assert_blocking_payroll_runs(db, tenant.id, sheet.period_id)
    await assert_can_class1_reject(db, user=user, sheet=sheet, feature_flags=tenant.feature_flags)
    apply_class1_reject(sheet, user_id=user.id, when=datetime.utcnow(), reason=reason)
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="CLASS1_REJECT",
        resource=f"hr.attendance_override:{sheet.id}",
        details=reason[:500],
    )
    return {"ok": True}


async def deactivate_sheet(db: AsyncSession, tenant: Tenant, user: User, sheet_id: int, reason: str) -> dict:
    reason = _validate_reason(reason)
    sheet = await _load_sheet_for_update(db, tenant.id, sheet_id)
    period = await _load_period_for_update(db, tenant.id, sheet.period_id)
    _assert_period_unlocked(period)
    await assert_blocking_payroll_runs(db, tenant.id, sheet.period_id)
    authority_on = is_authority_classes_enabled_for_tenant(tenant.feature_flags)
    if authority_on:
        await assert_can_deactivate_authority(db, user=user, sheet=sheet, feature_flags=tenant.feature_flags)
    else:
        await require_hr_manager_or_admin(db, user, tenant.id)
        if (sheet.status or "").upper() != "ACTIVE":
            raise HTTPException(status_code=409, detail="Only active sheets can be deactivated")
    apply_deactivate(sheet, user_id=user.id, when=datetime.utcnow(), reason=reason)
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="DEACTIVATE",
        resource=f"hr.attendance_override:{sheet.id}",
        details=reason[:500],
    )
    return {"ok": True}


async def legacy_activate_sheet(db: AsyncSession, tenant: Tenant, user: User, sheet_id: int, reason: str) -> dict:
    reason = _validate_reason(reason)
    await assert_legacy_activate_blocked(db, user=user, feature_flags=tenant.feature_flags)
    sheet = await _load_sheet_for_update(db, tenant.id, sheet_id)
    period = await _load_period_for_update(db, tenant.id, sheet.period_id)
    _assert_period_unlocked(period)
    await require_hr_manager_or_admin(db, user, tenant.id)
    if (sheet.status or "").upper() != "DRAFT":
        raise HTTPException(status_code=409, detail="Only draft sheets can be activated")
    when = datetime.utcnow()
    sheet.status = "ACTIVE"
    sheet.reason = reason
    sheet.activated_at = when
    sheet.entered_by = sheet.entered_by or user.id
    sheet.entered_at = sheet.entered_at or when
    sheet.class1_approval_status = None
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="ACTIVATE",
        resource=f"hr.attendance_override:{sheet.id}",
        details=reason[:500],
    )
    return {"ok": True}


def clamp_list_limit(limit: int) -> int:
    return max(1, min(limit, HR_LIST_MAX_LIMIT))


async def load_override_lines_map(
    db: AsyncSession, *, tenant_id: int, sheet_id: int
) -> dict[int, AttendanceOverrideLine]:
    rows = (
        await db.execute(
            select(AttendanceOverrideLine).where(
                AttendanceOverrideLine.tenant_id == tenant_id,
                AttendanceOverrideLine.sheet_id == sheet_id,
            )
        )
    ).scalars().all()
    return {row.employee_id: row for row in rows}


async def batch_override_banners(
    db: AsyncSession,
    *,
    tenant: Tenant,
    period_ids: list[int],
) -> dict[int, dict[str, Any]]:
    """Map period_id → banner fields for payroll period/run responses."""
    out: dict[int, dict[str, Any]] = {
        pid: {
            "attendance_override_active": False,
            "attendance_override_sheet_id": None,
            "attendance_override_class1_status": None,
        }
        for pid in period_ids
    }
    if not period_ids or not is_hr_month_end_attendance_override_v1_enabled(tenant.feature_flags):
        return out
    rows = (
        await db.execute(
            select(AttendanceOverrideSheet).where(
                AttendanceOverrideSheet.tenant_id == tenant.id,
                AttendanceOverrideSheet.period_id.in_(period_ids),
            )
        )
    ).scalars().all()
    for sheet in rows:
        if not is_effective_override_row(sheet):
            continue
        out[sheet.period_id] = {
            "attendance_override_active": True,
            "attendance_override_sheet_id": sheet.id,
            "attendance_override_class1_status": sheet.class1_approval_status,
        }
    return out


async def seal_override_on_period_finalize(
    db: AsyncSession,
    *,
    tenant_id: int,
    period_id: int,
) -> None:
    """Lock used sheets; close unused ones. Caller already holds period lock."""
    from app.common.authority.constants import CLASS1_APPROVAL_PENDING

    sheet = (
        await db.execute(
            select(AttendanceOverrideSheet)
            .where(
                AttendanceOverrideSheet.tenant_id == tenant_id,
                AttendanceOverrideSheet.period_id == period_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if sheet is None:
        return
    st = (sheet.status or "").upper()
    when = datetime.utcnow()
    if st == "ACTIVE":
        if (sheet.class1_approval_status or "").upper() == CLASS1_APPROVAL_PENDING:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Month-end attendance override is still waiting for Class 1 approval. "
                    "Approve or reject it before locking this payroll period."
                ),
            )
        sheet.status = "LOCKED"
        sheet.locked_at = when
        return
    if st in {"DRAFT", "SUBMITTED", "CHECKED"}:
        sheet.status = "CLOSED"
        sheet.locked_at = when
        sheet.activated_at = None


async def assert_run_attendance_override_current(
    db: AsyncSession,
    *,
    tenant: Tenant,
    run: PayrollRun,
    period: PayrollPeriod,
) -> None:
    """Block finalize/approve when AUTO lines were calculated under a different override state."""
    from app.models.hr_payroll import PayrollCalculationSnapshot, PayrollRunLine

    flag_on = is_hr_month_end_attendance_override_v1_enabled(tenant.feature_flags)
    sheet = await get_sheet_by_period(db, tenant.id, period.id)
    effective = flag_on and is_effective_override_row(sheet)
    expected_id = sheet.id if effective and sheet is not None else None
    expected_activated = (
        sheet.activated_at.isoformat() if effective and sheet is not None and sheet.activated_at else None
    )

    lines = (
        await db.execute(
            select(PayrollRunLine).where(
                PayrollRunLine.tenant_id == tenant.id,
                PayrollRunLine.run_id == run.id,
                PayrollRunLine.calculation_source == "AUTO",
            )
        )
    ).scalars().all()
    if not lines:
        return
    line_ids = [ln.id for ln in lines]
    snaps = (
        await db.execute(
            select(PayrollCalculationSnapshot).where(
                PayrollCalculationSnapshot.tenant_id == tenant.id,
                PayrollCalculationSnapshot.payroll_run_line_id.in_(line_ids),
            )
        )
    ).scalars().all()
    # Prefer newest snapshot per line if multiples exist.
    by_line: dict[int, PayrollCalculationSnapshot] = {}
    for snap in snaps:
        prev = by_line.get(snap.payroll_run_line_id)
        if prev is None or (snap.id or 0) > (prev.id or 0):
            by_line[snap.payroll_run_line_id] = snap

    for ln in lines:
        snap = by_line.get(ln.id)
        if snap is None or not isinstance(snap.trace_json, dict):
            # No snapshot: only stale if an override is now effective (calc must include it).
            if effective:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        "Attendance override is active for this period but this run was calculated "
                        "without it. Recalculate the run first."
                    ),
                )
            continue
        trace = snap.trace_json
        source = (trace.get("attendance_source") or "").strip().upper()
        had_override = source == "MONTH_END_OVERRIDE"
        got_id = trace.get("override_sheet_id")
        got_activated = trace.get("override_activated_at")
        if effective:
            if not had_override or got_id != expected_id or got_activated != expected_activated:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        "Attendance override changed after this run was calculated. "
                        "Recalculate the run before finalizing or approving."
                    ),
                )
        elif had_override:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "This run was calculated with a month-end attendance override that is no longer "
                    "active. Recalculate the run first."
                ),
            )
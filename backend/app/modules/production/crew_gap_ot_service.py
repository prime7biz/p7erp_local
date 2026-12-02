"""P2-7 first slice: read-only crew gap + advisory overtime hours (no money, no writes).

Uses ``line_crew_daily.planned_count`` vs ``actual_present`` (same shortfall as Daily crew).
Advisory OT hours = shortfall × net shift hours (shift length minus break). Recorded OT hours
are summed from approved ``hr_overtime_entries`` for the day (hours only — never amounts).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.business_date import today_local
from app.common.pagination import MAX_PAGE_SIZE
from app.models.hr_attendance import OvertimeEntry
from app.models.production import LineCrewDaily, ProductionCrewRole, ProductionShift, SewingLine
from app.models.tenant import Tenant

ZERO = Decimal("0")
Q2 = Decimal("0.01")
DEFAULT_SHIFT_HOURS = Decimal("8.00")
OT_STATUSES = ("APPROVED", "POSTED")
MAX_ROWS = 5000
NOTE = (
    "Crew gap = planned − present on the daily crew sheet. "
    "Advisory OT hours = shortfall × net shift hours (not a payroll instruction). "
    "Recorded OT hours are approved overtime entries for the day (hours only; amounts hidden)."
)


def _q2(value: Any) -> Decimal:
    return Decimal(str(value or 0)).quantize(Q2)


def net_shift_hours(shift: ProductionShift | None) -> Decimal:
    """Net working hours for a shift; default 8.00 when missing."""
    if shift is None:
        return DEFAULT_SHIFT_HOURS
    start = datetime.combine(date(2000, 1, 1), shift.start_time)
    end = datetime.combine(date(2000, 1, 1), shift.end_time)
    if end <= start:
        end += timedelta(days=1)
    minutes = (end - start).total_seconds() / 60.0 - float(shift.break_minutes or 0)
    if minutes <= 0:
        return DEFAULT_SHIFT_HOURS
    return _q2(Decimal(str(minutes)) / Decimal("60"))


def score_band(*, shortfall: int, planned: int) -> str:
    if planned <= 0 and shortfall <= 0:
        return "NO_PLAN"
    if shortfall <= 0:
        return "COVERED"
    pct = (shortfall / max(planned, 1)) * 100.0
    if pct <= 10:
        return "LIGHT_GAP"
    if pct <= 25:
        return "GAP"
    return "CRITICAL_GAP"


async def build_crew_gap_ot_report(
    db: AsyncSession,
    tenant: Tenant,
    *,
    production_date: date | None = None,
    limit: int = MAX_PAGE_SIZE,
) -> dict[str, Any]:
    """Tenant-scoped daily crew shortfall + advisory OT hours. Read-only."""
    as_of = production_date or today_local(tenant)
    limit = max(1, min(int(limit), MAX_PAGE_SIZE))

    rows = list(
        (
            await db.execute(
                select(LineCrewDaily, ProductionCrewRole, SewingLine, ProductionShift)
                .join(ProductionCrewRole, ProductionCrewRole.id == LineCrewDaily.crew_role_id)
                .join(SewingLine, SewingLine.id == LineCrewDaily.sewing_line_id)
                .outerjoin(
                    ProductionShift,
                    (ProductionShift.id == LineCrewDaily.shift_id)
                    & (ProductionShift.tenant_id == tenant.id),
                )
                .where(
                    LineCrewDaily.tenant_id == tenant.id,
                    LineCrewDaily.production_date == as_of,
                    SewingLine.tenant_id == tenant.id,
                    ProductionCrewRole.tenant_id == tenant.id,
                )
                .order_by(SewingLine.line_code, ProductionCrewRole.sort_order, ProductionCrewRole.role_name)
                .limit(MAX_ROWS)
            )
        ).all()
    )

    out: list[dict[str, Any]] = []
    total_shortfall = 0
    total_advisory = ZERO
    for daily, role, line, shift in rows:
        planned = max(0, int(daily.planned_count or 0))
        present = max(0, int(daily.actual_present or 0))
        shortfall = max(0, planned - present)
        hours = net_shift_hours(shift)
        advisory = _q2(Decimal(shortfall) * hours)
        total_shortfall += shortfall
        total_advisory += advisory
        out.append(
            {
                "sewing_line_id": int(line.id),
                "line_code": line.line_code,
                "line_name": line.name,
                "shift_id": int(daily.shift_id),
                "shift_code": shift.shift_code if shift is not None else None,
                "crew_role_id": int(role.id),
                "role_key": role.role_key,
                "role_name": role.role_name,
                "planned_count": planned,
                "actual_present": present,
                "shortfall": shortfall,
                "shift_hours": str(hours),
                "advisory_ot_hours": str(advisory),
                "score_band": score_band(shortfall=shortfall, planned=planned),
            }
        )

    out.sort(
        key=lambda r: (
            0 if r["score_band"] == "CRITICAL_GAP" else 1 if r["score_band"] == "GAP" else 2,
            -int(r["shortfall"]),
            str(r.get("line_code") or ""),
        )
    )

    ot_hours = (
        await db.execute(
            select(func.coalesce(func.sum(OvertimeEntry.ot_hours), 0)).where(
                OvertimeEntry.tenant_id == tenant.id,
                OvertimeEntry.work_date == as_of,
                OvertimeEntry.status.in_(OT_STATUSES),
            )
        )
    ).scalar_one()

    truncated = len(out) > limit
    return {
        "production_date": as_of.isoformat(),
        "note": NOTE,
        "total_shortfall_heads": total_shortfall,
        "total_advisory_ot_hours": str(_q2(total_advisory)),
        "recorded_approved_ot_hours": str(_q2(ot_hours)),
        "classic_optimiser": False,
        "truncated": truncated,
        "rows": out[:limit],
    }

"""New effective-dated Bangladesh wage schedule version (HR-entered from the circular).

Rules (all enforced here on the server, never only in the UI):
- Figures come only from HR. Nothing is hard-coded: no unofficial numbers are stored.
- A version is a NEW DRAFT rule set. The approved 2023 set and its rate rows are never edited.
- Each figure set must cover exactly the same grade codes as the schedule it copies from.
- basic + house rent + medical + transport + food + other allowance must equal the entered gross.
- Worker and employee grades 1-4 must not rise as the grade number goes up (G1 >= G2 >= G3 >= G4).
- The effective date must be the 1st of a month: payroll prices a whole month on one salary, so a
  mid-month switch cannot be priced correctly yet (see the mid-month note in the Bangladesh HR runbook).
- Approval (existing POST /rules/{id}/approve) ends the previous approved version the day before
  this one starts. Nothing else on the old version changes.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Tenant, User
from app.models.hr_bd import HrBdRuleSet, HrBdWageScheduleRate
from app.modules.audit.service import log_action
from app.modules.hr_localization import bd_rmg_catalog as cat
from app.modules.hr_localization.rules_service import OFFICIAL_CODE

RATE_FIELDS = ("basic", "house_rent", "medical", "transport", "food")
GRADE_CODE = re.compile(r"^(W|E)-G([1-4])$")
MAX_VALUE = Decimal("10000000")
MONEY_PLACES = Decimal("0.0001")
SOURCE_PAGE_HR = "HR circular entry"


@dataclass(frozen=True)
class RateEntry:
    rate_code: str
    basic: Decimal
    house_rent: Decimal
    medical: Decimal
    transport: Decimal
    food: Decimal
    other_allowance: Decimal  # copied from the source row (HR does not enter it here)
    gross: Decimal


def parse_money(value: Any, label: str) -> Decimal:
    try:
        d = Decimal(str(value).strip())
    except (InvalidOperation, ValueError, TypeError):
        raise HTTPException(status_code=400, detail=f"{label} must be a number")
    if not d.is_finite() or d < 0 or d > MAX_VALUE:
        raise HTTPException(status_code=400, detail=f"{label} must be between 0 and {MAX_VALUE}")
    return d.quantize(MONEY_PLACES)


def validate_entries(entries: list[RateEntry], source_codes: set[str], effective_from: date) -> None:
    """Raise 400 with a plain message on the first problem family (all problems listed together)."""
    errors: list[str] = []
    codes = [e.rate_code for e in entries]
    if len(codes) != len(set(codes)):
        errors.append("Each grade may appear only once")
    missing = sorted(source_codes - set(codes))
    extra = sorted(set(codes) - source_codes)
    if missing:
        errors.append(f"Missing grade(s): {', '.join(missing)}")
    if extra:
        errors.append(f"Unknown grade(s): {', '.join(extra)}")
    for e in entries:
        total = e.basic + e.house_rent + e.medical + e.transport + e.food + e.other_allowance
        if total != e.gross:
            errors.append(f"{e.rate_code}: basic + allowances = {total}, but gross entered is {e.gross}")
        if e.basic <= 0:
            errors.append(f"{e.rate_code}: basic must be more than 0")
    by_code = {e.rate_code: e for e in entries}
    for family in ("W", "E"):
        grades = [(int(m.group(2)), by_code[c]) for c in by_code if (m := GRADE_CODE.match(c)) and m.group(1) == family]
        grades.sort(key=lambda g: g[0])
        for (n1, g1), (n2, g2) in zip(grades, grades[1:]):
            if g2.gross > g1.gross or g2.basic > g1.basic:
                errors.append(f"{family}-G{n2} must not pay more than {family}-G{n1} (grades go down as the number goes up)")
    if effective_from.day != 1:
        errors.append("The effective date must be the 1st of a month")
    if effective_from < cat.WAGE_EFFECTIVE_FROM:
        errors.append(f"The effective date cannot be before {cat.WAGE_EFFECTIVE_FROM.isoformat()}")
    if errors:
        raise HTTPException(status_code=400, detail="; ".join(errors))


def entries_from_payload(rows: list[Any], source_rates: dict[str, HrBdWageScheduleRate]) -> list[RateEntry]:
    out: list[RateEntry] = []
    for row in rows:
        code = (row.rate_code or "").strip()
        src = source_rates.get(code)
        values = {f: parse_money(getattr(row, f), f"{code} {f.replace('_', ' ')}") for f in RATE_FIELDS}
        gross = parse_money(row.gross, f"{code} gross")
        other = Decimal(src.other_allowance) if src is not None else Decimal("0")
        out.append(RateEntry(rate_code=code, **values, other_allowance=other, gross=gross))
    return out


def _fingerprint(circular_reference: str, entries: list[RateEntry], effective_from: date) -> str:
    payload = {
        "effective_from": effective_from.isoformat(),
        "circular_reference": circular_reference,
        "rates": [
            {"rate_code": e.rate_code, **{f: str(getattr(e, f)) for f in (*RATE_FIELDS, "gross")}}
            for e in sorted(entries, key=lambda e: e.rate_code)
        ],
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


async def latest_approved_set(db: AsyncSession, tenant_id: int) -> HrBdRuleSet | None:
    return (
        await db.execute(
            select(HrBdRuleSet)
            .where(HrBdRuleSet.tenant_id == tenant_id, HrBdRuleSet.code == OFFICIAL_CODE, HrBdRuleSet.status == "APPROVED")
            .order_by(HrBdRuleSet.effective_from.desc(), HrBdRuleSet.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def rates_of(db: AsyncSession, tenant_id: int, rule_set_id: int) -> dict[str, HrBdWageScheduleRate]:
    rows = (
        await db.execute(
            select(HrBdWageScheduleRate).where(
                HrBdWageScheduleRate.tenant_id == tenant_id, HrBdWageScheduleRate.rule_set_id == rule_set_id
            )
        )
    ).scalars().all()
    return {r.rate_code: r for r in rows}


async def _check_start_after_latest(db: AsyncSession, tenant_id: int, effective_from: date) -> None:
    latest = await latest_approved_set(db, tenant_id)
    if latest is not None and effective_from <= latest.effective_from:
        raise HTTPException(
            status_code=400,
            detail=f"The effective date must be after the approved schedule that starts {latest.effective_from.isoformat()}",
        )


async def create_version(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    effective_from: date,
    circular_reference: str,
    rows: list[Any],
) -> HrBdRuleSet:
    """Create a DRAFT copy of the latest approved schedule with HR's figures. Tenant must be locked."""
    source = await latest_approved_set(db, tenant.id)
    if source is None:
        raise HTTPException(status_code=409, detail="No approved wage schedule to copy from. Approve the official schedule first.")
    source_rates = await rates_of(db, tenant.id, source.id)
    await _check_start_after_latest(db, tenant.id, effective_from)
    entries = entries_from_payload(rows, source_rates)
    validate_entries(entries, set(source_rates), effective_from)

    catalog_version = f"WAGE-{effective_from.isoformat()}"
    clash = (
        await db.execute(
            select(HrBdRuleSet.id).where(
                HrBdRuleSet.tenant_id == tenant.id,
                HrBdRuleSet.code == OFFICIAL_CODE,
                HrBdRuleSet.catalog_version == catalog_version,
            )
        )
    ).first()
    if clash is not None:
        raise HTTPException(status_code=409, detail=f"A schedule version starting {effective_from.isoformat()} already exists")

    rs = HrBdRuleSet(
        tenant_id=tenant.id,
        code=OFFICIAL_CODE,
        catalog_version=catalog_version,
        effective_from=effective_from,
        status="DRAFT",
        source_manifest_sha256=_fingerprint(circular_reference, entries, effective_from),
        source_refs={
            "entered_by_hr": True,
            "circular_reference": circular_reference,
            "copied_from_rule_set_id": source.id,
            "copied_from_catalog_version": source.catalog_version,
        },
        rules_json=dict(source.rules_json or {}),
        created_by=user.id,
    )
    db.add(rs)
    await db.flush()
    _add_rate_rows(db, tenant.id, rs.id, entries, source_rates, effective_from)
    await log_action(
        db, tenant_id=tenant.id, user_id=user.id, action="HR_BD_WAGE_SCHEDULE_DRAFTED",
        resource=f"hr.bd.rule_set:{rs.id}",
        details=f"{catalog_version} copied from #{source.id}; circular: {circular_reference}",
    )
    await db.flush()
    return rs


def _add_rate_rows(
    db: AsyncSession,
    tenant_id: int,
    rule_set_id: int,
    entries: list[RateEntry],
    source_rates: dict[str, HrBdWageScheduleRate],
    effective_from: date,
) -> None:
    for e in entries:
        src = source_rates[e.rate_code]
        db.add(
            HrBdWageScheduleRate(
                tenant_id=tenant_id,
                rule_set_id=rule_set_id,
                rate_code=e.rate_code,
                schedule_class=src.schedule_class,
                employment_stage=src.employment_stage,
                grade_code=src.grade_code,
                designation_scope=list(src.designation_scope or []),
                basic=e.basic,
                house_rent=e.house_rent,
                medical=e.medical,
                transport=e.transport,
                food=e.food,
                other_allowance=Decimal(src.other_allowance),
                gross=e.gross,
                annual_increment_pct=src.annual_increment_pct,
                apprentice_months=src.apprentice_months,
                effective_from=effective_from,
                source_page=SOURCE_PAGE_HR,
            )
        )


async def update_draft(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    rs: HrBdRuleSet,
    circular_reference: str,
    rows: list[Any],
) -> HrBdRuleSet:
    """Replace the figures of a DRAFT version in place. Approved rows are never touched."""
    if rs.status != "DRAFT":
        raise HTTPException(status_code=409, detail="Only a DRAFT schedule version can be edited")
    source_id = (rs.source_refs or {}).get("copied_from_rule_set_id")
    source_rates = await rates_of(db, tenant.id, int(source_id)) if source_id else {}
    if not source_rates:
        raise HTTPException(status_code=409, detail="The copied source schedule is missing; create a new version instead")
    await _check_start_after_latest(db, tenant.id, rs.effective_from)
    entries = entries_from_payload(rows, source_rates)
    validate_entries(entries, set(source_rates), rs.effective_from)

    current = await rates_of(db, tenant.id, rs.id)
    for e in entries:
        row = current.get(e.rate_code)
        if row is None:
            raise HTTPException(status_code=409, detail=f"Draft has no row for {e.rate_code}")
        row.basic, row.house_rent, row.medical = e.basic, e.house_rent, e.medical
        row.transport, row.food, row.gross = e.transport, e.food, e.gross
    rs.source_manifest_sha256 = _fingerprint(circular_reference, entries, rs.effective_from)
    rs.source_refs = {**(rs.source_refs or {}), "circular_reference": circular_reference}
    await log_action(
        db, tenant_id=tenant.id, user_id=user.id, action="HR_BD_WAGE_SCHEDULE_DRAFT_EDITED",
        resource=f"hr.bd.rule_set:{rs.id}", details=f"{rs.catalog_version}; circular: {circular_reference}",
    )
    await db.flush()
    return rs


async def end_previous_version_on_approval(db: AsyncSession, tenant_id: int, rs: HrBdRuleSet, user_id: int | None) -> None:
    """Approving a later version ends the single open approved version before it, the day before the new start.

    Only that one version's effective_to changes (its rate rows are never edited). If more than one version
    would clash, nothing is changed and the normal overlap check refuses approval.
    """
    previous = (
        await db.execute(
            select(HrBdRuleSet)
            .where(
                HrBdRuleSet.tenant_id == tenant_id,
                HrBdRuleSet.code == rs.code,
                HrBdRuleSet.status == "APPROVED",
                HrBdRuleSet.id != rs.id,
                HrBdRuleSet.effective_from < rs.effective_from,
                or_(HrBdRuleSet.effective_to.is_(None), HrBdRuleSet.effective_to >= rs.effective_from),
            )
            .with_for_update()
        )
    ).scalars().all()
    if len(previous) != 1:
        return
    prev = previous[0]
    new_end = rs.effective_from - timedelta(days=1)
    old_end = prev.effective_to.isoformat() if prev.effective_to else "open"
    prev.effective_to = new_end
    await log_action(
        db, tenant_id=tenant_id, user_id=user_id, action="HR_BD_RULE_SET_END_DATED",
        resource=f"hr.bd.rule_set:{prev.id}",
        details=f"effective_to {old_end} -> {new_end.isoformat()} (superseded by #{rs.id} from {rs.effective_from.isoformat()})",
    )

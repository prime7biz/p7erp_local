"""Create, tag or roll back DRAFT vouchers from a parsed Tally day book.

Run inside the backend container. The parsed payload is read from stdin.

    # 1. Import drafts (ERP numbers; Tally number kept in narration and reference)
    python scripts/tally_daybook_import/import_daybook.py --dry-run --company-code C --actor-user-id 1 --bill-ledgers F < payload.json
    python scripts/tally_daybook_import/import_daybook.py --apply   --company-code C --actor-user-id 1 --bill-ledgers F < payload.json

    # 2. Tag drafts that already exist with bill references (no voucher is created)
    python scripts/tally_daybook_import/import_daybook.py --attach-intents --dry-run|--apply --company-code C --actor-user-id 1 --bill-ledgers F < payload.json

    # 3. Undo an import: delete only the DRAFT vouchers listed in a manifest
    python scripts/tally_daybook_import/import_daybook.py --rollback --dry-run|--apply --company-code C --actor-user-id 1 --manifest M

--dry-run runs every check inside one database transaction and then rolls it back,
so nothing is saved and voucher number series do not move.
--bill-ledgers is a git-ignored JSON file: {"<ledger id>": "ADVANCE|HAND_LOAN|RECEIVABLE|PAYABLE"}.
Without it no bill references are written.
The Tally number is stored in the narration and in voucher.reference.

Do not run --apply on production until migration 339 is deployed, the flag
finance_sub_ledger_tracking_v1 is on for that company, a verified backup exists,
and a person has approved the ledger match list.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy import delete, func, select

from app.common.authority.master_change_guard import assert_master_direct_mutate_allowed
from app.common.rls import bind_session_bypass, bind_session_tenant
from app.database import AsyncSessionLocal
from app.models.finance import (
    BillAllocation,
    BillReference,
    ChartOfAccount,
    FinanceSubAccount,
    Voucher,
    VoucherLine,
    VoucherLineBillIntent,
)
from app.modules.audit.service import log_action
from app.modules.finance.coa_interest.lifecycle import on_coa_interest_voucher_deleted
from app.modules.finance.router import _invalidate_account_group_hierarchy_cache
from app.modules.finance.sub_ledger_service import replace_line_intents
from app.modules.finance.voucher_controls import allocate_series_voucher_number, compute_duplicate_risk_hash
from app.modules.finance.voucher_history import record_voucher_event
from app.modules.finance.voucher_signature import apply_voucher_signature

SOURCE_MODULE = "TALLY_DAYBOOK_IMPORT"
# Which side of a ledger starts a new bill, per bill kind. The other side settles a bill.
NEW_BILL_SIDE = {"ADVANCE": "DEBIT", "RECEIVABLE": "DEBIT", "HAND_LOAN": "CREDIT", "PAYABLE": "CREDIT"}


class DaybookImportError(Exception):
    """Something is wrong with the data or the company. Nothing is saved when this is raised."""


def sort_key(row: dict) -> tuple:
    text = row.get("voucher_date") or row.get("voucher_date_text") or ""
    for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d-%b-%y"):
        try:
            parsed = datetime.strptime(text, fmt).date()
            break
        except ValueError:
            parsed = date.min
    return (parsed, row.get("tally_type") or "", row.get("tally_no") or "")


def load_bill_kinds(path: str | None) -> dict[int, str]:
    """Read the ledger -> bill kind map. Empty when no file is given."""
    if not path:
        return {}
    with open(path, encoding="utf-8-sig") as fh:
        raw = json.load(fh)
    kinds: dict[int, str] = {}
    for account_id, kind in raw.items():
        if kind not in NEW_BILL_SIDE:
            raise DaybookImportError(f"Bill kind {kind!r} for ledger {account_id} is not one of {sorted(NEW_BILL_SIDE)}.")
        kinds[int(account_id)] = kind
    return kinds


def intents_for_line(kind: str | None, entry_type: str, reference_no: str, amount: str) -> list[dict]:
    """Bill references for one line. New bill on the new side, otherwise settle on account.

    ON_ACCOUNT carries no target bill: the day book does not say which bill a payment settles.
    """
    if not kind:
        return []
    if entry_type == NEW_BILL_SIDE[kind]:
        return [{"allocation_type": "NEW_REF", "reference_no": reference_no[:50], "amount": str(amount)}]
    return [
        {
            "allocation_type": "ON_ACCOUNT",
            "reference_no": None,
            "amount": str(amount),
            "notes": "Tally day book: settled on account (no bill named in the book)",
        }
    ]


def _intent_objects(intents: list[dict]) -> list[SimpleNamespace]:
    """Every field the sub-ledger service reads, so missing keys never raise."""
    defaults = {
        "allocation_type": None,
        "reference_no": None,
        "amount": None,
        "target_bill_reference_id": None,
        "due_date": None,
        "notes": None,
    }
    return [SimpleNamespace(**{**defaults, **intent}) for intent in intents]


async def _resolve_company(db, company_code: str, actor_user_id: int):
    from app.models.tenant import Tenant
    from app.models.user import User

    await bind_session_bypass(db)
    tenant = (await db.execute(select(Tenant).where(Tenant.company_code == company_code))).scalar_one_or_none()
    if tenant is None:
        raise DaybookImportError(f"Company {company_code} was not found.")
    await bind_session_tenant(db, tenant.id)
    actor = await db.get(User, actor_user_id)
    if actor is None or actor.tenant_id != tenant.id:
        raise DaybookImportError("actor-user-id is not a user of this company.")
    return tenant, actor


async def import_vouchers(db, *, tenant, actor, rows: list[dict], bill_kinds: dict[int, str]) -> dict:
    """Create one DRAFT per Tally voucher. A voucher already imported (same reference) is skipped."""
    report: dict = {"created": [], "skipped": []}
    for row in sorted(rows, key=sort_key):
        ref = (row.get("reference") or "")[:64]
        existing = (
            await db.execute(select(Voucher.id).where(Voucher.tenant_id == tenant.id, Voucher.reference == ref))
        ).scalar_one_or_none()
        if existing is not None:
            report["skipped"].append({"reference": ref, "reason": "already imported", "voucher_id": existing})
            continue
        voucher_date = date.fromisoformat(row["voucher_date"])
        number, seq, series_key, fy = await allocate_series_voucher_number(
            db, tenant_id=tenant.id, voucher_date=voucher_date, voucher_type=row["erp_type"], branch_code=None
        )
        voucher = Voucher(
            tenant_id=tenant.id,
            voucher_number=number,
            voucher_type=row["erp_type"],
            voucher_date=voucher_date,
            status="DRAFT",
            description=(row.get("narration") or "")[:4000],
            reference=ref,
            source_module=SOURCE_MODULE,
            source_module_ref=ref,
            allow_manual_edit=True,
            instrument_reference=row.get("instrument_reference"),
            series_sequence=seq,
            number_series_key=series_key,
            fiscal_year=fy,
            currency="BDT",
            base_currency="BDT",
            exchange_rate="1",
            created_by=actor.id,
        )
        db.add(voucher)
        await db.flush()
        built: list[VoucherLine] = []
        account_ids: list[int] = []
        for line in row["lines"]:
            account = await db.get(ChartOfAccount, int(line["account_id"]))
            if account is None or account.tenant_id != tenant.id:
                raise DaybookImportError(f"Ledger {line['account_id']} is not in this company.")
            account_ids.append(account.id)
            built_line = VoucherLine(
                tenant_id=tenant.id,
                voucher_id=voucher.id,
                account_id=account.id,
                sub_account_id=line.get("sub_account_id"),
                entry_type=line["entry_type"],
                amount=str(line["amount"]),
                base_amount=str(line["amount"]),
                currency="BDT",
                exchange_rate="1",
            )
            db.add(built_line)
            built.append(built_line)
        debit = sum(Decimal(str(line["amount"])) for line in row["lines"] if line["entry_type"] == "DEBIT")
        credit = sum(Decimal(str(line["amount"])) for line in row["lines"] if line["entry_type"] == "CREDIT")
        if debit != credit:
            raise DaybookImportError(f"{ref} is not balanced.")
        apply_voucher_signature(voucher, built)
        voucher.duplicate_risk_hash = compute_duplicate_risk_hash(
            tenant_id=tenant.id,
            voucher_date=voucher_date,
            reference=ref,
            line_account_ids=account_ids,
            debit_total=float(debit),
            credit_total=float(credit),
        )
        await db.flush()
        pairs = []
        for index, (built_line, raw) in enumerate(zip(built, row["lines"]), start=1):
            if "bill_intents" in raw:
                intents = raw["bill_intents"] or []
            else:
                intents = intents_for_line(
                    bill_kinds.get(int(raw["account_id"])), raw["entry_type"], f"{ref}-L{index}", raw["amount"]
                )
            pairs.append((built_line, _intent_objects(intents)))
        await _replace_intents(db, tenant=tenant, actor=actor, voucher=voucher, pairs=pairs)
        await record_voucher_event(
            db,
            tenant_id=tenant.id,
            user_id=actor.id,
            voucher_id=voucher.id,
            event="create",
            summary="Imported Tally day book draft",
            to_status="DRAFT",
        )
        report["created"].append({"reference": ref, "voucher_id": voucher.id, "voucher_number": number})
    return report


async def _replace_intents(db, *, tenant, actor, voucher: Voucher, pairs: list) -> None:
    try:
        await replace_line_intents(
            db,
            tenant_id=tenant.id,
            user_id=actor.id,
            voucher=voucher,
            pairs=pairs,
            feature_flags=tenant.feature_flags,
        )
    except HTTPException as exc:
        raise DaybookImportError(f"{voucher.reference or voucher.id}: {exc.detail}") from None


def _match_db_lines(payload_lines: list[dict], db_lines: list[VoucherLine]) -> list[VoucherLine]:
    """Pair payload lines with stored lines by ledger, side and amount (same order as stored)."""
    buckets: dict[tuple, list[VoucherLine]] = {}
    for row in sorted(db_lines, key=lambda item: item.id):
        key = (row.account_id, row.entry_type, Decimal(str(row.amount)))
        buckets.setdefault(key, []).append(row)
    matched = []
    for raw in payload_lines:
        key = (int(raw["account_id"]), raw["entry_type"], Decimal(str(raw["amount"])))
        bucket = buckets.get(key)
        if not bucket:
            raise DaybookImportError("A stored draft line does not match the payload; not tagged.")
        matched.append(bucket.pop(0))
    return matched


async def attach_intents(db, *, tenant, actor, rows: list[dict], bill_kinds: dict[int, str]) -> dict:
    """Tag existing DRAFT vouchers with bill references. Only DRAFT vouchers from this import are touched."""
    if not bill_kinds:
        raise DaybookImportError("No bill ledgers were given (--bill-ledgers); nothing to attach.")
    report: dict = {"tagged": [], "skipped": []}
    for row in sorted(rows, key=sort_key):
        ref = (row.get("reference") or "")[:64]
        voucher = (
            await db.execute(
                select(Voucher).where(
                    Voucher.tenant_id == tenant.id,
                    Voucher.reference == ref,
                    Voucher.source_module == SOURCE_MODULE,
                )
            )
        ).scalar_one_or_none()
        if voucher is None:
            report["skipped"].append({"reference": ref, "reason": "not imported"})
            continue
        if voucher.status != "DRAFT":
            raise DaybookImportError(f"{ref} is {voucher.status}; only DRAFT vouchers can be tagged.")
        has_intents = (
            await db.execute(
                select(func.count(VoucherLineBillIntent.id)).where(
                    VoucherLineBillIntent.tenant_id == tenant.id,
                    VoucherLineBillIntent.voucher_id == voucher.id,
                )
            )
        ).scalar_one()
        if has_intents:
            report["skipped"].append({"reference": ref, "reason": "already tagged", "voucher_id": voucher.id})
            continue
        db_lines = list(
            (await db.execute(select(VoucherLine).where(VoucherLine.voucher_id == voucher.id))).scalars().all()
        )
        if len(db_lines) != len(row["lines"]):
            raise DaybookImportError(f"{ref} has {len(db_lines)} stored lines but the payload has {len(row['lines'])}.")
        matched = _match_db_lines(row["lines"], db_lines)
        pairs = []
        total = 0
        for index, (db_line, raw) in enumerate(zip(matched, row["lines"]), start=1):
            intents = intents_for_line(
                bill_kinds.get(int(raw["account_id"])), raw["entry_type"], f"{ref}-L{index}", raw["amount"]
            )
            total += len(intents)
            pairs.append((db_line, _intent_objects(intents)))
        if total == 0:
            report["skipped"].append({"reference": ref, "reason": "no bill ledgers on this voucher"})
            continue
        await _replace_intents(db, tenant=tenant, actor=actor, voucher=voucher, pairs=pairs)
        await record_voucher_event(
            db,
            tenant_id=tenant.id,
            user_id=actor.id,
            voucher_id=voucher.id,
            event="update",
            summary=f"Tally bill references attached to draft ({total})",
            from_status="DRAFT",
            to_status="DRAFT",
        )
        report["tagged"].append({"reference": ref, "voucher_id": voucher.id, "intents": total})
    return report


async def rollback_manifest(db, *, tenant, actor, manifest: dict) -> dict:
    """Delete the listed DRAFT vouchers and retire ledgers / sub-accounts nothing uses any more.

    Refuses the whole run if any voucher is not a DRAFT from this import.
    """
    voucher_ids = sorted({int(item) for item in manifest.get("voucher_ids", [])})
    ledger_ids = sorted({int(item) for item in manifest.get("ledger_ids", [])})
    sub_ids = sorted({int(item) for item in manifest.get("sub_account_ids", [])})
    if not voucher_ids and not ledger_ids and not sub_ids:
        raise DaybookImportError("The manifest lists nothing to roll back.")
    vouchers = list(
        (
            await db.execute(select(Voucher).where(Voucher.tenant_id == tenant.id, Voucher.id.in_(voucher_ids)))
        ).scalars().all()
    )
    if len(vouchers) != len(voucher_ids):
        raise DaybookImportError("Some manifest vouchers are not in this company.")
    for voucher in vouchers:
        if voucher.status != "DRAFT":
            raise DaybookImportError(f"{voucher.voucher_number} is {voucher.status}; rollback stops (nothing deleted).")
        if voucher.source_module != SOURCE_MODULE or not voucher.allow_manual_edit:
            raise DaybookImportError(f"{voucher.voucher_number} is not a Tally import draft; rollback stops.")
    report: dict = {"deleted_vouchers": [], "ledgers": [], "sub_accounts": []}
    for voucher in vouchers:
        await record_voucher_event(
            db,
            tenant_id=tenant.id,
            user_id=actor.id,
            voucher_id=voucher.id,
            event="deleted",
            summary=f"Rolled back Tally import draft {voucher.voucher_number}",
            from_status="DRAFT",
        )
        await on_coa_interest_voucher_deleted(db, tenant.id, voucher)
        # Bulk deletes: the tags go first, then the lines, then the voucher header.
        await db.execute(
            delete(VoucherLineBillIntent)
            .where(VoucherLineBillIntent.tenant_id == tenant.id, VoucherLineBillIntent.voucher_id == voucher.id)
            .execution_options(synchronize_session=False)
        )
        await db.execute(
            delete(VoucherLine)
            .where(VoucherLine.tenant_id == tenant.id, VoucherLine.voucher_id == voucher.id)
            .execution_options(synchronize_session=False)
        )
        await db.delete(voucher)
        report["deleted_vouchers"].append({"voucher_id": voucher.id, "voucher_number": voucher.voucher_number})
    await db.flush()

    if ledger_ids:
        assert_master_direct_mutate_allowed(tenant)
        for account in (
            await db.execute(select(ChartOfAccount).where(ChartOfAccount.tenant_id == tenant.id, ChartOfAccount.id.in_(ledger_ids)))
        ).scalars().all():
            used = (
                await db.execute(select(func.count(VoucherLine.id)).where(VoucherLine.account_id == account.id))
            ).scalar_one() + (
                await db.execute(select(func.count(BillReference.id)).where(BillReference.account_id == account.id))
            ).scalar_one()
            if used:
                report["ledgers"].append({"account_id": account.id, "result": "kept (still used)"})
                continue
            account.is_active = False
            report["ledgers"].append({"account_id": account.id, "result": "deactivated"})
    sub_accounts = []
    if sub_ids:
        sub_result = await db.execute(
            select(FinanceSubAccount).where(
                FinanceSubAccount.tenant_id == tenant.id,
                FinanceSubAccount.id.in_(sub_ids),
            )
        )
        sub_accounts = list(sub_result.scalars().all())
    for sub in sub_accounts:
        used = (
            await db.execute(select(func.count(VoucherLine.id)).where(VoucherLine.sub_account_id == sub.id))
        ).scalar_one() + (
            await db.execute(select(func.count(BillReference.id)).where(BillReference.sub_account_id == sub.id))
        ).scalar_one() + (
            await db.execute(select(func.count(BillAllocation.id)).where(BillAllocation.sub_account_id == sub.id))
        ).scalar_one()
        if used:
            report["sub_accounts"].append({"sub_account_id": sub.id, "result": "kept (still used)"})
            continue
        sub.is_active = False
        report["sub_accounts"].append({"sub_account_id": sub.id, "result": "deactivated"})
    if ledger_ids:
        await _invalidate_account_group_hierarchy_cache(tenant.id)
    await log_action(
        db,
        tenant.id,
        "tally_daybook_rollback",
        user_id=actor.id,
        resource="finance_voucher",
        details=f"Rolled back {len(report['deleted_vouchers'])} Tally draft(s)",
    )
    return report


async def _run(*, mode: str, apply: bool, company_code: str, actor_user_id: int, rows: list[dict], bill_kinds: dict, manifest: dict | None) -> dict:
    async with AsyncSessionLocal() as db:
        try:
            tenant, actor = await _resolve_company(db, company_code, actor_user_id)
            if mode == "rollback":
                report = await rollback_manifest(db, tenant=tenant, actor=actor, manifest=manifest or {})
            elif mode == "attach":
                report = await attach_intents(db, tenant=tenant, actor=actor, rows=rows, bill_kinds=bill_kinds)
            else:
                report = await import_vouchers(db, tenant=tenant, actor=actor, rows=rows, bill_kinds=bill_kinds)
            if apply:
                await db.commit()
            else:
                await db.rollback()
        except (DaybookImportError, HTTPException) as exc:
            await db.rollback()
            detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
            raise SystemExit(f"Refused, nothing saved: {detail}") from None
        except Exception:
            await db.rollback()
            raise
    report.update({"company_code": company_code, "mode": mode, "committed": apply})
    if not apply:
        report["note"] = "Dry run: every check ran inside a transaction that was rolled back. Nothing was saved."
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--attach-intents", action="store_true")
    parser.add_argument("--rollback", action="store_true")
    parser.add_argument("--company-code", default="")
    parser.add_argument("--actor-user-id", type=int, default=0)
    parser.add_argument("--bill-ledgers", default="")
    parser.add_argument("--manifest", default="")
    args = parser.parse_args()
    if args.apply == args.dry_run:
        raise SystemExit("Choose exactly one of --dry-run or --apply.")
    if args.attach_intents and args.rollback:
        raise SystemExit("Choose either --attach-intents or --rollback, not both.")
    mode = "rollback" if args.rollback else "attach" if args.attach_intents else "import"
    if not args.company_code or args.actor_user_id <= 0:
        raise SystemExit("--company-code and --actor-user-id are required.")
    manifest = None
    rows: list[dict] = []
    if mode == "rollback":
        if not args.manifest:
            raise SystemExit("--rollback needs --manifest.")
        with open(args.manifest, encoding="utf-8-sig") as fh:
            manifest = json.load(fh)
    else:
        rows = (json.load(sys.stdin).get("vouchers")) or []
    try:
        bill_kinds = load_bill_kinds(args.bill_ledgers or None)
    except DaybookImportError as exc:
        raise SystemExit(str(exc)) from None
    report = asyncio.run(
        _run(
            mode=mode,
            apply=args.apply,
            company_code=args.company_code,
            actor_user_id=args.actor_user_id,
            rows=rows,
            bill_kinds=bill_kinds,
            manifest=manifest,
        )
    )
    json.dump(report, sys.stdout, indent=2, default=str)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()

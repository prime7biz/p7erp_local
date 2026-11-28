"""Tally day book import checks. Uses made-up lines only, never a real company file.

Run: docker compose exec -T backend pytest tests/test_tally_daybook_import.py -q
"""

from __future__ import annotations

import importlib.util
import json
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.models.finance import Voucher, VoucherLine, VoucherLineBillIntent
from tests.benchmark_fixtures import seed_tenant_admin
from tests.finance_statement_fixtures import seed_world

_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts" / "tally_daybook_import"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, _SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


parse_daybook = _load("parse_daybook")
importer = _load("import_daybook")
reconcile_daybook = _load("reconcile_daybook")


SAMPLE = """
Day Book
Page 1
CPV #0001 06-Jul-26
Cash - Head Office 1,05,512.00 Cr
Rent 1,05,512.00 Dr
Being office rent cheque AF1280655
JV #0002 06-Jul-26
Sales 10.00 Cr
Cash 9.00 Dr
"""


def test_parser_keeps_balanced_vouchers_and_holds_the_rest():
    ok, held = parse_daybook.parse_daybook_text(SAMPLE)
    assert len(ok) == 1
    assert ok[0]["erp_type"] == "PAYMENT"
    assert ok[0]["debit_total"] == "105512.00"
    assert ok[0]["narration"].startswith("[Tally Ref: CPV#0001]")
    assert ok[0]["instrument_reference"] == "AF1280655"
    assert ok[0]["reference"] == "TALLY-06-Jul-26-CPV-0001"
    assert held[0]["reason"] == "does not balance"
    # The parser reads the Dr/Cr suffix format only; the PDF layout is handled by an untracked local script.


# ---------- pure rules (no database) ----------


def test_new_bill_on_the_new_side_and_settlement_on_the_other_side():
    payable_credit = importer.intents_for_line("PAYABLE", "CREDIT", "TALLY-X-L1", "250.00")
    assert payable_credit == [{"allocation_type": "NEW_REF", "reference_no": "TALLY-X-L1", "amount": "250.00"}]
    payable_debit = importer.intents_for_line("PAYABLE", "DEBIT", "TALLY-X-L2", "100.00")
    assert payable_debit[0]["allocation_type"] == "ON_ACCOUNT"
    assert "target_bill_reference_id" not in payable_debit[0]
    assert importer.intents_for_line("ADVANCE", "DEBIT", "TALLY-X-L3", "5.00")[0]["allocation_type"] == "NEW_REF"
    assert importer.intents_for_line("ADVANCE", "CREDIT", "TALLY-X-L4", "5.00")[0]["allocation_type"] == "ON_ACCOUNT"
    assert importer.intents_for_line("HAND_LOAN", "CREDIT", "TALLY-X-L5", "9.00")[0]["allocation_type"] == "NEW_REF"
    assert importer.intents_for_line("HAND_LOAN", "DEBIT", "TALLY-X-L6", "9.00")[0]["allocation_type"] == "ON_ACCOUNT"
    assert importer.intents_for_line("RECEIVABLE", "DEBIT", "TALLY-X-L7", "1.00")[0]["allocation_type"] == "NEW_REF"


def test_ledgers_without_a_bill_kind_get_no_references():
    assert importer.intents_for_line(None, "DEBIT", "TALLY-X-L1", "250.00") == []


def test_reference_number_is_capped_at_the_column_length():
    long_ref = "TALLY-" + "X" * 80
    intents = importer.intents_for_line("PAYABLE", "CREDIT", long_ref, "1.00")
    assert len(intents[0]["reference_no"]) == 50


def test_unknown_bill_kind_in_the_map_is_refused(tmp_path):
    path = tmp_path / "kinds.json"
    path.write_text(json.dumps({"12": "CASH"}), encoding="utf-8")
    with pytest.raises(importer.DaybookImportError):
        importer.load_bill_kinds(str(path))


def test_bill_kind_map_is_read_with_integer_keys(tmp_path):
    path = tmp_path / "kinds.json"
    path.write_text(json.dumps({"12": "PAYABLE", "13": "HAND_LOAN"}), encoding="utf-8")
    assert importer.load_bill_kinds(str(path)) == {12: "PAYABLE", 13: "HAND_LOAN"}


def test_reconciliation_totals_flags_and_cash_movement():
    payload = {
        "vouchers": [
            {
                "reference": "TALLY-2026-07-06-CPV-0001",
                "voucher_date": "2026-07-06",
                "tally_type": "CPV",
                "tally_no": "0001",
                "erp_type": "PAYMENT",
                "lines": [
                    {"account_id": 1, "ledger_name": "Rent", "entry_type": "DEBIT", "amount": "105512.00"},
                    {"account_id": 2, "ledger_name": "Cash - Head Office", "entry_type": "CREDIT", "amount": "105512.00"},
                ],
            },
            {
                "reference": "TALLY-2026-07-07-JV-0002",
                "voucher_date": "2026-07-07",
                "tally_type": "JV",
                "tally_no": "0002",
                "erp_type": "JOURNAL",
                "lines": [
                    {"account_id": 3, "ledger_name": "Staff advance", "entry_type": "DEBIT", "amount": "10.00", "sub_account_id": 5},
                    {"account_id": 4, "ledger_name": "Payable", "entry_type": "CREDIT", "amount": "6.00"},
                    {"account_id": 2, "ledger_name": "Cash - Head Office", "entry_type": "CREDIT", "amount": "4.00"},
                ],
            },
        ]
    }
    result = reconcile_daybook.reconcile(payload, unassigned_sub_id=5, cash_ids={2})
    assert result["vouchers"] == 2
    assert result["total_debit"] == result["total_credit"]
    assert result["unbalanced"] == []
    assert result["by_tally_type"] == {"CPV": 1, "JV": 1}
    assert result["compound_journals"] == 1
    cash = dict(result["cash_net_movement"])
    # Both vouchers credit cash: 105,512.00 + 4.00 leave the account.
    assert cash["Cash - Head Office"] == Decimal("-105516.00")
    flagged = {item["reference"]: item["notes"] for item in result["flagged"]}
    assert flagged == {"TALLY-2026-07-07-JV-0002": ["staff advance without a person"]}


# ---------- database behaviour (rolled back after each test) ----------


def _journal_row(debit_id: int, credit_id: int, tally_no: str = "0001") -> dict:
    return {
        "reference": f"TALLY-2026-07-06-JV-{tally_no}",
        "voucher_date": "2026-07-06",
        "erp_type": "JOURNAL",
        "tally_type": "JV",
        "tally_no": tally_no,
        "narration": f"[Tally Ref: JV#{tally_no}] Being a test bill",
        "instrument_reference": None,
        "lines": [
            {"account_id": debit_id, "entry_type": "DEBIT", "amount": "250.00"},
            {"account_id": credit_id, "entry_type": "CREDIT", "amount": "250.00"},
        ],
    }


async def _intent_count(db, tenant_id: int, voucher_id: int) -> int:
    return (
        await db.execute(
            select(func.count(VoucherLineBillIntent.id)).where(
                VoucherLineBillIntent.tenant_id == tenant_id,
                VoucherLineBillIntent.voucher_id == voucher_id,
            )
        )
    ).scalar_one()


@pytest.mark.asyncio
async def test_import_is_repeatable_and_tagging_drafts_is_safe(db_session_integration):
    db = db_session_integration
    tenant, user, world = await seed_world(db, flags={"finance_sub_ledger_tracking_v1": True})
    ledgers = world["ledgers"]
    rows = [_journal_row(ledgers["rent"].id, ledgers["ap"].id)]
    kinds = {ledgers["ap"].id: "PAYABLE"}

    imported = await importer.import_vouchers(db, tenant=tenant, actor=user, rows=rows, bill_kinds={})
    assert len(imported["created"]) == 1
    voucher_id = imported["created"][0]["voucher_id"]
    again = await importer.import_vouchers(db, tenant=tenant, actor=user, rows=rows, bill_kinds={})
    assert again["created"] == []
    assert again["skipped"][0]["reason"] == "already imported"

    # Preview inside a savepoint: nothing may stay saved.
    savepoint = await db.begin_nested()
    preview = await importer.attach_intents(db, tenant=tenant, actor=user, rows=rows, bill_kinds=kinds)
    await savepoint.rollback()
    assert preview["tagged"][0]["intents"] == 1
    assert await _intent_count(db, tenant.id, voucher_id) == 0

    applied = await importer.attach_intents(db, tenant=tenant, actor=user, rows=rows, bill_kinds=kinds)
    assert applied["tagged"][0]["intents"] == 1
    assert await _intent_count(db, tenant.id, voucher_id) == 1
    second = await importer.attach_intents(db, tenant=tenant, actor=user, rows=rows, bill_kinds=kinds)
    assert second["tagged"] == []
    assert second["skipped"][0]["reason"] == "already tagged"


@pytest.mark.asyncio
async def test_settlement_line_gets_an_on_account_tag_without_a_bill(db_session_integration):
    """A debit on a payable settles on account. It has no reference number, which must not break tagging."""
    db = db_session_integration
    tenant, user, world = await seed_world(db, flags={"finance_sub_ledger_tracking_v1": True})
    ledgers = world["ledgers"]
    row = {
        "reference": "TALLY-2026-07-08-CPV-0001",
        "voucher_date": "2026-07-08",
        "erp_type": "PAYMENT",
        "tally_type": "CPV",
        "tally_no": "0001",
        "narration": "[Tally Ref: CPV#0001] Being supplier paid",
        "instrument_reference": None,
        "lines": [
            {"account_id": ledgers["ap"].id, "entry_type": "DEBIT", "amount": "90.00"},
            {"account_id": ledgers["cash"].id, "entry_type": "CREDIT", "amount": "90.00"},
        ],
    }
    imported = await importer.import_vouchers(db, tenant=tenant, actor=user, rows=[row], bill_kinds={})
    voucher_id = imported["created"][0]["voucher_id"]
    tagged = await importer.attach_intents(
        db, tenant=tenant, actor=user, rows=[row], bill_kinds={ledgers["ap"].id: "PAYABLE"}
    )
    assert tagged["tagged"][0]["intents"] == 1
    kinds = (
        await db.execute(
            select(VoucherLineBillIntent.allocation_type).where(VoucherLineBillIntent.voucher_id == voucher_id)
        )
    ).scalars().all()
    assert list(kinds) == ["ON_ACCOUNT"]


@pytest.mark.asyncio
async def test_rollback_deletes_only_listed_drafts_and_refuses_posted_or_foreign_ones(db_session_integration):
    db = db_session_integration
    tenant, user, world = await seed_world(db, flags={"finance_sub_ledger_tracking_v1": True})
    ledgers = world["ledgers"]
    rows = [_journal_row(ledgers["rent"].id, ledgers["ap"].id)]
    imported = await importer.import_vouchers(db, tenant=tenant, actor=user, rows=rows, bill_kinds={})
    voucher_id = imported["created"][0]["voucher_id"]
    await importer.attach_intents(db, tenant=tenant, actor=user, rows=rows, bill_kinds={ledgers["ap"].id: "PAYABLE"})

    # Another company cannot roll back this voucher.
    other_tenant, other_user = await seed_tenant_admin(db)
    with pytest.raises(importer.DaybookImportError):
        await importer.rollback_manifest(
            db, tenant=other_tenant, actor=other_user, manifest={"voucher_ids": [voucher_id]}
        )
    assert await db.get(Voucher, voucher_id) is not None

    # A posted voucher stops the whole rollback.
    voucher = await db.get(Voucher, voucher_id)
    voucher.status = "POSTED"
    await db.flush()
    with pytest.raises(importer.DaybookImportError):
        await importer.rollback_manifest(db, tenant=tenant, actor=user, manifest={"voucher_ids": [voucher_id]})
    assert await db.get(Voucher, voucher_id) is not None
    voucher.status = "DRAFT"
    await db.flush()

    # A draft is removed with its lines and tags. A ledger that is still used is kept.
    report = await importer.rollback_manifest(
        db,
        tenant=tenant,
        actor=user,
        manifest={"voucher_ids": [voucher_id], "ledger_ids": [ledgers["rent"].id]},
    )
    assert report["deleted_vouchers"][0]["voucher_id"] == voucher_id
    assert report["ledgers"][0]["result"] == "kept (still used)"
    assert await db.get(Voucher, voucher_id) is None
    line_count = (
        await db.execute(select(func.count(VoucherLine.id)).where(VoucherLine.voucher_id == voucher_id))
    ).scalar_one()
    assert line_count == 0
    assert await _intent_count(db, tenant.id, voucher_id) == 0

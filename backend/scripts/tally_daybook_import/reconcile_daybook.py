"""Reconciliation report for a parsed day book payload. No database is used.

    python scripts/tally_daybook_import/reconcile_daybook.py payload.json [unassigned_sub_id] [cash_ids]

  unassigned_sub_id  sub-account id for "staff advance without a person" (optional)
  cash_ids           comma-separated ledger ids of cash and bank accounts, e.g. 208,940,941 (optional)

Shows voucher counts, debit and credit totals, net movement on the cash and bank
ledgers, and vouchers that need a human look. Keep the output in the git-ignored
local_data folder: it names real ledgers and amounts.
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from decimal import Decimal


def _money(value: Decimal) -> str:
    return f"{value:,.2f}"


def reconcile(payload: dict, unassigned_sub_id: int | None = None, cash_ids: set[int] | None = None) -> dict:
    vouchers = payload.get("vouchers") or []
    cash_ids = cash_ids or set()
    by_type: Counter = Counter()
    by_erp: Counter = Counter()
    total_dr = Decimal("0")
    total_cr = Decimal("0")
    line_count = 0
    compound_journals = 0
    net_by_account: dict[int, Decimal] = defaultdict(lambda: Decimal("0"))
    names: dict[int, str] = {}
    flagged: list[dict] = []
    unbalanced: list[str] = []
    same_number: Counter = Counter()

    for voucher in vouchers:
        ref = voucher.get("reference", "?")
        by_type[voucher.get("tally_type", "?")] += 1
        by_erp[voucher.get("erp_type", "?")] += 1
        same_number[(voucher.get("voucher_date"), voucher.get("tally_type"), voucher.get("tally_no"))] += 1
        dr = Decimal("0")
        cr = Decimal("0")
        notes = []
        for line in voucher.get("lines", []):
            line_count += 1
            amount = Decimal(str(line["amount"]))
            account_id = int(line["account_id"])
            names.setdefault(account_id, line.get("ledger_name", f"ledger {account_id}"))
            if line["entry_type"] == "DEBIT":
                dr += amount
                net_by_account[account_id] += amount
            else:
                cr += amount
                net_by_account[account_id] -= amount
            if unassigned_sub_id is not None and line.get("sub_account_id") == unassigned_sub_id:
                notes.append("staff advance without a person")
        if dr != cr or not voucher.get("lines"):
            unbalanced.append(ref)
        total_dr += dr
        total_cr += cr
        if voucher.get("tally_type") == "JV" and len(voucher.get("lines", [])) > 2:
            compound_journals += 1
        if notes:
            flagged.append({"reference": ref, "date": voucher.get("voucher_date"), "notes": notes})

    duplicate_numbers = [key for key, count in same_number.items() if count > 1]
    cash_rows = [
        (names[account_id], net_by_account[account_id])
        for account_id in sorted(cash_ids, key=lambda item: names.get(item, ""))
        if account_id in names
    ]
    return {
        "vouchers": len(vouchers),
        "lines": line_count,
        "by_tally_type": dict(by_type),
        "by_erp_type": dict(by_erp),
        "total_debit": total_dr,
        "total_credit": total_cr,
        "unbalanced": unbalanced,
        "compound_journals": compound_journals,
        "duplicate_tally_numbers": duplicate_numbers,
        "cash_net_movement": cash_rows,
        "flagged": flagged,
    }


def to_markdown(result: dict) -> str:
    lines = [
        "# Day book reconciliation",
        "",
        f"- Vouchers: **{result['vouchers']}** (lines: {result['lines']})",
        f"- Total debit: **{_money(result['total_debit'])}**",
        f"- Total credit: **{_money(result['total_credit'])}**",
        f"- Balanced overall: **{result['total_debit'] == result['total_credit']}**",
        f"- Unbalanced vouchers: **{len(result['unbalanced'])}**",
        f"- Compound journals (3 or more lines, balanced): **{result['compound_journals']}**",
        "",
        "## Vouchers by Tally type",
        "",
        "| Tally type | Count |",
        "|---|---|",
    ]
    for key, count in sorted(result["by_tally_type"].items()):
        lines.append(f"| {key} | {count} |")
    lines += ["", "## Vouchers by ERP type", "", "| ERP type | Count |", "|---|---|"]
    for key, count in sorted(result["by_erp_type"].items()):
        lines.append(f"| {key} | {count} |")
    lines += ["", "## Cash and bank net movement (debit minus credit)", "", "| Ledger | Net |", "|---|---|"]
    for name, value in result["cash_net_movement"]:
        lines.append(f"| {name} | {_money(value)} |")
    lines += ["", "## Duplicate Tally numbers on the same date", ""]
    lines += [f"- {date} {kind} {number}" for date, kind, number in result["duplicate_tally_numbers"]] or ["- none"]
    lines += ["", "## Vouchers to review", ""]
    lines += [f"- {item['reference']} ({item['date']}): {', '.join(item['notes'])}" for item in result["flagged"]] or ["- none"]
    return "\n".join(lines) + "\n"


def main() -> None:
    if not 2 <= len(sys.argv) <= 4:
        raise SystemExit("Usage: reconcile_daybook.py <payload.json> [unassigned_sub_account_id] [cash_ledger_ids]")
    with open(sys.argv[1], encoding="utf-8-sig") as fh:
        payload = json.load(fh)
    unassigned = int(sys.argv[2]) if len(sys.argv) >= 3 and sys.argv[2] else None
    cash = {int(item) for item in sys.argv[3].split(",") if item.strip()} if len(sys.argv) == 4 else set()
    sys.stdout.write(to_markdown(reconcile(payload, unassigned, cash)))


if __name__ == "__main__":
    main()

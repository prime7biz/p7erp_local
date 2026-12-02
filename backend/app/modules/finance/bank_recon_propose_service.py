"""Read-only bank statement ↔ payment-run match proposals (confirm-first; no writes)."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.finance import BankReconciliation, BankStatementLine, PaymentRun


def _money(v: Any) -> Decimal:
    if v is None:
        return Decimal("0")
    try:
        return Decimal(str(v))
    except (InvalidOperation, ValueError, TypeError):
        return Decimal("0")


async def propose_statement_matches(
    db: AsyncSession,
    *,
    tenant_id: int,
    recon_id: int,
    tolerance: Decimal = Decimal("1.0"),
    max_day_gap: int = 7,
) -> dict[str, Any]:
    """Return ranked 1:1 proposals. Does not write matches."""
    recon = await db.get(BankReconciliation, recon_id)
    if not recon or recon.tenant_id != tenant_id:
        return {"found": False, "proposals": [], "remaining_unmatched": 0}

    lines = list(
        (
            await db.execute(
                select(BankStatementLine).where(
                    BankStatementLine.tenant_id == tenant_id,
                    BankStatementLine.reconciliation_id == recon_id,
                    BankStatementLine.matched_status != "MATCHED",
                )
            )
        )
        .scalars()
        .all()
    )
    runs = list(
        (
            await db.execute(
                select(PaymentRun).where(
                    PaymentRun.tenant_id == tenant_id,
                    PaymentRun.bank_account_id == recon.bank_account_id,
                    PaymentRun.status == "EXECUTED",
                )
            )
        )
        .scalars()
        .all()
    )
    used_run_ids = {
        rid
        for rid in (
            await db.execute(
                select(BankStatementLine.matched_payment_run_id).where(
                    BankStatementLine.tenant_id == tenant_id,
                    BankStatementLine.reconciliation_id == recon_id,
                    BankStatementLine.matched_payment_run_id.is_not(None),
                )
            )
        )
        .scalars()
        .all()
        if rid is not None
    }

    proposals: list[dict[str, Any]] = []
    proposed_runs: set[int] = set(used_run_ids)
    tol = abs(tolerance)

    for line in lines:
        debit = _money(line.debit_amount)
        credit = _money(line.credit_amount)
        line_amount = max(debit, credit)
        if line_amount <= 0:
            continue
        best: tuple[PaymentRun, Decimal, int] | None = None
        for run in runs:
            if run.id in proposed_runs:
                continue
            run_amount = _money(run.total_amount)
            if abs(run_amount - line_amount) > tol:
                continue
            day_gap = abs((line.transaction_date - run.run_date).days)
            if day_gap > max_day_gap:
                continue
            if best is None or day_gap < best[2] or (
                day_gap == best[2] and abs(run_amount - line_amount) < abs(best[1] - line_amount)
            ):
                best = (run, run_amount, day_gap)
        if best is None:
            continue
        run, run_amount, day_gap = best
        proposed_runs.add(run.id)
        amount_delta = abs(run_amount - line_amount)
        # Higher score when amount and date are closer.
        score = Decimal("100") - (amount_delta * Decimal("10")) - Decimal(day_gap)
        proposals.append(
            {
                "statement_line_id": line.id,
                "payment_run_id": run.id,
                "transaction_date": line.transaction_date.isoformat() if line.transaction_date else None,
                "description": line.description,
                "line_amount": str(line_amount),
                "run_amount": str(run_amount),
                "run_date": run.run_date.isoformat() if run.run_date else None,
                "day_gap": day_gap,
                "amount_delta": str(amount_delta),
                "score": str(score.quantize(Decimal("0.1"))),
            }
        )

    return {
        "found": True,
        "reconciliation_id": recon_id,
        "tolerance": str(tol),
        "max_day_gap": max_day_gap,
        "proposals": proposals,
        "remaining_unmatched": len(lines) - len(proposals),
    }

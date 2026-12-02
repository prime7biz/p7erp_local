"""P2-5 first slice: read-only buyer AR overdue scorecard (not classic sales-turnover DSO).

Uses ``outstanding_bills`` RECEIVABLE rows with ``customer_id`` set. Open amount and closed
statuses match ``ar_ap_due_service`` (amount - paid_amount; exclude PAID/SETTLED/…). Base-currency
bills only (same rule as AR/AP due totals).

Limitations (documented on the API response):
- Name-only bills (customer_id NULL) are excluded.
- Tenants on party_ledger / bill_references as their AR/AP due source are undercounted here until
  a later slice joins those sources by customer_id.
- Classic DSO = (AR / credit sales) × days is deferred; this ranks open AR aging / overdue share.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.business_date import today_local
from app.common.pagination import MAX_PAGE_SIZE
from app.models.customer import Customer
from app.models.finance import OutstandingBill
from app.models.tenant import Tenant
from app.modules.finance.statements.ar_ap_due_service import OUTSTANDING_CLOSED_STATUSES

ZERO = Decimal("0")
Q4 = Decimal("0.0001")
MAX_BILLS = 5000

SOURCE_NOTE = (
    "Source: outstanding_bills RECEIVABLE with customer_id (open = amount - paid). "
    "Base-currency bills only. Name-only bills and party_ledger / bill_references AR are not included."
)


def _q(value: Any) -> Decimal:
    return Decimal(str(value or 0)).quantize(Q4)


def _money(value: Decimal) -> str:
    return str(_q(value))


def score_band(*, overdue_pct: float | None, avg_days_outstanding: float | None) -> str:
    """Ranking label for open AR quality — not a credit bureau score and not classic DSO.

    - STRONG: overdue share ≤ 5% and weighted avg days outstanding ≤ 45
    - OK: overdue share ≤ 20%
    - AT_RISK: overdue share ≤ 40%
    - OVERDUE_HEAVY: otherwise
    - NO_OPEN_AR: no open amount
    """
    if overdue_pct is None:
        return "NO_OPEN_AR"
    ov = float(overdue_pct)
    avg = float(avg_days_outstanding or 0)
    if ov <= 5 and avg <= 45:
        return "STRONG"
    if ov <= 20:
        return "OK"
    if ov <= 40:
        return "AT_RISK"
    return "OVERDUE_HEAVY"


async def build_buyer_ar_scorecard(
    db: AsyncSession,
    tenant: Tenant,
    *,
    as_of: date | None = None,
    limit: int = MAX_PAGE_SIZE,
) -> dict[str, Any]:
    """Return buyer rows ranked by overdue risk. Read-only; tenant-scoped."""
    as_of_date = as_of or today_local(tenant)
    limit = max(1, min(int(limit), MAX_PAGE_SIZE))
    base_ccy = (getattr(tenant, "base_currency", None) or "BDT").upper()
    open_amt_expr = OutstandingBill.amount - OutstandingBill.paid_amount

    bills = list(
        (
            await db.execute(
                select(OutstandingBill).where(
                    OutstandingBill.tenant_id == tenant.id,
                    func.upper(OutstandingBill.bill_type) == "RECEIVABLE",
                    OutstandingBill.customer_id.is_not(None),
                    func.upper(OutstandingBill.status).notin_(OUTSTANDING_CLOSED_STATUSES),
                    open_amt_expr > 0,
                    func.upper(OutstandingBill.currency) == base_ccy,
                    OutstandingBill.bill_date <= as_of_date,
                ).limit(MAX_BILLS)
            )
        ).scalars().all()
    )

    buckets: dict[int, list[OutstandingBill]] = defaultdict(list)
    for bill in bills:
        cid = int(bill.customer_id) if bill.customer_id is not None else None
        if cid is None:
            continue
        buckets[cid].append(bill)

    customer_ids = list(buckets.keys())
    customers: dict[int, Customer] = {}
    if customer_ids:
        rows = list(
            (
                await db.execute(
                    select(Customer).where(
                        Customer.tenant_id == tenant.id,
                        Customer.id.in_(customer_ids),
                    )
                )
            ).scalars().all()
        )
        customers = {int(c.id): c for c in rows}

    out_rows: list[dict[str, Any]] = []
    for cid, bill_list in buckets.items():
        cust = customers.get(cid)
        if cust is None:
            # Another tenant's id must look like "not found" — skip orphan links.
            continue
        open_ar = ZERO
        overdue_ar = ZERO
        open_count = 0
        overdue_count = 0
        weighted_days = ZERO
        for bill in bill_list:
            open_amt = _q(bill.amount) - _q(bill.paid_amount)
            if open_amt <= 0:
                continue
            open_ar += open_amt
            open_count += 1
            days = max(0, (as_of_date - bill.bill_date).days)
            weighted_days += open_amt * Decimal(days)
            due = bill.due_date
            if due is not None and due < as_of_date:
                overdue_ar += open_amt
                overdue_count += 1

        if open_ar <= 0:
            continue
        overdue_pct = float((overdue_ar / open_ar * Decimal("100")).quantize(Decimal("0.01")))
        avg_days = float((weighted_days / open_ar).quantize(Decimal("0.01")))
        credit = _q(cust.credit_limit) if cust.credit_limit is not None else None
        util = None
        if credit is not None and credit > 0:
            util = float((open_ar / credit * Decimal("100")).quantize(Decimal("0.01")))

        out_rows.append(
            {
                "customer_id": cid,
                "customer_name": cust.name,
                "payment_terms": cust.payment_terms,
                "open_ar": _money(open_ar),
                "overdue_ar": _money(overdue_ar),
                "open_bill_count": open_count,
                "overdue_bill_count": overdue_count,
                "overdue_pct": overdue_pct,
                "avg_days_outstanding": avg_days,
                "credit_limit": _money(credit) if credit is not None else None,
                "credit_utilisation_pct": util,
                "score_band": score_band(overdue_pct=overdue_pct, avg_days_outstanding=avg_days),
            }
        )

    band_rank = {"OVERDUE_HEAVY": 0, "AT_RISK": 1, "OK": 2, "STRONG": 3, "NO_OPEN_AR": 4}
    out_rows.sort(
        key=lambda r: (
            band_rank.get(str(r.get("score_band")), 9),
            -float(r.get("overdue_pct") or 0),
            -float(r.get("avg_days_outstanding") or 0),
        )
    )
    truncated = len(out_rows) > limit
    return {
        "as_of_date": as_of_date.isoformat(),
        "base_currency": base_ccy,
        "source": "outstanding_bills",
        "note": SOURCE_NOTE,
        "metric_kind": "ar_overdue_scorecard",
        "classic_dso": False,
        "truncated": truncated,
        "rows": out_rows[:limit],
    }

"""Read-only period-close readiness checklist (Wave 1A).

Surfaces inventory blockers, unposted draft vouchers in the period window,
and open AR/AP bills — nothing is closed or posted here.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AccountingPeriod, OutstandingBill, Voucher
from app.services.inventory_pending import inventory_period_close_blockers


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


async def build_period_close_readiness(
    db: AsyncSession,
    *,
    tenant_id: int,
    period_id: int,
) -> dict[str, Any] | None:
    period = await db.get(AccountingPeriod, period_id)
    if period is None or period.tenant_id != tenant_id:
        return None

    inv_msgs = await inventory_period_close_blockers(db, tenant_id)
    draft_vouchers = int(
        (
            await db.execute(
                select(func.count())
                .select_from(Voucher)
                .where(
                    Voucher.tenant_id == tenant_id,
                    func.upper(Voucher.status) == "DRAFT",
                    Voucher.voucher_date >= period.start_date,
                    Voucher.voucher_date <= period.end_date,
                )
            )
        ).scalar()
        or 0
    )
    open_ar = int(
        (
            await db.execute(
                select(func.count())
                .select_from(OutstandingBill)
                .where(
                    OutstandingBill.tenant_id == tenant_id,
                    OutstandingBill.bill_type == "RECEIVABLE",
                    OutstandingBill.status == "OPEN",
                )
            )
        ).scalar()
        or 0
    )
    open_ap = int(
        (
            await db.execute(
                select(func.count())
                .select_from(OutstandingBill)
                .where(
                    OutstandingBill.tenant_id == tenant_id,
                    OutstandingBill.bill_type == "PAYABLE",
                    OutstandingBill.status == "OPEN",
                )
            )
        ).scalar()
        or 0
    )

    items: list[dict[str, Any]] = [
        {
            "code": "INVENTORY_BLOCKERS",
            "label": "Inventory documents still open",
            "status": "block" if inv_msgs else "ok",
            "count": len(inv_msgs),
            "detail": "; ".join(inv_msgs) if inv_msgs else "No inventory close blockers.",
            "blocks_close": bool(inv_msgs),
        },
        {
            "code": "DRAFT_VOUCHERS",
            "label": "Unposted draft vouchers in period",
            "status": "warn" if draft_vouchers else "ok",
            "count": draft_vouchers,
            "detail": (
                f"{draft_vouchers} DRAFT voucher(s) dated between {period.start_date} and {period.end_date}."
                if draft_vouchers
                else "No draft vouchers in this period date range."
            ),
            "blocks_close": False,
        },
        {
            "code": "OPEN_AR",
            "label": "Open receivable bills",
            "status": "warn" if open_ar else "ok",
            "count": open_ar,
            "detail": f"{open_ar} OPEN receivable bill(s) (informational)." if open_ar else "No open receivables.",
            "blocks_close": False,
        },
        {
            "code": "OPEN_AP",
            "label": "Open payable bills",
            "status": "warn" if open_ap else "ok",
            "count": open_ap,
            "detail": f"{open_ap} OPEN payable bill(s) (informational)." if open_ap else "No open payables.",
            "blocks_close": False,
        },
    ]

    hard_blocks = [i for i in items if i["blocks_close"]]
    ready = len(hard_blocks) == 0 and not period.is_closed
    summary = (
        "Period is already closed."
        if period.is_closed
        else (
            "Ready to close (inventory clear). Review warnings before closing."
            if ready
            else "Not ready: clear inventory blockers before Close Period."
        )
    )

    return {
        "generated_at": _utc_now(),
        "period_id": period.id,
        "period_name": period.period_name,
        "start_date": period.start_date.isoformat(),
        "end_date": period.end_date.isoformat(),
        "is_closed": bool(period.is_closed),
        "ready_to_close": ready,
        "summary": summary,
        "items": items,
    }

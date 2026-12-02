"""P2-4 supplier OTD + QC scorecard helpers (read-only, Decimal/int only).

OTD assumptions (documented for the UI):
- Promise date = ``purchase_orders.expected_date`` as stored today.
- Delivery date = earliest ``goods_receivings.received_date`` for a RECEIVED GRN on that PO.
- On-time when delivery date <= promise date.
- Open POs past promise with no receipt count as late; not-yet-due open POs are excluded.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.inventory import GoodsReceiving, PurchaseOrder

PO_STATUSES = ("APPROVED", "PARTIALLY_RECEIVED", "FULLY_RECEIVED", "CLOSED")
MAX_POS = 5000


async def build_vendor_otd_stats(
    db: AsyncSession,
    tenant_id: int,
    *,
    days: int = 90,
    as_of: date | None = None,
) -> dict[int, dict[str, Any]]:
    """Return ``vendor_id -> {po_count, on_time_count, late_count, otd_rate_pct}``."""
    today = as_of or date.today()
    days = max(7, min(365, int(days)))
    cutoff = today - timedelta(days=days)

    pos = list(
        (
            await db.execute(
                select(PurchaseOrder).where(
                    PurchaseOrder.tenant_id == tenant_id,
                    PurchaseOrder.vendor_id.is_not(None),
                    PurchaseOrder.expected_date.is_not(None),
                    PurchaseOrder.expected_date >= cutoff,
                    PurchaseOrder.status.in_(PO_STATUSES),
                ).limit(MAX_POS)
            )
        ).scalars().all()
    )
    if not pos:
        return {}

    po_ids = [p.id for p in pos]
    grn_rows = (
        await db.execute(
            select(
                GoodsReceiving.purchase_order_id,
                GoodsReceiving.received_date,
            ).where(
                GoodsReceiving.tenant_id == tenant_id,
                GoodsReceiving.purchase_order_id.in_(po_ids),
                GoodsReceiving.received_date.is_not(None),
                GoodsReceiving.status.in_(("RECEIVED", "POSTED", "COMPLETED", "CLOSED")),
            )
        )
    ).all()
    first_receipt: dict[int, date] = {}
    for po_id, recv in grn_rows:
        if po_id is None or recv is None:
            continue
        prev = first_receipt.get(int(po_id))
        if prev is None or recv < prev:
            first_receipt[int(po_id)] = recv

    buckets: dict[int, list[bool]] = defaultdict(list)
    for po in pos:
        vid = int(po.vendor_id) if po.vendor_id is not None else None
        promise = po.expected_date
        if vid is None or promise is None:
            continue
        delivery = first_receipt.get(po.id)
        if delivery is None:
            if promise >= today:
                continue  # not due yet
            buckets[vid].append(False)  # overdue, no receipt
            continue
        buckets[vid].append(delivery <= promise)

    out: dict[int, dict[str, Any]] = {}
    for vid, flags in buckets.items():
        if not flags:
            continue
        on_time = sum(1 for f in flags if f)
        total = len(flags)
        rate = round((on_time / total) * 100.0, 2) if total else None
        out[vid] = {
            "otd_po_count": total,
            "otd_on_time_count": on_time,
            "otd_late_count": total - on_time,
            "otd_rate_pct": rate,
        }
    return out


def score_band(*, otd_rate_pct: float | None, rejection_rate_pct: float) -> str:
    """Simple ranking label for buyers — not a credit score."""
    rej = float(rejection_rate_pct or 0)
    if otd_rate_pct is None:
        if rej > 5:
            return "QC_RISK"
        return "QC_ONLY"
    otd = float(otd_rate_pct)
    if otd < 70 or rej > 5:
        return "AT_RISK"
    if otd >= 90 and rej <= 2:
        return "STRONG"
    return "OK"


def enrich_scorecard_with_otd(
    rows: list[dict[str, Any]],
    otd_by_vendor: dict[int, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Add OTD fields onto existing QC scorecard rows (additive)."""
    enriched: list[dict[str, Any]] = []
    seen: set[int] = set()
    for row in rows:
        vid = row.get("vendor_id")
        copy = dict(row)
        if isinstance(vid, int) and vid in otd_by_vendor:
            copy.update(otd_by_vendor[vid])
            seen.add(vid)
        else:
            copy.setdefault("otd_po_count", 0)
            copy.setdefault("otd_on_time_count", 0)
            copy.setdefault("otd_late_count", 0)
            copy.setdefault("otd_rate_pct", None)
        copy["score_band"] = score_band(
            otd_rate_pct=copy.get("otd_rate_pct"),
            rejection_rate_pct=float(copy.get("rejection_rate_pct") or 0),
        )
        enriched.append(copy)

    # Vendors with OTD history but no QC inspections in the window.
    for vid, otd in otd_by_vendor.items():
        if vid in seen:
            continue
        enriched.append(
            {
                "vendor_id": vid,
                "vendor_name": None,
                "inspection_count": 0,
                "received_qty": "0",
                "rejected_qty": "0",
                "accepted_qty": "0",
                "rejection_rate_pct": 0.0,
                "alert": False,
                **otd,
                "score_band": score_band(
                    otd_rate_pct=otd.get("otd_rate_pct"),
                    rejection_rate_pct=0.0,
                ),
            }
        )
    enriched.sort(
        key=lambda r: (
            0 if r.get("score_band") == "AT_RISK" else 1 if r.get("score_band") == "QC_RISK" else 2,
            -float(r.get("rejection_rate_pct") or 0),
            float(r.get("otd_rate_pct") or 999),
        )
    )
    return enriched

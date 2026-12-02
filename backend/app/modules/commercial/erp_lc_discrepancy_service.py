"""Deterministic MSC/LC vs PI / order / shipment-doc checks (no LLM; Decimal only).

Wave 0 compared MSC to linked PIs and orders. P2-12 also compares MSC to:
- Export case amounts on those orders (shipment cases)
- Issued commercial invoice totals on those orders (sales invoices from challans)
- Packing-list carton pieces vs order qty / colour×size grid (qty and SKU gaps)

Never invents numbers. Currency mismatches are warnings; amount and qty gaps use the same 2% / 5% bands.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.commercial import (
    CommercialInvoice,
    CommercialInvoiceLine,
    ExportCase,
    MasterContract,
    ProformaInvoice,
    ProformaInvoiceOrder,
)
from app.models.logistics_packing import PackingList
from app.models.merch import Order
from app.models.order_matrix import OrderColorSizeLine
from app.models.packing_cartons import PackingListCartonLine

_PCT_WARN = Decimal("2")
_PCT_CRIT = Decimal("5")
_INV_SKIP_STATUSES = ("DRAFT", "CANCELLED", "CANCELED", "VOID")
_CASE_SKIP_STATUSES = ("DRAFT", "CANCELLED", "CANCELED")
_PL_SKIP_STATUSES = ("CANCELLED", "CANCELED")
_MAX_SKU_ALERTS = 6


def _dec(v: Any) -> Decimal | None:
    if v is None:
        return None
    try:
        return Decimal(str(v))
    except (InvalidOperation, ValueError, TypeError):
        return None


def _amount_alert(
    *,
    code: str,
    left_label: str,
    left: Decimal,
    right_label: str,
    right: Decimal,
) -> dict[str, str] | None:
    if right <= 0:
        return None
    pct = abs(left - right) / right * Decimal("100")
    if pct < _PCT_WARN:
        return None
    return {
        "severity": "critical" if pct >= _PCT_CRIT else "warning",
        "code": code,
        "message": (
            f"{left_label} ({left}) differs from {right_label} "
            f"({right}) by {pct.quantize(Decimal('0.1'))}%."
        ),
    }


def _sku_key(color: str, size: str) -> tuple[str, str]:
    return ((color or "").strip().lower(), (size or "").strip().lower())


async def _packing_qty_alerts(
    db: AsyncSession,
    *,
    tenant_id: int,
    order_ids: set[int],
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Compare packing-list carton pcs to order qty / colour×size (tenant-scoped; no invented pcs)."""
    facts: dict[str, Any] = {
        "packing_list_count": 0,
        "packing_pcs_total": None,
        "order_qty_for_packing": None,
        "packing_sku_cells_checked": 0,
    }
    alerts: list[dict[str, str]] = []
    if not order_ids:
        return facts, alerts

    lists = (
        (
            await db.execute(
                select(PackingList).where(
                    PackingList.tenant_id == tenant_id,
                    PackingList.order_id.in_(list(order_ids)),
                )
            )
        )
        .scalars()
        .all()
    )
    active_ids: list[int] = []
    for pl in lists:
        if (pl.status or "").strip().upper() in _PL_SKIP_STATUSES:
            continue
        active_ids.append(int(pl.id))
    facts["packing_list_count"] = len(active_ids)
    if not active_ids:
        return facts, alerts

    # Carton pcs: (carton_to - carton_from + 1) * pcs_per_carton, same as logistics carton_router.
    pcs_expr = (PackingListCartonLine.carton_to - PackingListCartonLine.carton_from + 1) * (
        PackingListCartonLine.pcs_per_carton
    )
    packed_rows = (
        await db.execute(
            select(
                PackingListCartonLine.color_name,
                PackingListCartonLine.size,
                func.sum(pcs_expr),
            )
            .where(
                PackingListCartonLine.tenant_id == tenant_id,
                PackingListCartonLine.packing_list_id.in_(active_ids),
            )
            .group_by(PackingListCartonLine.color_name, PackingListCartonLine.size)
        )
    ).all()
    if not packed_rows:
        # Header packing lists without carton lines — no qty to compare (do not invent).
        return facts, alerts

    packed: dict[tuple[str, str], int] = {}
    packed_total = 0
    for color, size, qty in packed_rows:
        q = int(qty or 0)
        packed[_sku_key(color, size)] = packed.get(_sku_key(color, size), 0) + q
        packed_total += q
    facts["packing_pcs_total"] = str(packed_total)

    ordered: dict[tuple[str, str], int] = {}
    for color, size, qty in (
        await db.execute(
            select(OrderColorSizeLine.color_name, OrderColorSizeLine.size, OrderColorSizeLine.quantity).where(
                OrderColorSizeLine.tenant_id == tenant_id,
                OrderColorSizeLine.order_id.in_(list(order_ids)),
            )
        )
    ).all():
        k = _sku_key(color, size)
        ordered[k] = ordered.get(k, 0) + int(qty or 0)

    if ordered:
        order_qty = sum(ordered.values())
        facts["order_qty_for_packing"] = str(order_qty)
        facts["packing_sku_cells_checked"] = len(set(ordered) | set(packed))
        if order_qty > 0:
            alert = _amount_alert(
                code="msc_packing_qty_mismatch",
                left_label="Packing-list pieces",
                left=Decimal(packed_total),
                right_label="order colour×size total",
                right=Decimal(order_qty),
            )
            if alert:
                alerts.append(alert)

        sku_alerts = 0
        for k in sorted(set(ordered) | set(packed)):
            if sku_alerts >= _MAX_SKU_ALERTS:
                break
            o_q = ordered.get(k, 0)
            p_q = packed.get(k, 0)
            color, size = k
            label = f"{color or '?'} / {size or '?'}"
            if o_q <= 0 and p_q > 0:
                alerts.append(
                    {
                        "severity": "warning",
                        "code": "msc_packing_extra_sku",
                        "message": (
                            f"Packing lists include {p_q} pcs for colour/size {label} "
                            f"that is not on the linked order grid."
                        ),
                    }
                )
                sku_alerts += 1
                continue
            if o_q <= 0:
                continue
            alert = _amount_alert(
                code="msc_packing_sku_qty_mismatch",
                left_label=f"Packed pcs ({label})",
                left=Decimal(p_q),
                right_label=f"ordered pcs ({label})",
                right=Decimal(o_q),
            )
            if alert:
                alerts.append(alert)
                sku_alerts += 1
        return facts, alerts

    # No colour×size grid: fall back to Order.quantity when present.
    order_qty = 0
    orders = (
        (
            await db.execute(
                select(Order).where(Order.tenant_id == tenant_id, Order.id.in_(list(order_ids)))
            )
        )
        .scalars()
        .all()
    )
    for o in orders:
        q = getattr(o, "quantity", None)
        if q is not None:
            order_qty += int(q)
    if order_qty > 0:
        facts["order_qty_for_packing"] = str(order_qty)
        alert = _amount_alert(
            code="msc_packing_qty_mismatch",
            left_label="Packing-list pieces",
            left=Decimal(packed_total),
            right_label="linked order quantity",
            right=Decimal(order_qty),
        )
        if alert:
            alerts.append(alert)
    return facts, alerts


async def build_master_contract_discrepancy(
    db: AsyncSession,
    *,
    tenant_id: int,
    master_contract_id: int,
) -> dict[str, Any]:
    """Compare live MasterContract amount to linked PI, order, export-case, invoice and packing qty.

    Returns structured alerts only — never invents numbers via LLM.
    """
    msc = (
        await db.execute(
            select(MasterContract).where(
                MasterContract.id == master_contract_id,
                MasterContract.tenant_id == tenant_id,
            )
        )
    ).scalar_one_or_none()
    if not msc:
        return {"found": False, "alerts": [], "facts": {}}

    msc_amount = _dec(msc.amount)
    pis = (
        (
            await db.execute(
                select(ProformaInvoice).where(
                    ProformaInvoice.tenant_id == tenant_id,
                    ProformaInvoice.master_contract_id == master_contract_id,
                )
            )
        )
        .scalars()
        .all()
    )
    pi_ids = [int(p.id) for p in pis]
    pi_total = sum((_dec(p.amount) or Decimal("0") for p in pis), Decimal("0"))
    pi_currency = next((p.currency for p in pis if p.currency), None)

    order_ids: set[int] = set()
    if pi_ids:
        links = (
            (
                await db.execute(
                    select(ProformaInvoiceOrder.order_id).where(
                        ProformaInvoiceOrder.proforma_invoice_id.in_(pi_ids)
                    )
                )
            )
            .scalars()
            .all()
        )
        order_ids = {int(oid) for oid in links if oid is not None}

    # Orders that name this MSC directly (business chain intent; column may be null on older rows).
    direct = (
        (
            await db.execute(
                select(Order.id).where(
                    Order.tenant_id == tenant_id,
                    Order.master_contract_id == master_contract_id,
                )
            )
        )
        .scalars()
        .all()
    )
    order_ids.update(int(oid) for oid in direct if oid is not None)

    order_total = Decimal("0")
    if order_ids:
        orders = (
            (
                await db.execute(
                    select(Order).where(Order.tenant_id == tenant_id, Order.id.in_(list(order_ids)))
                )
            )
            .scalars()
            .all()
        )
        for o in orders:
            # Prefer stored commercial totals when present; else skip (do not invent).
            ov = _dec(getattr(o, "total_amount", None) or getattr(o, "quoted_price", None))
            if ov is not None:
                order_total += ov

    # Shipment docs: export cases on the linked orders (amounts only when present).
    export_total = Decimal("0")
    export_count = 0
    if order_ids:
        cases = (
            (
                await db.execute(
                    select(ExportCase).where(
                        ExportCase.tenant_id == tenant_id,
                        ExportCase.order_id.in_(list(order_ids)),
                    )
                )
            )
            .scalars()
            .all()
        )
        for case in cases:
            if (case.status or "").strip().upper() in _CASE_SKIP_STATUSES:
                continue
            amt = _dec(case.amount)
            if amt is None:
                continue
            export_count += 1
            export_total += amt

    # Commercial invoices issued for those orders (line -> invoice; skip drafts/cancelled).
    invoice_total = Decimal("0")
    invoice_count = 0
    invoice_currency: str | None = None
    if order_ids:
        inv_rows = (
            await db.execute(
                select(CommercialInvoice)
                .join(
                    CommercialInvoiceLine,
                    CommercialInvoiceLine.commercial_invoice_id == CommercialInvoice.id,
                )
                .where(
                    CommercialInvoice.tenant_id == tenant_id,
                    CommercialInvoiceLine.tenant_id == tenant_id,
                    CommercialInvoiceLine.order_id.in_(list(order_ids)),
                )
                .distinct()
            )
        ).scalars().all()
        for inv in inv_rows:
            if (inv.status or "").strip().upper() in _INV_SKIP_STATUSES:
                continue
            amt = _dec(inv.total_amount)
            if amt is None:
                continue
            invoice_count += 1
            invoice_total += amt
            if invoice_currency is None and inv.currency:
                invoice_currency = inv.currency

    alerts: list[dict[str, str]] = []
    if msc_amount is not None and pi_total > 0:
        if msc.currency and pi_currency and str(msc.currency).upper() != str(pi_currency).upper():
            alerts.append(
                {
                    "severity": "warning",
                    "code": "msc_pi_currency_mismatch",
                    "message": (
                        f"MSC currency ({msc.currency}) differs from linked PI currency ({pi_currency})."
                    ),
                }
            )
        else:
            alert = _amount_alert(
                code="msc_pi_amount_mismatch",
                left_label="MSC amount",
                left=msc_amount,
                right_label="linked PI total",
                right=pi_total,
            )
            if alert:
                alerts.append(alert)

    if msc_amount is not None and order_total > 0:
        alert = _amount_alert(
            code="msc_order_amount_mismatch",
            left_label="MSC amount",
            left=msc_amount,
            right_label="linked order total",
            right=order_total,
        )
        if alert:
            alerts.append(alert)

    if msc_amount is not None and export_total > 0:
        alert = _amount_alert(
            code="msc_export_case_amount_mismatch",
            left_label="MSC amount",
            left=msc_amount,
            right_label="linked export-case total",
            right=export_total,
        )
        if alert:
            alerts.append(alert)

    if msc_amount is not None and invoice_total > 0:
        if (
            msc.currency
            and invoice_currency
            and str(msc.currency).upper() != str(invoice_currency).upper()
        ):
            alerts.append(
                {
                    "severity": "warning",
                    "code": "msc_invoice_currency_mismatch",
                    "message": (
                        f"MSC currency ({msc.currency}) differs from commercial invoice currency "
                        f"({invoice_currency})."
                    ),
                }
            )
        else:
            alert = _amount_alert(
                code="msc_invoice_amount_mismatch",
                left_label="MSC amount",
                left=msc_amount,
                right_label="linked commercial-invoice total",
                right=invoice_total,
            )
            if alert:
                alerts.append(alert)

    packing_facts, packing_alerts = await _packing_qty_alerts(db, tenant_id=tenant_id, order_ids=order_ids)
    alerts.extend(packing_alerts)

    return {
        "found": True,
        "facts": {
            "master_contract_id": msc.id,
            "reference": msc.reference,
            "lc_number": msc.lc_number,
            "msc_amount": str(msc_amount) if msc_amount is not None else None,
            "msc_currency": msc.currency,
            "pi_count": len(pis),
            "pi_total": str(pi_total),
            "order_count": len(order_ids),
            "order_total": str(order_total) if order_total > 0 else None,
            "export_case_count": export_count,
            "export_case_total": str(export_total) if export_total > 0 else None,
            "invoice_count": invoice_count,
            "invoice_total": str(invoice_total) if invoice_total > 0 else None,
            **packing_facts,
        },
        "alerts": alerts,
    }

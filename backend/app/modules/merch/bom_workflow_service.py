"""BOM workflow transitions for order-driven BOMs."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.workflow import BOM_TRANSITIONS, validate_transition
from app.models import Bom, BomItem
from app.modules.merch.bom_line_sync import apply_calculations_to_line

FROZEN_IMMUTABLE_CODE = "BOM_FROZEN_IMMUTABLE"


def assert_bom_editable_for_lines(bom: Bom, *, allow_approved_price_only: bool = False) -> str:
    """Return upper-cased status or raise when frozen (terminal) / invalid for edits.

    FROZEN is terminal: no line/price edits. APPROVED may allow price-only when
    ``allow_approved_price_only`` is True (caller still enforces override permission).
    """
    st = (bom.status or "").upper()
    if st == "FROZEN":
        raise HTTPException(
            status_code=409,
            detail={
                "code": FROZEN_IMMUTABLE_CODE,
                "message": "Frozen BOM cannot be edited. Create a revision from the frozen BOM instead.",
            },
        )
    if st == "DRAFT":
        return st
    if st == "APPROVED" and allow_approved_price_only:
        return st
    if st in {"APPROVED", "SUBMITTED", "REJECTED"}:
        raise HTTPException(status_code=400, detail=f"BOM status {st} does not allow this edit")
    raise HTTPException(status_code=400, detail="BOM status does not allow line edits")


async def submit_bom(db: AsyncSession, bom: Bom, user_id: int) -> None:
    bom.status = validate_transition(
        BOM_TRANSITIONS,
        bom.status,
        "SUBMITTED",
        fallback="DRAFT",
        entity_label="bom",
    )
    bom.submitted_at = datetime.utcnow()
    bom.submitted_by = user_id


async def approve_bom(db: AsyncSession, bom: Bom, user_id: int) -> None:
    bom.status = validate_transition(
        BOM_TRANSITIONS,
        bom.status,
        "APPROVED",
        fallback="DRAFT",
        entity_label="bom",
    )
    bom.approved_at = datetime.utcnow()
    bom.approved_by = user_id
    if bom.order_qty_snapshot is not None:
        bom.order_qty_at_approval = bom.order_qty_snapshot
    # Recalc lines at approval qty snapshot
    oq = bom.order_qty_at_approval or bom.order_qty_snapshot or 0
    if oq:
        res = await db.execute(select(BomItem).where(BomItem.bom_id == bom.id, BomItem.tenant_id == bom.tenant_id))
        for line in res.scalars().all():
            apply_calculations_to_line(line, int(oq))


async def reject_bom(db: AsyncSession, bom: Bom, user_id: int, comment: str) -> None:
    bom.status = validate_transition(
        BOM_TRANSITIONS,
        bom.status,
        "REJECTED",
        fallback="DRAFT",
        entity_label="bom",
    )
    bom.rejected_at = datetime.utcnow()
    bom.rejected_by = user_id
    bom.rejection_comment = (comment or "").strip() or None
    bom.submitted_at = None
    bom.submitted_by = None
    # Immediately return to DRAFT for editing (per product spec)
    bom.status = validate_transition(
        BOM_TRANSITIONS,
        "REJECTED",
        "DRAFT",
        fallback="DRAFT",
        entity_label="bom",
    )


async def freeze_bom(db: AsyncSession, bom: Bom, user_id: int) -> None:
    bom.status = validate_transition(
        BOM_TRANSITIONS,
        bom.status,
        "FROZEN",
        fallback="APPROVED",
        entity_label="bom",
    )
    bom.frozen_at = datetime.utcnow()
    bom.frozen_by = user_id


async def revise_from_frozen(
    db: AsyncSession,
    *,
    frozen: Bom,
    user_id: int,
) -> Bom:
    """Deactivate a FROZEN active BOM and create a new DRAFT revision (bumped version_no).

    Preserves the unique active-per-order index by flipping ``is_active`` on the source
    before inserting the new active row.
    """
    st = (frozen.status or "").upper()
    if st != "FROZEN":
        raise HTTPException(status_code=400, detail="Only a FROZEN BOM can be revised this way")
    if not frozen.is_active:
        raise HTTPException(status_code=400, detail="Only the active frozen BOM can be revised")
    if frozen.order_id is None:
        raise HTTPException(status_code=400, detail="Not an order-driven BOM")

    lines = (
        await db.execute(
            select(BomItem).where(BomItem.bom_id == frozen.id, BomItem.tenant_id == frozen.tenant_id)
        )
    ).scalars().all()

    frozen.is_active = False
    await db.flush()

    new_bom = Bom(
        tenant_id=frozen.tenant_id,
        style_id=frozen.style_id,
        order_id=frozen.order_id,
        quotation_id=frozen.quotation_id,
        is_active=True,
        is_legacy=False,
        revision_of_bom_id=frozen.id,
        order_code_snapshot=frozen.order_code_snapshot,
        quotation_code_snapshot=frozen.quotation_code_snapshot,
        order_qty_snapshot=frozen.order_qty_snapshot,
        order_qty_at_approval=None,
        currency_snapshot=frozen.currency_snapshot,
        version_no=int(frozen.version_no or 1) + 1,
        status="DRAFT",
        notes=frozen.notes,
        bom_code=None,
        customer_id=frozen.customer_id,
        delivery_date_snapshot=frozen.delivery_date_snapshot,
    )
    db.add(new_bom)
    await db.flush()

    for src in lines:
        db.add(
            BomItem(
                tenant_id=frozen.tenant_id,
                bom_id=new_bom.id,
                item_id=src.item_id,
                quotation_line_id=src.quotation_line_id,
                category=src.category,
                item_code=src.item_code,
                description=src.description,
                item_code_snapshot=src.item_code_snapshot,
                description_snapshot=src.description_snapshot,
                material_type=src.material_type,
                uom=src.uom,
                base_consumption=src.base_consumption
                if isinstance(src.base_consumption, Decimal)
                else Decimal(str(src.base_consumption or 0)),
                wastage_pct=src.wastage_pct,
                quoted_consumption_per_unit=src.quoted_consumption_per_unit,
                quoted_unit_price=src.quoted_unit_price,
                quoted_currency=src.quoted_currency,
                quoted_total_cost=src.quoted_total_cost,
                bom_net_consumption_per_unit=src.bom_net_consumption_per_unit,
                process_loss_pct=src.process_loss_pct,
                bom_gross_consumption_per_unit=src.bom_gross_consumption_per_unit,
                order_qty_snapshot=src.order_qty_snapshot,
                required_net_qty=src.required_net_qty,
                wastage_qty=src.wastage_qty,
                process_loss_qty=src.process_loss_qty,
                required_gross_qty=src.required_gross_qty,
                vendor_suggested_price=src.vendor_suggested_price,
                bom_expected_unit_price=src.bom_expected_unit_price,
                bom_expected_total_cost=src.bom_expected_total_cost,
                consumption_variance_pct=src.consumption_variance_pct,
                price_variance_pct=src.price_variance_pct,
                total_cost_variance=src.total_cost_variance,
                preferred_vendor_id=src.preferred_vendor_id,
                remarks=src.remarks,
                sort_order=src.sort_order,
            )
        )
    await db.flush()
    # user_id reserved for future audit columns on revise; freeze/approve already store actors.
    _ = user_id
    return new_bom

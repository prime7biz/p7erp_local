"""Create DRAFT inquiries for AI L4 adapter (no posting / no status advance)."""

from __future__ import annotations

from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.codegen import next_tenant_code
from app.common.db_errors import flush_handling_duplicate_document_code
from app.common.document_history import record_doc_event
from app.common.ownership import ensure_owned
from app.models import Customer, GarmentStyle, Tenant, User
from app.models.merch import Inquiry, InquiryItem
from app.modules.audit.service import log_action_best_effort


async def create_inquiry_draft(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    customer_id: int,
    style_id: int,
    notes: str | None = None,
    items: list[dict] | None = None,
    quantity: int | None = None,
    style_ref: str | None = None,
) -> Inquiry:
    """Insert one DRAFT inquiry owned by ``tenant``. Raises HTTPException via ensure_owned."""
    if user.tenant_id != tenant.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant mismatch")

    await ensure_owned(db, Customer, customer_id, tenant.id, "Customer", status_code=404)
    await ensure_owned(db, GarmentStyle, style_id, tenant.id, "Style", status_code=404)

    qty = quantity
    line_items = list(items or [])
    if qty is None and line_items:
        total = 0
        for it in line_items:
            try:
                total += int(Decimal(str(it.get("qty") or it.get("quantity") or 0)))
            except Exception:  # noqa: BLE001
                continue
        qty = total or None

    code = await next_tenant_code(
        db,
        model=Inquiry,
        tenant_id=tenant.id,
        prefix="INQ-",
        width=4,
    )
    inquiry = Inquiry(
        tenant_id=tenant.id,
        customer_id=int(customer_id),
        inquiry_code=code,
        style_ref=(style_ref or None),
        style_id=int(style_id),
        quantity=qty,
        status="DRAFT",
        notes=(notes or None),
    )
    db.add(inquiry)
    await flush_handling_duplicate_document_code(db)

    for idx, it in enumerate(line_items):
        name = str(it.get("sku") or it.get("item_name") or it.get("description") or "").strip() or None
        desc = str(it.get("description") or "").strip() or None
        try:
            line_qty = int(Decimal(str(it.get("qty") or it.get("quantity") or 0))) or None
        except Exception:  # noqa: BLE001
            line_qty = None
        if name is None and desc is None and line_qty is None:
            continue
        db.add(
            InquiryItem(
                tenant_id=tenant.id,
                inquiry_id=inquiry.id,
                item_name=(name[:255] if name else None),
                description=desc,
                quantity=line_qty,
                sort_order=idx + 1,
            )
        )
    await db.flush()

    await log_action_best_effort(
        db,
        tenant_id=tenant.id,
        action="INQUIRY_CREATED",
        user_id=user.id,
        resource=f"inquiry:{inquiry.id}",
        details=f"Created inquiry {inquiry.inquiry_code} (AI L4 draft)",
    )
    await record_doc_event(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        doc_type="inquiry",
        doc_id=inquiry.id,
        event="created",
        summary=f"Created inquiry {inquiry.inquiry_code}",
        to_status="DRAFT",
    )
    await db.refresh(inquiry)
    return inquiry

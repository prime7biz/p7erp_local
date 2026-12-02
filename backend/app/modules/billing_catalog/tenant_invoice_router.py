"""Tenant-scoped subscription invoice PDF (receipt). Not a commercial export document."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.auth import get_current_user
from app.common.authz import ensure_user_is_tenant_admin
from app.common.tenant import require_tenant
from app.config import get_settings
from app.database import get_db
from app.models import BillingInvoice, BillingPayment, PlatformPlan, Tenant, User
from app.modules.audit.service import log_action
from app.modules.billing_catalog.service import is_commercial_freemium_enabled
from app.modules.merch.doc_pdf import render_sectioned_doc_pdf

router = APIRouter(tags=["settings-billing-invoices"])


def _status_label(invoice: BillingInvoice, payment: BillingPayment | None) -> str:
    if invoice.status == "paid" or (payment is not None and payment.status == "completed"):
        return "Paid"
    if invoice.status == "void" or (payment is not None and payment.status == "rejected"):
        return "Rejected / Void"
    return "Pending Verification"


def build_invoice_pdf(
    *,
    tenant: Tenant,
    invoice: BillingInvoice,
    payment: BillingPayment | None,
    plan_name: str | None,
) -> bytes:
    s = get_settings()
    seller = [
        ("Seller", s.billing_seller_legal_name),
        ("Address", s.billing_seller_address),
        ("VAT / BIN", s.billing_seller_vat_bin),
    ]
    invoice_lines = [
        ("Invoice number", invoice.invoice_number),
        ("Issue date", invoice.created_at.date().isoformat() if invoice.created_at else None),
        ("Due date", invoice.due_date.isoformat() if invoice.due_date else None),
        ("Period", f"{invoice.period_start or '-'} to {invoice.period_end or '-'}"),
        ("Plan", plan_name),
        ("Billing cycle", invoice.billing_cycle),
        ("Amount", f"{invoice.total} {invoice.currency}"),
        ("Payment reference", payment.reference if payment else None),
        ("Status", _status_label(invoice, payment)),
    ]
    customer = [
        ("Company", tenant.name),
        ("Country", invoice.billing_country_code or tenant.country_code),
    ]
    note = [("Note", s.billing_pdf_footer_note)]
    return render_sectioned_doc_pdf(
        tenant=tenant,
        title="Subscription Invoice / Receipt",
        sections=[("Invoice", invoice_lines), ("Billed to", customer), ("Seller", seller), ("Notice", note)],
    )


@router.get("/billing/invoices")
async def list_billing_invoices(
    tenant: Annotated[Tenant, Depends(require_tenant)],
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """List this tenant's subscription invoices (freemium / upgrade bills)."""
    if user.tenant_id != tenant.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant mismatch")
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    rows = (
        await db.execute(
            select(BillingInvoice)
            .where(BillingInvoice.tenant_id == tenant.id)
            .order_by(BillingInvoice.id.desc())
            .limit(100)
        )
    ).scalars().all()
    return {
        "items": [
            {
                "id": inv.id,
                "invoice_number": inv.invoice_number,
                "status": inv.status,
                "currency": inv.currency,
                "amount": str(inv.total),
                "total": str(inv.total),
                "billing_cycle": inv.billing_cycle,
                "created_at": inv.created_at.isoformat() if inv.created_at else None,
                "issued_at": inv.created_at.isoformat() if inv.created_at else None,
            }
            for inv in rows
        ]
    }


@router.get("/billing/invoices/{invoice_id}/pdf")
async def download_invoice_pdf(
    invoice_id: int,
    tenant: Annotated[Tenant, Depends(require_tenant)],
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    if user.tenant_id != tenant.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant mismatch")
    await ensure_user_is_tenant_admin(db, user, tenant.id)

    invoice = (
        await db.execute(
            select(BillingInvoice).where(BillingInvoice.id == invoice_id, BillingInvoice.tenant_id == tenant.id)
        )
    ).scalar_one_or_none()
    # Another tenant's invoice looks exactly like "not found".
    if invoice is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found")
    # Freemium path only: flag on, or the invoice came from a plan upgrade request.
    if not (is_commercial_freemium_enabled(tenant.feature_flags) or invoice.target_plan_id is not None):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found")

    payment = (
        await db.execute(
            select(BillingPayment)
            .where(BillingPayment.invoice_id == invoice.id, BillingPayment.tenant_id == tenant.id)
            .order_by(BillingPayment.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    plan_name = None
    if invoice.target_plan_id is not None:
        plan = await db.get(PlatformPlan, invoice.target_plan_id)
        plan_name = plan.name if plan else None
    pdf = build_invoice_pdf(tenant=tenant, invoice=invoice, payment=payment, plan_name=plan_name)
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="BILLING_INVOICE_PDF_DOWNLOADED",
        resource="billing_invoice",
        details=f"invoice:{invoice.id}",
    )
    await db.commit()
    safe_name = "".join(ch for ch in invoice.invoice_number if ch.isalnum() or ch in "-_") or "invoice"
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}.pdf"', "Cache-Control": "private, no-store"},
    )

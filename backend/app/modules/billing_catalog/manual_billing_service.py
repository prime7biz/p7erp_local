"""Manual BDT/USD payment request lifecycle (create / approve / reject)."""

from __future__ import annotations

import logging
import secrets
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import safe_async_session_rollback
from app.models import (
    BillingInvoice,
    BillingPayment,
    PlatformPlan,
    PlatformPlanVersion,
    Tenant,
    TenantSubscription,
)
from app.modules.audit.service import log_action_best_effort
from app.modules.billing_catalog.reference_normalize import normalize_payment_reference
from app.modules.billing_catalog.service import apply_plan_entitlements, get_published_version

logger = logging.getLogger(__name__)

OPEN_INVOICE_STATUSES = frozenset({"draft", "sent", "pending"})
OPEN_PAYMENT_STATUSES = frozenset({"pending"})


def _utc_now() -> datetime:
    return datetime.utcnow()


def _period_for_cycle(cycle: str, *, start: date | None = None) -> tuple[date, date]:
    start = start or date.today()
    if (cycle or "monthly").lower() == "yearly":
        try:
            end = start.replace(year=start.year + 1) - timedelta(days=1)
        except ValueError:
            end = start + timedelta(days=364)
        return start, end
    # monthly
    month = start.month + 1
    year = start.year
    if month > 12:
        month = 1
        year += 1
    try:
        end = date(year, month, start.day) - timedelta(days=1)
    except ValueError:
        end = start + timedelta(days=29)
    return start, end


def _amount_from_version(version: PlatformPlanVersion, currency: str, cycle: str) -> Decimal:
    cycle_l = (cycle or "monthly").lower()
    cur = currency.upper()
    if cur == "BDT":
        raw = version.price_yearly_bdt if cycle_l == "yearly" else version.price_monthly_bdt
    else:
        raw = version.price_yearly_usd if cycle_l == "yearly" else version.price_monthly_usd
    if raw is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Selected plan has no published price for this currency and billing cycle",
        )
    return Decimal(str(raw))


def _receiving_account_for_currency(currency: str) -> str:
    settings = get_settings()
    if currency.upper() == "BDT":
        return (settings.manual_payment_account_bdt or "bd-bank-main").strip()
    return (settings.manual_payment_account_usd or "usd-wire-main").strip()


def _billing_currency_for_country(country_code: str) -> str:
    return "BDT" if (country_code or "").upper() == "BD" else "USD"


async def _next_invoice_number(db: AsyncSession) -> str:
    token = secrets.token_hex(4).upper()
    return f"INV-{datetime.utcnow().strftime('%Y%m%d')}-{token}"


async def create_manual_payment_request(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user_id: int,
    target_plan: PlatformPlan,
    billing_cycle: str = "monthly",
    reference: str,
    request_id: str | None = None,
    notes: str | None = None,
) -> tuple[BillingInvoice, BillingPayment]:
    """Create a pending invoice + payment. Never activates the plan."""
    cycle = (billing_cycle or "monthly").lower().strip()
    if cycle not in {"monthly", "yearly"}:
        raise HTTPException(status_code=400, detail="billing_cycle must be monthly or yearly")

    ref_norm = normalize_payment_reference(reference)
    if not ref_norm:
        raise HTTPException(status_code=400, detail="Payment reference is required")

    version = await get_published_version(db, target_plan)
    if version is None or version.status != "published":
        raise HTTPException(status_code=400, detail="Plan has no published version")

    # Lock tenant + subscription.
    locked_tenant = (
        await db.execute(select(Tenant).where(Tenant.id == tenant.id).with_for_update())
    ).scalar_one()
    sub = (
        await db.execute(
            select(TenantSubscription)
            .where(TenantSubscription.tenant_id == locked_tenant.id)
            .with_for_update()
        )
    ).scalar_one_or_none()

    country = (locked_tenant.country_code or "BD").upper()[:2]
    currency = _billing_currency_for_country(country)
    if sub and sub.billing_country_code and sub.billing_currency:
        country = sub.billing_country_code.upper()
        currency = sub.billing_currency.upper()
    elif sub:
        if not sub.billing_country_code:
            sub.billing_country_code = country
        if not sub.billing_currency:
            sub.billing_currency = currency
    else:
        # No subscription yet: attach Free (or cheapest public) so pending paid
        # request does not expose paid seat limits before admin approve.
        from app.modules.billing_catalog.constants import PLAN_CODE_FREE
        from app.modules.billing_catalog.service import get_plan_by_code as _get_plan

        free_plan = await _get_plan(db, PLAN_CODE_FREE)
        hold_plan = free_plan or target_plan
        hold_version = await get_published_version(db, hold_plan) if free_plan else version
        sub = TenantSubscription(
            tenant_id=locked_tenant.id,
            plan_id=hold_plan.id,
            plan_version_id=hold_version.id if hold_version else None,
            provider="manual",
            status="pending",
            billing_cycle=cycle,
            billing_country_code=country,
            billing_currency=currency,
            auto_renew=False,
        )
        db.add(sub)
        await db.flush()

    # Idempotent replay by request_id (before open-payment gate).
    if request_id:
        existing = (
            await db.execute(
                select(BillingPayment).where(
                    BillingPayment.tenant_id == locked_tenant.id,
                    BillingPayment.request_id == request_id,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            inv = await db.get(BillingInvoice, existing.invoice_id)
            if inv is None:
                raise HTTPException(status_code=500, detail="Payment request is incomplete")
            return inv, existing

    # One open request per tenant.
    open_pay = (
        await db.execute(
            select(BillingPayment)
            .where(
                BillingPayment.tenant_id == locked_tenant.id,
                BillingPayment.status.in_(list(OPEN_PAYMENT_STATUSES)),
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if open_pay is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A payment request is already pending verification",
        )

    amount = _amount_from_version(version, currency, cycle)
    if amount <= 0:
        raise HTTPException(status_code=400, detail="Manual payment is only for paid plans")

    receiving_account_id = _receiving_account_for_currency(currency)
    period_start, period_end = _period_for_cycle(cycle)

    invoice = BillingInvoice(
        tenant_id=locked_tenant.id,
        subscription_id=sub.id,
        invoice_number=await _next_invoice_number(db),
        period_start=period_start,
        period_end=period_end,
        subtotal=amount,
        tax=Decimal("0"),
        total=amount,
        currency=currency,
        status="pending",
        due_date=period_start + timedelta(days=7),
        line_items=[
            {
                "plan_code": target_plan.code,
                "plan_version_id": version.id,
                "billing_cycle": cycle,
                "amount": str(amount),
            }
        ],
        notes=notes,
        target_plan_id=target_plan.id,
        target_plan_version_id=version.id,
        requested_by_user_id=user_id,
        billing_cycle=cycle,
        billing_country_code=country,
        billing_currency=currency,
    )
    db.add(invoice)
    await db.flush()

    payment = BillingPayment(
        invoice_id=invoice.id,
        tenant_id=locked_tenant.id,
        amount=amount,
        method="bank_transfer",
        reference=reference.strip(),
        reference_normalized=ref_norm,
        receiving_account_id=receiving_account_id,
        notes=notes,
        status="pending",
        request_id=request_id,
    )
    db.add(payment)
    try:
        await db.flush()
    except IntegrityError:
        await safe_async_session_rollback(db)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This payment reference cannot be used. Choose another reference.",
        ) from None

    await log_action_best_effort(
        db,
        tenant_id=locked_tenant.id,
        user_id=user_id,
        action="UPGRADE_PAYMENT_REQUESTED",
        resource="billing_payment",
        details=f"payment_id={payment.id};plan={target_plan.code};cycle={cycle}",
    )
    return invoice, payment


async def approve_manual_payment(
    db: AsyncSession,
    *,
    payment_id: int,
    admin_id: int,
) -> BillingPayment:
    payment = (
        await db.execute(
            select(BillingPayment).where(BillingPayment.id == payment_id).with_for_update()
        )
    ).scalar_one_or_none()
    if payment is None:
        raise HTTPException(status_code=404, detail="Payment not found")
    if payment.status == "completed":
        return payment
    if payment.status != "pending":
        raise HTTPException(status_code=409, detail="Payment is not pending")

    invoice = (
        await db.execute(
            select(BillingInvoice).where(BillingInvoice.id == payment.invoice_id).with_for_update()
        )
    ).scalar_one_or_none()
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found")

    sub = (
        await db.execute(
            select(TenantSubscription)
            .where(TenantSubscription.tenant_id == payment.tenant_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    tenant = (
        await db.execute(select(Tenant).where(Tenant.id == payment.tenant_id).with_for_update())
    ).scalar_one_or_none()
    if tenant is None or sub is None:
        raise HTTPException(status_code=404, detail="Tenant subscription not found")

    plan_id = invoice.target_plan_id or sub.plan_id
    version_id = invoice.target_plan_version_id or sub.plan_version_id
    plan = await db.get(PlatformPlan, plan_id) if plan_id else None
    version = await db.get(PlatformPlanVersion, version_id) if version_id else None
    if plan is None:
        raise HTTPException(status_code=400, detail="Target plan missing")
    if version is None:
        version = await get_published_version(db, plan)
    if version is None:
        raise HTTPException(status_code=400, detail="Target plan version missing")

    cycle = invoice.billing_cycle or sub.billing_cycle or "monthly"
    period_start, period_end = _period_for_cycle(cycle)

    now = _utc_now()
    payment.status = "completed"
    payment.paid_at = now
    payment.reviewed_by_admin_id = admin_id
    payment.reviewed_at = now

    invoice.status = "paid"
    invoice.paid_at = now
    invoice.period_start = period_start
    invoice.period_end = period_end

    sub.plan_id = plan.id
    sub.plan_version_id = version.id
    sub.status = "active"
    from app.modules.billing_catalog.past_due_service import clear_past_due_state

    clear_past_due_state(sub)  # a verified payment lifts any past_due freeze
    sub.provider = "manual"
    sub.billing_cycle = cycle
    sub.current_period_start = datetime.combine(period_start, datetime.min.time())
    sub.current_period_end = datetime.combine(period_end, datetime.min.time())
    if not sub.billing_country_code:
        sub.billing_country_code = invoice.billing_country_code
    if not sub.billing_currency:
        sub.billing_currency = invoice.billing_currency or invoice.currency

    apply_plan_entitlements(tenant, plan, version)
    await db.flush()

    await log_action_best_effort(
        db,
        tenant_id=tenant.id,
        user_id=None,
        action="SUBSCRIPTION_ACTIVATED",
        resource="tenant_subscription",
        details=f"payment_id={payment.id};plan={plan.code};admin_id={admin_id}",
    )
    return payment


async def reject_manual_payment(
    db: AsyncSession,
    *,
    payment_id: int,
    admin_id: int,
    reason: str | None = None,
) -> BillingPayment:
    payment = (
        await db.execute(
            select(BillingPayment).where(BillingPayment.id == payment_id).with_for_update()
        )
    ).scalar_one_or_none()
    if payment is None:
        raise HTTPException(status_code=404, detail="Payment not found")
    if payment.status == "rejected":
        return payment
    if payment.status != "pending":
        raise HTTPException(status_code=409, detail="Payment is not pending")

    invoice = (
        await db.execute(
            select(BillingInvoice).where(BillingInvoice.id == payment.invoice_id).with_for_update()
        )
    ).scalar_one_or_none()

    now = _utc_now()
    payment.status = "rejected"
    payment.reviewed_by_admin_id = admin_id
    payment.reviewed_at = now
    payment.rejection_reason = (reason or "").strip() or None

    if invoice is not None and invoice.status in OPEN_INVOICE_STATUSES:
        invoice.status = "void"

    await db.flush()
    return payment


def payment_instructions_payload(*, currency: str) -> dict[str, Any]:
    settings = get_settings()
    return {
        "currency": currency.upper(),
        "receiving_account_id": _receiving_account_for_currency(currency),
        "instructions": settings.manual_payment_instructions,
    }

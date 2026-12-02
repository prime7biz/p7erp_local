"""Platform admin: plans, subscriptions, invoices, payments, revenue."""

from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import Numeric, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.business_date import today_local
from app.database import get_db
from app.models import (
    BillingInvoice,
    BillingPayment,
    PlatformPlan,
    PlatformPlanVersion,
    Tenant,
    TenantSubscription,
)
from app.modules.admin.auth import AdminContext, log_admin_action, super_or_billing, super_only
from app.modules.billing_catalog.constants import FREEMIUM_PLAN_CODES

router = APIRouter(prefix="/billing", tags=["platform-admin-billing"])


@router.get("/plans")
async def list_plans(
    db: AsyncSession = Depends(get_db),
    ctx: AdminContext = Depends(super_or_billing),
):
    r = await db.execute(select(PlatformPlan).order_by(PlatformPlan.sort_order, PlatformPlan.id))
    rows = r.scalars().all()
    return {
        "items": [
            {
                "id": p.id,
                "name": p.name,
                "code": p.code,
                "max_users": p.max_users,
                "max_storage_gb": p.max_storage_gb,
                "max_ai_tokens_monthly": p.max_ai_tokens_monthly,
                "features_included": p.features_included,
                "support_level": p.support_level,
                "optional_addons": p.optional_addons,
                "overage_rules": p.overage_rules,
                "price_monthly_usd": float(p.price_monthly_usd),
                "price_yearly_usd": float(p.price_yearly_usd),
                "is_active": p.is_active,
                "sort_order": p.sort_order,
                "lemonsqueezy_variant_id_monthly": p.lemonsqueezy_variant_id_monthly,
                "lemonsqueezy_variant_id_yearly": p.lemonsqueezy_variant_id_yearly,
            }
            for p in rows
        ]
    }


@router.post("/plans")
async def create_plan(
    body: dict,
    db: AsyncSession = Depends(get_db),
    ctx: AdminContext = Depends(super_only),
):
    p = PlatformPlan(
        name=str(body.get("name") or "Plan"),
        code=str(body.get("code") or "plan"),
        max_users=int(body.get("max_users") or 0),
        max_storage_gb=int(body.get("max_storage_gb") or 0),
        max_ai_tokens_monthly=int(body.get("max_ai_tokens_monthly") or 0),
        features_included=body.get("features_included"),
        support_level=str(body.get("support_level") or "standard"),
        optional_addons=body.get("optional_addons"),
        overage_rules=body.get("overage_rules"),
        price_monthly_usd=Decimal(str(body.get("price_monthly_usd") or 0)),
        price_yearly_usd=Decimal(str(body.get("price_yearly_usd") or 0)),
        is_active=bool(body.get("is_active", True)),
        sort_order=int(body.get("sort_order") or 0),
    )
    db.add(p)
    await db.commit()
    return {"id": p.id}


@router.patch("/plans/{pid}")
async def patch_plan(
    pid: int,
    body: dict,
    db: AsyncSession = Depends(get_db),
    ctx: AdminContext = Depends(super_only),
):
    p = await db.get(PlatformPlan, pid)
    if not p:
        raise HTTPException(404)
    if p.code in FREEMIUM_PLAN_CODES and "code" in body and str(body["code"]) != p.code:
        raise HTTPException(400, detail="Freemium plan codes cannot be renamed; publish a new version instead")
    # Public catalog pricing edits for freemium plans go through draft/publish versions.
    if p.code in FREEMIUM_PLAN_CODES:
        for locked in (
            "price_monthly_usd",
            "price_yearly_usd",
            "price_monthly_bdt",
            "price_yearly_bdt",
            "max_users",
            "features_included",
        ):
            if locked in body:
                raise HTTPException(
                    400,
                    detail=f"Edit {locked} via plan versions (draft/publish), not direct plan PATCH",
                )
    for k in (
        "name",
        "code",
        "is_active",
        "sort_order",
        "features_included",
        "optional_addons",
        "overage_rules",
        "lemonsqueezy_variant_id_monthly",
        "lemonsqueezy_variant_id_yearly",
    ):
        if k in body:
            setattr(p, k, body[k])
    if "support_level" in body:
        p.support_level = str(body["support_level"])
    if "max_users" in body:
        p.max_users = int(body["max_users"])
    if "max_storage_gb" in body:
        p.max_storage_gb = int(body["max_storage_gb"])
    if "max_ai_tokens_monthly" in body:
        p.max_ai_tokens_monthly = int(body["max_ai_tokens_monthly"])
    if "price_monthly_usd" in body:
        p.price_monthly_usd = Decimal(str(body["price_monthly_usd"]))
    if "price_yearly_usd" in body:
        p.price_yearly_usd = Decimal(str(body["price_yearly_usd"]))
    await db.commit()
    return {"ok": True}


@router.get("/subscriptions")
async def list_subscriptions(
    db: AsyncSession = Depends(get_db),
    ctx: AdminContext = Depends(super_or_billing),
    status: str | None = None,
    tenant_id: int | None = None,
):
    q = select(TenantSubscription)
    if status:
        q = q.where(TenantSubscription.status == status)
    if tenant_id is not None:
        q = q.where(TenantSubscription.tenant_id == tenant_id)
    r = await db.execute(q.order_by(TenantSubscription.id.desc()).limit(500))
    rows = r.scalars().all()
    return {
        "items": [
            {
                "id": s.id,
                "tenant_id": s.tenant_id,
                "plan_id": s.plan_id,
                "status": s.status,
                "billing_cycle": s.billing_cycle,
            }
            for s in rows
        ]
    }


@router.put("/tenants/{tid}/subscription")
async def put_subscription(
    tid: int,
    body: dict,
    db: AsyncSession = Depends(get_db),
    ctx: AdminContext = Depends(super_only),
):
    from app.models import PlatformPlan, Tenant
    from app.modules.billing_catalog.service import apply_plan_entitlements, get_published_version

    plan_id = int(body.get("plan_id") or 0)
    if not plan_id:
        raise HTTPException(400, "plan_id required")
    plan = await db.get(PlatformPlan, plan_id)
    if plan is None:
        raise HTTPException(404, "Plan not found")
    version = await get_published_version(db, plan)
    tenant = await db.get(Tenant, tid)
    if tenant is None:
        raise HTTPException(404, "Tenant not found")
    sub = (await db.execute(select(TenantSubscription).where(TenantSubscription.tenant_id == tid))).scalar_one_or_none()
    if not sub:
        sub = TenantSubscription(
            tenant_id=tid,
            plan_id=plan_id,
            plan_version_id=version.id if version else None,
            status=str(body.get("status") or "active"),
        )
        db.add(sub)
    else:
        # Immutable domicile: reject client attempts to change once set.
        if sub.billing_country_code and body.get("billing_country_code") not in (None, "", sub.billing_country_code):
            raise HTTPException(409, "Billing country is fixed; use the Super Admin domicile override route")
        if sub.billing_currency and body.get("billing_currency") not in (None, "", sub.billing_currency):
            raise HTTPException(409, "Billing currency is fixed; use the Super Admin domicile override route")
        sub.plan_id = plan_id
        sub.plan_version_id = version.id if version else None
        if "status" in body:
            sub.status = str(body["status"])
    apply_plan_entitlements(tenant, plan, version)
    await log_admin_action(db, admin_id=ctx.admin.id, action="SUBSCRIPTION_UPDATE", target_tenant_id=tid)
    await db.commit()
    return {"id": sub.id}


@router.post("/tenants/{tid}/subscription/cancel")
async def cancel_sub(
    tid: int,
    db: AsyncSession = Depends(get_db),
    ctx: AdminContext = Depends(super_or_billing),
):
    sub = (await db.execute(select(TenantSubscription).where(TenantSubscription.tenant_id == tid))).scalar_one_or_none()
    if sub:
        sub.status = "cancelled"
    await db.commit()
    return {"ok": True}


async def _next_invoice_number(db: AsyncSession, on: date) -> str:
    """Sequential per calendar year: INV-2026-00001, INV-2026-00002, ...

    A transaction-level advisory lock makes two admins creating invoices at once wait for each other,
    so they cannot both read the same "last" number.
    """
    await db.execute(select(func.pg_advisory_xact_lock(func.hashtext("billing_invoice_number"))))
    prefix = f"INV-{on.year}-"
    last_seq = (
        await db.execute(
            select(func.max(cast(func.substr(BillingInvoice.invoice_number, len(prefix) + 1), Numeric))).where(
                BillingInvoice.invoice_number.op("~")("^" + re.escape(prefix) + "[0-9]+$")
            )
        )
    ).scalar_one_or_none()
    return f"{prefix}{int(last_seq or 0) + 1:05d}"


def _optional_date(body: dict, key: str) -> date | None:
    """Parse an optional YYYY-MM-DD field; 400 with the field name when it is not a real date."""
    raw = body.get(key)
    if raw in (None, ""):
        return None
    if isinstance(raw, date):
        return raw
    try:
        return date.fromisoformat(str(raw).strip()[:10])
    except ValueError:
        raise HTTPException(status_code=400, detail=f"{key} must be a date in YYYY-MM-DD format")


@router.get("/invoices")
async def list_invoices(
    db: AsyncSession = Depends(get_db),
    ctx: AdminContext = Depends(super_or_billing),
):
    r = await db.execute(select(BillingInvoice).order_by(BillingInvoice.id.desc()).limit(500))
    invs = r.scalars().all()
    return {
        "items": [
            {
                "id": i.id,
                "tenant_id": i.tenant_id,
                "invoice_number": i.invoice_number,
                "total": float(i.total),
                "status": i.status,
                "due_date": i.due_date.isoformat() if i.due_date else None,
            }
            for i in invs
        ]
    }


@router.post("/invoices")
async def create_invoice(
    body: dict,
    db: AsyncSession = Depends(get_db),
    ctx: AdminContext = Depends(super_or_billing),
):
    tid = int(body["tenant_id"])
    period_start = _optional_date(body, "period_start")
    period_end = _optional_date(body, "period_end")
    due_date = _optional_date(body, "due_date")
    if period_start and period_end and period_end < period_start:
        raise HTTPException(status_code=400, detail="period_end cannot be before period_start")
    inv = BillingInvoice(
        tenant_id=tid,
        subscription_id=body.get("subscription_id"),
        invoice_number=await _next_invoice_number(db, today_local()),
        period_start=period_start,
        period_end=period_end,
        subtotal=Decimal(str(body.get("subtotal") or 0)),
        tax=Decimal(str(body.get("tax") or 0)),
        total=Decimal(str(body.get("total") or 0)),
        currency=str(body.get("currency") or "USD"),
        status="draft",
        due_date=due_date,
        line_items=body.get("line_items"),
        notes=body.get("notes"),
    )
    db.add(inv)
    await db.commit()
    return {"id": inv.id, "invoice_number": inv.invoice_number}


@router.patch("/invoices/{iid}")
async def patch_invoice(
    iid: int,
    body: dict,
    db: AsyncSession = Depends(get_db),
    ctx: AdminContext = Depends(super_or_billing),
):
    inv = await db.get(BillingInvoice, iid)
    if not inv:
        raise HTTPException(404)
    if inv.status != "draft":
        raise HTTPException(409, "Only draft invoices can be edited")
    if "status" in body:
        new_status = str(body["status"]).lower()
        if new_status == "paid":
            raise HTTPException(400, "Use mark-paid to complete payment; cannot set status=paid here")
        if new_status not in {"draft", "sent", "pending", "void"}:
            raise HTTPException(400, "Invalid invoice status")
        inv.status = new_status
    if "line_items" in body:
        inv.line_items = body["line_items"]
    await db.commit()
    return {"ok": True}


@router.post("/invoices/{iid}/send")
async def send_invoice(
    iid: int,
    db: AsyncSession = Depends(get_db),
    ctx: AdminContext = Depends(super_or_billing),
):
    inv = await db.get(BillingInvoice, iid)
    if not inv:
        raise HTTPException(404)
    inv.status = "sent"
    await db.commit()
    return {"ok": True}


@router.post("/invoices/{iid}/mark-paid")
async def mark_paid(
    iid: int,
    body: dict,
    db: AsyncSession = Depends(get_db),
    ctx: AdminContext = Depends(super_or_billing),
):
    """Complete a pending manual payment for this invoice (delegates to manual_billing_service)."""
    from app.modules.billing_catalog.manual_billing_service import approve_manual_payment
    from app.modules.billing_catalog.reference_normalize import normalize_payment_reference
    from app.config import get_settings

    inv = (
        await db.execute(select(BillingInvoice).where(BillingInvoice.id == iid).with_for_update())
    ).scalar_one_or_none()
    if not inv:
        raise HTTPException(404)
    payment = (
        await db.execute(
            select(BillingPayment)
            .where(
                BillingPayment.invoice_id == inv.id,
                BillingPayment.status == "pending",
            )
            .order_by(BillingPayment.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if payment is None:
        # Legacy path: create a pending payment then approve (requires reference + receiving account).
        settings = get_settings()
        ref = body.get("reference")
        ref_norm = normalize_payment_reference(ref)
        if not ref_norm:
            raise HTTPException(400, "reference is required")
        receiving = str(body.get("receiving_account_id") or "").strip() or (
            settings.manual_payment_account_bdt
            if (inv.currency or "").upper() == "BDT"
            else settings.manual_payment_account_usd
        )
        payment = BillingPayment(
            invoice_id=inv.id,
            tenant_id=inv.tenant_id,
            amount=inv.total,
            method=str(body.get("method") or "bank_transfer"),
            reference=str(ref).strip(),
            reference_normalized=ref_norm,
            receiving_account_id=receiving,
            status="pending",
        )
        db.add(payment)
        await db.flush()
    await approve_manual_payment(db, payment_id=payment.id, admin_id=ctx.admin.id)
    await db.commit()
    return {"ok": True}


@router.post("/invoices/{iid}/void")
async def void_invoice(
    iid: int,
    db: AsyncSession = Depends(get_db),
    ctx: AdminContext = Depends(super_or_billing),
):
    inv = await db.get(BillingInvoice, iid)
    if not inv:
        raise HTTPException(404)
    inv.status = "void"
    await db.commit()
    return {"ok": True}


@router.get("/payments")
async def list_payments(
    db: AsyncSession = Depends(get_db),
    ctx: AdminContext = Depends(super_or_billing),
):
    r = await db.execute(select(BillingPayment).order_by(BillingPayment.id.desc()).limit(500))
    pays = r.scalars().all()
    return {
        "items": [
            {
                "id": p.id,
                "invoice_id": p.invoice_id,
                "tenant_id": p.tenant_id,
                "amount": float(p.amount),
                "method": p.method,
                "paid_at": p.paid_at.isoformat() if p.paid_at else None,
            }
            for p in pays
        ]
    }


@router.get("/revenue")
async def revenue(
    db: AsyncSession = Depends(get_db),
    ctx: AdminContext = Depends(super_or_billing),
):
    paid_usd = await db.execute(
        select(func.coalesce(func.sum(BillingInvoice.total), 0)).where(
            BillingInvoice.status == "paid",
            func.upper(BillingInvoice.currency) == "USD",
        )
    )
    paid_bdt = await db.execute(
        select(func.coalesce(func.sum(BillingInvoice.total), 0)).where(
            BillingInvoice.status == "paid",
            func.upper(BillingInvoice.currency) == "BDT",
        )
    )
    mrr_approx = paid_usd.scalar() or 0
    bdt_total = paid_bdt.scalar() or 0
    return {
        "mrr_approx_usd": float(mrr_approx),
        "paid_total_bdt": format(Decimal(str(bdt_total)), "f"),
        "note": "USD paid totals only in mrr_approx_usd; BDT kept separate as paid_total_bdt.",
    }


@router.get("/revenue/export")
async def revenue_export(
    db: AsyncSession = Depends(get_db),
    ctx: AdminContext = Depends(super_or_billing),
):
    r = await db.execute(select(BillingInvoice).where(BillingInvoice.status == "paid").limit(5000))
    rows = r.scalars().all()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["id", "tenant_id", "invoice_number", "total", "currency", "paid_at"])
    for inv in rows:
        w.writerow([inv.id, inv.tenant_id, inv.invoice_number, float(inv.total), inv.currency, inv.paid_at])
    return Response(content=buf.getvalue(), media_type="text/csv")


def _version_payload(v: PlatformPlanVersion) -> dict:
    return {
        "id": v.id,
        "plan_id": v.plan_id,
        "version_no": v.version_no,
        "status": v.status,
        "display_name": v.display_name,
        "price_monthly_bdt": float(v.price_monthly_bdt) if v.price_monthly_bdt is not None else None,
        "price_yearly_bdt": float(v.price_yearly_bdt) if v.price_yearly_bdt is not None else None,
        "price_monthly_usd": float(v.price_monthly_usd) if v.price_monthly_usd is not None else None,
        "price_yearly_usd": float(v.price_yearly_usd) if v.price_yearly_usd is not None else None,
        "regional_prices_json": v.regional_prices_json,
        "currency": v.currency,
        "max_users": v.max_users,
        "features_included": v.features_included,
        "public_blurb": v.public_blurb,
        "cta_label": v.cta_label,
        "cta_href": v.cta_href,
        "comparison_bullets": v.comparison_bullets,
        "is_public": v.is_public,
        "published_at": v.published_at.isoformat() if v.published_at else None,
    }


@router.get("/plans/{plan_id}/versions")
async def list_plan_versions(
    plan_id: int,
    db: AsyncSession = Depends(get_db),
    ctx: AdminContext = Depends(super_only),
):
    plan = await db.get(PlatformPlan, plan_id)
    if not plan:
        raise HTTPException(404)
    rows = (
        await db.execute(
            select(PlatformPlanVersion)
            .where(PlatformPlanVersion.plan_id == plan_id)
            .order_by(PlatformPlanVersion.version_no.desc())
        )
    ).scalars().all()
    return {"items": [_version_payload(v) for v in rows], "published_version_id": plan.published_version_id}


@router.post("/plans/{plan_id}/versions", status_code=201)
async def create_plan_version(
    plan_id: int,
    body: dict,
    db: AsyncSession = Depends(get_db),
    ctx: AdminContext = Depends(super_only),
):
    plan = await db.get(PlatformPlan, plan_id)
    if not plan:
        raise HTTPException(404)
    max_no = (
        await db.execute(
            select(func.coalesce(func.max(PlatformPlanVersion.version_no), 0)).where(
                PlatformPlanVersion.plan_id == plan_id
            )
        )
    ).scalar() or 0
    v = PlatformPlanVersion(
        plan_id=plan_id,
        version_no=int(max_no) + 1,
        status="draft",
        display_name=str(body.get("display_name") or plan.name),
        price_monthly_bdt=Decimal(str(body["price_monthly_bdt"])) if body.get("price_monthly_bdt") is not None else plan.price_monthly_bdt,
        price_yearly_bdt=Decimal(str(body["price_yearly_bdt"])) if body.get("price_yearly_bdt") is not None else plan.price_yearly_bdt,
        price_monthly_usd=Decimal(str(body["price_monthly_usd"])) if body.get("price_monthly_usd") is not None else plan.price_monthly_usd,
        price_yearly_usd=Decimal(str(body["price_yearly_usd"])) if body.get("price_yearly_usd") is not None else plan.price_yearly_usd,
        regional_prices_json=body.get("regional_prices_json"),
        lemonsqueezy_variants_json=body.get("lemonsqueezy_variants_json"),
        currency=str(body.get("currency") or plan.currency or "BDT"),
        max_users=int(body.get("max_users") if body.get("max_users") is not None else plan.max_users),
        features_included=body.get("features_included") if isinstance(body.get("features_included"), dict) else dict(plan.features_included or {}),
        public_blurb=body.get("public_blurb"),
        cta_label=body.get("cta_label"),
        cta_href=body.get("cta_href"),
        comparison_bullets=body.get("comparison_bullets") if isinstance(body.get("comparison_bullets"), list) else None,
        is_public=bool(body.get("is_public", plan.is_public)),
    )
    db.add(v)
    await db.commit()
    await db.refresh(v)
    return _version_payload(v)


@router.patch("/plans/{plan_id}/versions/{version_id}")
async def patch_plan_version(
    plan_id: int,
    version_id: int,
    body: dict,
    db: AsyncSession = Depends(get_db),
    ctx: AdminContext = Depends(super_only),
):
    v = await db.get(PlatformPlanVersion, version_id)
    if not v or v.plan_id != plan_id:
        raise HTTPException(404)
    if v.status != "draft":
        raise HTTPException(400, detail="Only draft versions can be edited")
    for k in (
        "display_name",
        "public_blurb",
        "cta_label",
        "cta_href",
        "currency",
        "regional_prices_json",
        "lemonsqueezy_variants_json",
        "features_included",
        "comparison_bullets",
        "is_public",
    ):
        if k in body:
            setattr(v, k, body[k])
    if "max_users" in body:
        v.max_users = int(body["max_users"])
    for price_key in ("price_monthly_bdt", "price_yearly_bdt", "price_monthly_usd", "price_yearly_usd"):
        if price_key in body and body[price_key] is not None:
            setattr(v, price_key, Decimal(str(body[price_key])))
    await db.commit()
    return _version_payload(v)


@router.post("/plans/{plan_id}/versions/{version_id}/publish")
async def publish_plan_version(
    plan_id: int,
    version_id: int,
    db: AsyncSession = Depends(get_db),
    ctx: AdminContext = Depends(super_only),
):
    plan = await db.get(PlatformPlan, plan_id)
    if not plan:
        raise HTTPException(404)
    v = await db.get(PlatformPlanVersion, version_id)
    if not v or v.plan_id != plan_id:
        raise HTTPException(404)
    if v.status == "published":
        return {"ok": True, "version_id": v.id, "already_published": True}

    # Archive prior published versions; never mutate pinned tenant_subscriptions.plan_version_id.
    priors = (
        await db.execute(
            select(PlatformPlanVersion).where(
                PlatformPlanVersion.plan_id == plan_id,
                PlatformPlanVersion.status == "published",
                PlatformPlanVersion.id != v.id,
            )
        )
    ).scalars().all()
    for prior in priors:
        prior.status = "archived"

    now = datetime.utcnow()
    v.status = "published"
    v.published_at = now
    v.published_by_admin_id = ctx.admin.id
    plan.published_version_id = v.id
    # Keep legacy plan row in sync for older readers (new signups pin the version).
    plan.max_users = v.max_users
    plan.features_included = v.features_included
    plan.price_monthly_usd = v.price_monthly_usd or plan.price_monthly_usd
    plan.price_yearly_usd = v.price_yearly_usd or plan.price_yearly_usd
    plan.price_monthly_bdt = v.price_monthly_bdt
    plan.price_yearly_bdt = v.price_yearly_bdt
    plan.is_public = bool(v.is_public)

    await log_admin_action(
        db,
        admin_id=ctx.admin.id,
        action="ADMIN_PLAN_VERSION_PUBLISHED",
        resource="platform_plan_version",
        details=f"plan_id={plan_id};version_id={v.id};version_no={v.version_no}",
    )
    await db.commit()
    return {"ok": True, "version_id": v.id, "published_version_id": plan.published_version_id}


@router.get("/payment-requests")
async def list_payment_requests(
    db: AsyncSession = Depends(get_db),
    ctx: AdminContext = Depends(super_or_billing),
    status: str | None = Query("pending"),
):
    q = select(BillingPayment).order_by(BillingPayment.id.desc()).limit(500)
    if status:
        q = q.where(BillingPayment.status == status)
    rows = (await db.execute(q)).scalars().all()
    return {
        "items": [
            {
                "id": p.id,
                "invoice_id": p.invoice_id,
                "tenant_id": p.tenant_id,
                "amount": str(p.amount),
                "method": p.method,
                "reference": p.reference,
                "status": p.status,
                "receiving_account_id": p.receiving_account_id,
                "created_at": p.created_at.isoformat() if p.created_at else None,
            }
            for p in rows
        ]
    }


@router.post("/payment-requests/{payment_id}/approve")
async def approve_payment_request(
    payment_id: int,
    db: AsyncSession = Depends(get_db),
    ctx: AdminContext = Depends(super_or_billing),
):
    from app.modules.billing_catalog.manual_billing_service import approve_manual_payment

    payment = await approve_manual_payment(db, payment_id=payment_id, admin_id=ctx.admin.id)
    await log_admin_action(
        db,
        admin_id=ctx.admin.id,
        action="ADMIN_PAYMENT_APPROVED",
        target_tenant_id=payment.tenant_id,
        resource="billing_payment",
        details=f"payment_id={payment.id}",
    )
    await db.commit()
    return {"ok": True, "payment_id": payment.id, "status": payment.status}


@router.post("/payment-requests/{payment_id}/reject")
async def reject_payment_request(
    payment_id: int,
    body: dict | None = None,
    db: AsyncSession = Depends(get_db),
    ctx: AdminContext = Depends(super_or_billing),
):
    from app.modules.billing_catalog.manual_billing_service import reject_manual_payment

    body = body or {}
    payment = await reject_manual_payment(
        db,
        payment_id=payment_id,
        admin_id=ctx.admin.id,
        reason=str(body.get("reason") or "").strip() or None,
    )
    await log_admin_action(
        db,
        admin_id=ctx.admin.id,
        action="ADMIN_PAYMENT_REJECTED",
        target_tenant_id=payment.tenant_id,
        resource="billing_payment",
        details=f"payment_id={payment.id}",
    )
    await db.commit()
    return {"ok": True, "payment_id": payment.id, "status": payment.status}


@router.get("/tenants/{tenant_id}/freemium-dry-run")
async def freemium_dry_run(
    tenant_id: int,
    plan_code: str = Query(...),
    db: AsyncSession = Depends(get_db),
    ctx: AdminContext = Depends(super_only),
):
    """Read-only preview of switching a tenant to another freemium plan (zero writes)."""
    from app.models import CommissionRule, ExternalPrincipal, StaffInvitation, User
    from app.models.trade import TradeCase
    from app.modules.billing_catalog.downgrade_service import build_downgrade_preview

    tenant = await db.get(Tenant, tenant_id)
    if tenant is None or tenant.deleted_at is not None:
        raise HTTPException(404, detail="Tenant not found")

    preview = await build_downgrade_preview(db, tenant=tenant, target_plan_code=plan_code)
    trade_cases = int(
        (await db.execute(select(func.count()).select_from(TradeCase).where(TradeCase.tenant_id == tenant_id))).scalar()
        or 0
    )
    commission_rules = int(
        (
            await db.execute(
                select(func.count()).select_from(CommissionRule).where(CommissionRule.tenant_id == tenant_id)
            )
        ).scalar()
        or 0
    )
    portal_principals = int(
        (
            await db.execute(
                select(func.count())
                .select_from(ExternalPrincipal)
                .where(ExternalPrincipal.tenant_id == tenant_id)
            )
        ).scalar()
        or 0
    )
    pending_invites = int(
        (
            await db.execute(
                select(func.count())
                .select_from(StaffInvitation)
                .where(StaffInvitation.tenant_id == tenant_id, StaffInvitation.status == "pending")
            )
        ).scalar()
        or 0
    )
    active_users = int(
        (
            await db.execute(
                select(func.count()).select_from(User).where(User.tenant_id == tenant_id, User.is_active.is_(True))
            )
        ).scalar()
        or 0
    )
    # Privacy-safe: counts + ids only — no emails/names from preview.active_users.
    return {
        "tenant_id": tenant_id,
        "target_plan_code": preview.get("target_plan_code"),
        "target_plan_name": preview.get("target_plan_name"),
        "target_max_users": preview.get("target_max_users"),
        "active_user_count": active_users,
        "seats_over_limit": preview.get("seats_over_limit"),
        "pending_invite_count": pending_invites,
        "flags_turning_off": preview.get("flags_turning_off") or [],
        "flags_turning_on": preview.get("flags_turning_on") or [],
        "must_retain_user_ids": preview.get("must_retain_user_ids") or [],
        "trade_case_count": trade_cases,
        "commission_rule_count": commission_rules,
        "external_portal_principal_count": portal_principals,
        "writes": False,
    }


@router.get("/funnel")
async def freemium_funnel(
    db: AsyncSession = Depends(get_db),
    ctx: AdminContext = Depends(super_or_billing),
):
    """Privacy-safe launch funnel: counts and first-event timestamps only (no details text)."""
    from app.models import AuditLog

    allowlisted = (
        "FREEMIUM_FREE_TENANT_CREATED",
        "QUOTATION_BUYER_PDF_GENERATED",
        "ORDER_CREATE",
        "UPGRADE_PAYMENT_REQUESTED",
        "SUBSCRIPTION_ACTIVATED",
    )
    stages: list[dict] = []
    for action in allowlisted:
        count = int(
            (
                await db.execute(
                    select(func.count()).select_from(AuditLog).where(AuditLog.action == action)
                )
            ).scalar()
            or 0
        )
        first_at = (
            await db.execute(select(func.min(AuditLog.created_at)).where(AuditLog.action == action))
        ).scalar()
        tenant_ids = (
            await db.execute(
                select(AuditLog.tenant_id)
                .where(AuditLog.action == action)
                .distinct()
                .limit(500)
            )
        ).scalars().all()
        stages.append(
            {
                "action": action,
                "event_count": count,
                "tenant_count": len(tenant_ids),
                "tenant_ids": list(tenant_ids),
                "first_at": first_at.isoformat() if first_at else None,
            }
        )

    # Second completed payment per tenant (upgrade retention signal).
    completed = (
        await db.execute(
            select(BillingPayment.tenant_id, func.count())
            .where(BillingPayment.status == "completed")
            .group_by(BillingPayment.tenant_id)
            .having(func.count() >= 2)
        )
    ).all()
    stages.append(
        {
            "action": "SECOND_COMPLETED_PAYMENT",
            "event_count": sum(int(c) for _, c in completed),
            "tenant_count": len(completed),
            "tenant_ids": [int(tid) for tid, _ in completed],
            "first_at": None,
        }
    )
    return {"stages": stages}


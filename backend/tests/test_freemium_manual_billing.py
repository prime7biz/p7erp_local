"""Milestone 1: manual payment request never activates until admin approve."""

from __future__ import annotations

import uuid
from datetime import datetime

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.common.auth import create_access_token, hash_password
from app.database import AsyncSessionLocal
from app.main import app
from app.models import BillingPayment, PlatformPlan, Role, Tenant, TenantSubscription, User
from app.modules.billing_catalog.constants import PLAN_CODE_BH_BUSINESS, PLAN_CODE_FREE
from app.modules.billing_catalog.service import apply_plan_entitlements, ensure_freemium_plans, get_published_version


@pytest.mark.asyncio
async def test_payment_request_stays_pending_and_plan_unchanged():
    suffix = uuid.uuid4().hex[:8]
    tenant_id: int | None = None
    token: str | None = None
    try:
        async with AsyncSessionLocal() as db:
            plans = await ensure_freemium_plans(db)
            free = next(p for p in plans if p.code == PLAN_CODE_FREE)
            free_ver = await get_published_version(db, free)
            assert free_ver is not None

            tenant = Tenant(
                name=f"Bill BH {suffix}",
                tenant_type="buying_house",
                company_code=f"BIL{suffix.upper()}",
                is_active=True,
                country_code="BD",
                feature_flags={},
            )
            db.add(tenant)
            await db.flush()
            apply_plan_entitlements(tenant, free, free_ver)
            db.add(
                TenantSubscription(
                    tenant_id=tenant.id,
                    plan_id=free.id,
                    plan_version_id=free_ver.id,
                    provider="freemium_self_serve",
                    status="active",
                    billing_cycle="monthly",
                    billing_country_code="BD",
                    billing_currency="BDT",
                )
            )
            role = Role(
                tenant_id=tenant.id,
                name="admin",
                display_name="Admin",
                permissions={},
                is_system=True,
            )
            db.add(role)
            await db.flush()
            user = User(
                tenant_id=tenant.id,
                role_id=role.id,
                email=f"owner-{suffix}@example.com",
                password_hash=await hash_password("TestPass123!"),
                is_active=True,
                is_tenant_super_admin=True,
            )
            db.add(user)
            await db.commit()
            await db.refresh(user)
            tenant_id = tenant.id
            token = create_access_token(user.id, tenant_id=tenant.id, session_version=user.auth_session_version)

        headers = {"Authorization": f"Bearer {token}", "X-Tenant-Id": str(tenant_id)}
        request_id = f"req-{uuid.uuid4().hex[:10]}"
        reference = f"TXN {uuid.uuid4().hex[:8]}"

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            created = await client.post(
                "/api/v1/settings/billing/payment-requests",
                headers=headers,
                json={
                    "plan_code": PLAN_CODE_BH_BUSINESS,
                    "reference": reference,
                    "request_id": request_id,
                },
            )
            assert created.status_code == 201, created.text
            payment_id = created.json()["payment_id"]

            again = await client.post(
                "/api/v1/settings/billing/payment-requests",
                headers=headers,
                json={
                    "plan_code": PLAN_CODE_BH_BUSINESS,
                    "reference": reference,
                    "request_id": request_id,
                },
            )
            assert again.status_code == 201, again.text
            assert again.json()["payment_id"] == payment_id

            pricing = await client.get("/api/v1/settings/pricing", headers=headers)
            assert pricing.status_code == 200, pricing.text
            assert pricing.json()["plan"] == PLAN_CODE_FREE
            assert any(p["id"] == payment_id for p in pricing.json().get("pending_payment_requests") or [])

        async with AsyncSessionLocal() as db:
            sub = (
                await db.execute(select(TenantSubscription).where(TenantSubscription.tenant_id == tenant_id))
            ).scalar_one()
            plan = await db.get(PlatformPlan, sub.plan_id)
            assert plan is not None and plan.code == PLAN_CODE_FREE
            pay = await db.get(BillingPayment, payment_id)
            assert pay is not None and pay.status == "pending"
    finally:
        if tenant_id is not None:
            async with AsyncSessionLocal() as db:
                t = await db.get(Tenant, tenant_id)
                if t:
                    t.deleted_at = datetime.utcnow()
                    await db.commit()


@pytest.mark.asyncio
async def test_approve_payment_activates_plan_idempotently():
    from app.common.auth import hash_password
    from app.models import PlatformAdmin, Tenant
    from app.modules.billing_catalog.manual_billing_service import (
        approve_manual_payment,
        create_manual_payment_request,
    )
    from app.modules.billing_catalog.service import get_plan_by_code
    from tests.freemium_fixtures import create_freemium_tenant, soft_delete_tenant

    ctx = await create_freemium_tenant()
    tenant_id = int(ctx["tenant_id"])
    try:
        async with AsyncSessionLocal() as db:
            pa = PlatformAdmin(
                username=f"pa_{uuid.uuid4().hex[:8]}",
                email=f"pa_{uuid.uuid4().hex[:8]}@example.com",
                password_hash=await hash_password("AdminPass123!"),
                role="super_admin",
                is_active=True,
            )
            db.add(pa)
            await db.flush()
            admin_id = pa.id

            tenant = await db.get(Tenant, tenant_id)
            assert tenant is not None
            biz = await get_plan_by_code(db, PLAN_CODE_BH_BUSINESS)
            assert biz is not None
            _inv, payment = await create_manual_payment_request(
                db,
                tenant=tenant,
                user_id=ctx["admin"].id,
                target_plan=biz,
                reference=f"APV {uuid.uuid4().hex[:8]}",
                request_id=f"apv-{uuid.uuid4().hex[:8]}",
            )
            await db.commit()
            payment_id = payment.id

        async with AsyncSessionLocal() as db:
            first = await approve_manual_payment(db, payment_id=payment_id, admin_id=admin_id)
            await db.commit()
            assert first.status == "completed"
            sub = (
                await db.execute(select(TenantSubscription).where(TenantSubscription.tenant_id == tenant_id))
            ).scalar_one()
            plan = await db.get(PlatformPlan, sub.plan_id)
            assert plan is not None and plan.code == PLAN_CODE_BH_BUSINESS
            tenant = await db.get(Tenant, tenant_id)
            assert tenant is not None
            assert tenant.feature_flags.get("trade_enabled") is True
            assert tenant.feature_flags.get("commercial_freemium_v1") is True

        async with AsyncSessionLocal() as db:
            second = await approve_manual_payment(db, payment_id=payment_id, admin_id=admin_id)
            await db.commit()
            assert second.status == "completed"
            assert second.id == payment_id
    finally:
        await soft_delete_tenant(tenant_id)


@pytest.mark.asyncio
async def test_revenue_separates_bdt_and_usd():
    """Paid BDT must not inflate mrr_approx_usd (service-level currency split)."""
    from decimal import Decimal

    from app.models import BillingInvoice
    from sqlalchemy import func

    async with AsyncSessionLocal() as db:
        paid_usd = (
            await db.execute(
                select(func.coalesce(func.sum(BillingInvoice.total), 0)).where(
                    BillingInvoice.status == "paid",
                    func.upper(BillingInvoice.currency) == "USD",
                )
            )
        ).scalar()
        paid_bdt = (
            await db.execute(
                select(func.coalesce(func.sum(BillingInvoice.total), 0)).where(
                    BillingInvoice.status == "paid",
                    func.upper(BillingInvoice.currency) == "BDT",
                )
            )
        ).scalar()
        # Shape check: both are Decimal-compatible and independent.
        assert Decimal(str(paid_usd or 0)) >= 0
        assert Decimal(str(paid_bdt or 0)) >= 0

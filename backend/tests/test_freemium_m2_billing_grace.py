"""Milestone 2: payment reminders, past_due grace -> freeze, restore.

Run:
    docker compose exec backend pytest tests/test_freemium_m2_billing_grace.py -q
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.common.plan_enforcer import assert_can_add_user
from app.models import AuditLog, BillingInvoice, BillingPayment, PlatformPlan
from app.modules.billing_catalog import past_due_service as pds
from app.modules.billing_lemonsqueezy.service import update_tenant_billing_status
from tests.freemium_m2_fixtures import make_tenant


@pytest.fixture
def sent_notices(monkeypatch):
    sent: list[tuple[str, str]] = []

    async def fake(to_email, subject, message):
        sent.append((to_email, subject))
        return True

    monkeypatch.setattr(pds, "_send_notice", fake)
    return sent


async def _pending_payment(db, ctx, *, age_days: int) -> BillingPayment:
    tenant = ctx["tenant"]
    inv = BillingInvoice(
        tenant_id=tenant.id,
        invoice_number=f"INV-M2-{ctx['suffix'].upper()}",
        total=10,
        currency="USD",
        status="pending",
    )
    db.add(inv)
    await db.flush()
    pay = BillingPayment(
        invoice_id=inv.id,
        tenant_id=tenant.id,
        amount=10,
        method="bank_transfer",
        reference="REF-M2",
        status="pending",
        created_at=datetime.utcnow() - timedelta(days=age_days),
    )
    db.add(pay)
    await db.flush()
    return pay


@pytest.mark.asyncio
async def test_payment_reminder_sent_once_and_plan_not_activated(db_session_integration, sent_notices):
    db = db_session_integration
    ctx = await make_tenant(db)
    pay = await _pending_payment(db, ctx, age_days=10)
    plan_before = ctx["sub"].plan_id

    first = await pds.send_payment_reminders(db)
    assert first["sent"] >= 1
    mine = [n for n in sent_notices if n[0] == ctx["owner"].email]
    assert len(mine) == 1

    await db.refresh(pay)
    assert pay.reminder_sent_at is not None
    assert pay.status == "pending"  # never auto-approved
    await db.refresh(ctx["sub"])
    assert ctx["sub"].plan_id == plan_before and ctx["sub"].status == "active"
    audit = (
        await db.execute(
            select(AuditLog).where(AuditLog.tenant_id == ctx["tenant"].id, AuditLog.action == "PAYMENT_REMINDER_SENT")
        )
    ).scalars().all()
    assert len(audit) == 1

    await pds.send_payment_reminders(db)  # second run: no duplicate
    assert len([n for n in sent_notices if n[0] == ctx["owner"].email]) == 1


@pytest.mark.asyncio
async def test_recent_pending_payment_is_not_reminded(db_session_integration, sent_notices):
    db = db_session_integration
    ctx = await make_tenant(db)
    pay = await _pending_payment(db, ctx, age_days=0)
    await pds.send_payment_reminders(db)
    await db.refresh(pay)
    assert pay.reminder_sent_at is None


@pytest.mark.asyncio
async def test_legacy_tenant_without_freemium_flag_untouched(db_session_integration, sent_notices):
    db = db_session_integration
    ctx = await make_tenant(db, freemium=False)
    # no freemium flag: reminders skip it, and past_due never starts a grace window
    from app.models import TenantSubscription

    plans = (await db.execute(select(PlatformPlan).limit(1))).scalar_one_or_none()
    if plans is None:
        pytest.skip("no plan row")
    sub = TenantSubscription(tenant_id=ctx["tenant"].id, plan_id=plans.id, status="past_due", billing_cycle="monthly", provider="manual")
    db.add(sub)
    await db.flush()
    await pds.sync_past_due_state(db, sub)
    await pds.freeze_expired_grace(db)
    assert sub.past_due_since is None and sub.features_frozen is False
    assert await pds.is_features_frozen(db, ctx["tenant"]) is False
    assert not [n for n in sent_notices if n[0] == ctx["owner"].email]


@pytest.mark.asyncio
async def test_past_due_grace_then_freeze_then_restore(db_session_integration, sent_notices):
    db = db_session_integration
    ctx = await make_tenant(db)
    tenant, sub = ctx["tenant"], ctx["sub"]

    # Lemon Squeezy reports past_due -> grace starts, owner notified once
    await update_tenant_billing_status(db, tenant_id=tenant.id, plan_id=sub.plan_id, plan_code="free", status="past_due")
    await db.refresh(sub)
    assert sub.past_due_since is not None
    assert sub.past_due_grace_ends_at > datetime.utcnow()
    assert sub.features_frozen is False
    assert sub.past_due_notified_at is not None
    assert len([n for n in sent_notices if n[0] == ctx["owner"].email]) == 1

    # Repeated past_due event: same window, no second email
    started = sub.past_due_since
    await update_tenant_billing_status(db, tenant_id=tenant.id, plan_id=sub.plan_id, plan_code="free", status="past_due")
    await db.refresh(sub)
    assert sub.past_due_since == started
    assert len([n for n in sent_notices if n[0] == ctx["owner"].email]) == 1

    # Inside grace: seats still allowed
    await assert_can_add_user(db, tenant.id)

    # Grace ends -> frozen; new seats and paid writes blocked, data untouched
    sub.past_due_grace_ends_at = datetime.utcnow() - timedelta(minutes=1)
    await db.flush()
    result = await pds.freeze_expired_grace(db)
    assert result["frozen"] >= 1
    await db.refresh(sub)
    assert sub.features_frozen is True
    with pytest.raises(HTTPException) as seat_err:
        await assert_can_add_user(db, tenant.id)
    assert seat_err.value.detail["code"] == "PLAN_FEATURES_FROZEN"
    with pytest.raises(HTTPException) as feat_err:
        await pds.assert_not_frozen(db, tenant, "trade_enabled")
    assert feat_err.value.status_code == 402

    # Payment restored -> freeze and grace fields cleared
    await update_tenant_billing_status(db, tenant_id=tenant.id, plan_id=sub.plan_id, plan_code="free", status="active")
    await db.refresh(sub)
    assert sub.features_frozen is False
    assert sub.past_due_since is None and sub.past_due_grace_ends_at is None and sub.past_due_notified_at is None
    await assert_can_add_user(db, tenant.id)


@pytest.mark.asyncio
async def test_yearly_payment_request_uses_server_yearly_price(db_session_integration):
    """Server prices yearly from the published version; the browser never supplies the amount."""
    from decimal import Decimal

    from app.modules.billing_catalog.constants import PLAN_CODE_BH_BUSINESS
    from app.modules.billing_catalog.manual_billing_service import create_manual_payment_request
    from app.modules.billing_catalog.service import ensure_freemium_plans, get_plan_by_code, get_published_version

    db = db_session_integration
    ctx = await make_tenant(db)
    await ensure_freemium_plans(db)
    biz = await get_plan_by_code(db, PLAN_CODE_BH_BUSINESS)
    version = await get_published_version(db, biz)
    assert version is not None and version.price_yearly_bdt is not None
    expected = Decimal(str(version.price_yearly_bdt))
    monthly = Decimal(str(version.price_monthly_bdt or 0))

    inv, pay = await create_manual_payment_request(
        db,
        tenant=ctx["tenant"],
        user_id=ctx["owner"].id,
        target_plan=biz,
        billing_cycle="yearly",
        reference=f"YEARLY-{ctx['suffix']}",
        request_id=f"yr-{ctx['suffix']}",
    )
    assert pay.status == "pending"
    assert inv.billing_cycle == "yearly"
    assert Decimal(str(inv.total)) == expected
    assert Decimal(str(inv.total)) != monthly or monthly == expected
    assert inv.period_start is not None and inv.period_end is not None
    # ~1 year period (364–366 days inclusive span)
    span = (inv.period_end - inv.period_start).days
    assert 360 <= span <= 366
    # Plan must not activate from the request alone
    await db.refresh(ctx["sub"])
    assert ctx["sub"].status == "active"
    free = await get_plan_by_code(db, "p7_free")
    assert ctx["sub"].plan_id == free.id

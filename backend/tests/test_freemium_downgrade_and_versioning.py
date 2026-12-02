"""Milestone 1: plan version publish does not mutate pinned subscribers; downgrade preview/apply."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.models import PlatformPlan, PlatformPlanVersion, Tenant, TenantSubscription, User
from app.modules.billing_catalog.constants import PLAN_CODE_BH_BUSINESS, PLAN_CODE_FREE
from app.modules.billing_catalog.downgrade_service import apply_downgrade, build_downgrade_preview
from app.modules.billing_catalog.service import apply_plan_entitlements, ensure_freemium_plans, get_published_version


@pytest.mark.asyncio
async def test_publish_v2_does_not_change_pinned_v1_subscriber():
    async with AsyncSessionLocal() as db:
        plans = await ensure_freemium_plans(db)
        free = next(p for p in plans if p.code == PLAN_CODE_FREE)
        v1 = await get_published_version(db, free)
        assert v1 is not None
        original_max = int(v1.max_users)

        # Create a draft v2 with different seats and publish it.
        draft = PlatformPlanVersion(
            plan_id=free.id,
            version_no=int(v1.version_no) + 1000 + int(uuid.uuid4().int % 1000),
            status="draft",
            display_name="Free v2 test",
            price_monthly_bdt=Decimal("0"),
            price_monthly_usd=Decimal("0"),
            currency="BDT",
            max_users=99,
            features_included=dict(v1.features_included or {}),
            is_public=True,
        )
        db.add(draft)
        await db.flush()

        suffix = uuid.uuid4().hex[:6]
        tenant = Tenant(
            name=f"Pin Test {suffix}",
            tenant_type="buying_house",
            company_code=f"PIN{suffix.upper()}",
            is_active=True,
            country_code="BD",
            feature_flags={"commercial_freemium_v1": True},
        )
        db.add(tenant)
        await db.flush()
        sub = TenantSubscription(
            tenant_id=tenant.id,
            plan_id=free.id,
            plan_version_id=v1.id,
            provider="freemium_self_serve",
            status="active",
            billing_cycle="monthly",
        )
        db.add(sub)
        await db.flush()

        # Publish draft (archives prior published; pins stay on v1).
        priors = (
            await db.execute(
                select(PlatformPlanVersion).where(
                    PlatformPlanVersion.plan_id == free.id,
                    PlatformPlanVersion.status == "published",
                )
            )
        ).scalars().all()
        for p in priors:
            p.status = "archived"
        draft.status = "published"
        draft.published_at = datetime.utcnow()
        free.published_version_id = draft.id
        free.max_users = draft.max_users
        await db.commit()

        # Reload subscriber — still on v1 seats.
        await db.refresh(sub)
        pinned = await db.get(PlatformPlanVersion, sub.plan_version_id)
        assert pinned is not None
        assert pinned.id == v1.id
        assert int(pinned.max_users) == original_max

        # Cleanup: soft-delete tenant; leave plan versions (archived/published) as catalog history.
        tenant.deleted_at = datetime.utcnow()
        # Restore free plan published pointer to original v1 for other tests.
        draft.status = "archived"
        v1.status = "published"
        free.published_version_id = v1.id
        free.max_users = original_max
        await db.commit()


@pytest.mark.asyncio
async def test_downgrade_preview_and_apply_retains_super_admin():
    async with AsyncSessionLocal() as db:
        plans = await ensure_freemium_plans(db)
        free = next(p for p in plans if p.code == PLAN_CODE_FREE)
        business = next(p for p in plans if p.code == PLAN_CODE_BH_BUSINESS)
        free_ver = await get_published_version(db, free)
        biz_ver = await get_published_version(db, business)
        assert free_ver and biz_ver

        suffix = uuid.uuid4().hex[:6]
        tenant = Tenant(
            name=f"Down Test {suffix}",
            tenant_type="buying_house",
            company_code=f"DN{suffix.upper()}",
            is_active=True,
            country_code="BD",
            feature_flags={},
        )
        db.add(tenant)
        await db.flush()
        apply_plan_entitlements(tenant, business, biz_ver)
        sub = TenantSubscription(
            tenant_id=tenant.id,
            plan_id=business.id,
            plan_version_id=biz_ver.id,
            provider="manual",
            status="active",
            billing_cycle="monthly",
        )
        db.add(sub)

        # Need a role row — reuse any existing role or skip if none.
        from app.models import Role

        role = (
            await db.execute(select(Role).where(Role.tenant_id == tenant.id).limit(1))
        ).scalar_one_or_none()
        if role is None:
            # Create a minimal role for this tenant if seeding didn't run.
            role = Role(
                tenant_id=tenant.id,
                name="admin",
                display_name="Admin",
                permissions={},
                is_system=True,
            )
            db.add(role)
            await db.flush()

        owner = User(
            tenant_id=tenant.id,
            role_id=role.id,
            email=f"owner-{suffix}@example.com",
            password_hash="x",
            is_active=True,
            is_tenant_super_admin=True,
        )
        extra = User(
            tenant_id=tenant.id,
            role_id=role.id,
            email=f"extra-{suffix}@example.com",
            password_hash="x",
            is_active=True,
            is_tenant_super_admin=False,
        )
        db.add_all([owner, extra])
        await db.commit()
        await db.refresh(owner)
        await db.refresh(extra)
        await db.refresh(tenant)

        preview = await build_downgrade_preview(db, tenant=tenant, target_plan_code=PLAN_CODE_FREE)
        assert preview["target_max_users"] == 3
        assert owner.id in preview["must_retain_user_ids"]
        assert preview["active_user_count"] >= 2

        # Apply retaining only owner (Free allows 3, so OK).
        from app.models import ExternalPrincipal, StaffInvitation
        from datetime import timedelta

        invites = []
        for i in range(3):
            inv = StaffInvitation(
                tenant_id=tenant.id,
                email=f"invite{i}-{suffix}@example.com",
                role_id=role.id,
                token_hash=f"x{i}",
                status="pending",
                expires_at=datetime.utcnow() + timedelta(days=7),
            )
            db.add(inv)
            invites.append(inv)
        portal = ExternalPrincipal(
            tenant_id=tenant.id,
            principal_type="customer",
            email=f"portal-{suffix}@example.com",
            password_hash="x",
            full_name="Portal User",
            is_active=True,
            session_version=1,
        )
        db.add(portal)
        await db.commit()
        await db.refresh(portal)
        for inv in invites:
            await db.refresh(inv)
        prior_sv = int(portal.session_version)

        result = await apply_downgrade(
            db,
            tenant=tenant,
            acting_user=owner,
            target_plan_code=PLAN_CODE_FREE,
            retain_user_ids=[owner.id],
        )
        await db.commit()
        assert result["ok"] is True
        await db.refresh(extra)
        await db.refresh(sub)
        await db.refresh(portal)
        for inv in invites:
            await db.refresh(inv)
        assert extra.is_active is False
        assert int(extra.auth_session_version) >= 1
        # Free max=3, retain=1 → 2 invite seats left → 1 of 3 invites cancelled
        assert result["cancelled_invitations"] == 1
        assert sum(1 for inv in invites if inv.status == "cancelled") == 1
        assert int(portal.session_version) == prior_sv + 1
        plan = await db.get(PlatformPlan, sub.plan_id)
        assert plan is not None and plan.code == PLAN_CODE_FREE
        assert tenant.deleted_at is None

        tenant.deleted_at = datetime.utcnow()
        await db.commit()

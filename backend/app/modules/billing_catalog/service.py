"""Authoritative freemium catalog seed, entitlement writer, and plan limit resolver."""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.tenant_feature_keys import normalize_feature_flags
from app.models import PlatformPlan, PlatformPlanVersion, Tenant, TenantSubscription
from app.modules.billing_catalog.constants import (
    FREEMIUM_PLAN_CODES,
    PLAN_MANAGED_FEATURE_FLAG_KEYS,
    load_published_catalog_snapshot,
)

logger = logging.getLogger(__name__)


def _dec(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    return Decimal(str(value))


def is_commercial_freemium_enabled(feature_flags: Any) -> bool:
    if not isinstance(feature_flags, dict):
        return False
    return feature_flags.get("commercial_freemium_v1") is True


async def ensure_freemium_plans(db: AsyncSession) -> list[PlatformPlan]:
    """Idempotently create the 4 freemium plans + initial published v1 versions."""
    snapshot = load_published_catalog_snapshot()
    created: list[PlatformPlan] = []
    for item in snapshot.get("plans") or []:
        code = str(item.get("code") or "").strip()
        if not code:
            continue
        existing = (
            await db.execute(select(PlatformPlan).where(PlatformPlan.code == code))
        ).scalar_one_or_none()
        if existing:
            created.append(existing)
            continue

        plan = PlatformPlan(
            name=str(item.get("display_name") or code),
            code=code,
            max_users=int(item.get("max_users") or 0),
            max_storage_gb=0,
            max_ai_tokens_monthly=0,
            features_included=dict(item.get("features_included") or {}),
            support_level="standard",
            price_monthly_usd=_dec(item.get("price_monthly_usd")) or Decimal("0"),
            price_yearly_usd=_dec(item.get("price_yearly_usd")) or Decimal("0"),
            price_monthly_bdt=_dec(item.get("price_monthly_bdt")),
            price_yearly_bdt=_dec(item.get("price_yearly_bdt")),
            currency=str(item.get("currency") or "BDT"),
            is_public=bool(item.get("is_public")),
            is_active=True,
            sort_order=int(item.get("sort_order") or 0),
        )
        db.add(plan)
        await db.flush()

        version = PlatformPlanVersion(
            plan_id=plan.id,
            version_no=1,
            status="published",
            display_name=plan.name,
            price_monthly_bdt=plan.price_monthly_bdt,
            price_yearly_bdt=plan.price_yearly_bdt,
            price_monthly_usd=plan.price_monthly_usd,
            price_yearly_usd=plan.price_yearly_usd,
            currency=plan.currency or "BDT",
            max_users=plan.max_users,
            features_included=dict(plan.features_included or {}),
            public_blurb=item.get("public_blurb"),
            cta_label=item.get("cta_label"),
            cta_href=item.get("cta_href"),
            comparison_bullets=list(item.get("comparison_bullets") or []),
            is_public=bool(item.get("is_public")),
            published_at=__import__("datetime").datetime.utcnow(),
        )
        db.add(version)
        await db.flush()
        plan.published_version_id = version.id
        created.append(plan)
        logger.info("Seeded freemium plan %s (id=%s)", code, plan.id)
    await db.flush()
    return created


async def get_plan_by_code(db: AsyncSession, code: str) -> PlatformPlan | None:
    return (
        await db.execute(select(PlatformPlan).where(PlatformPlan.code == code))
    ).scalar_one_or_none()


async def get_published_version(db: AsyncSession, plan: PlatformPlan) -> PlatformPlanVersion | None:
    if plan.published_version_id:
        ver = await db.get(PlatformPlanVersion, plan.published_version_id)
        if ver and ver.status == "published":
            return ver
    return (
        await db.execute(
            select(PlatformPlanVersion)
            .where(
                PlatformPlanVersion.plan_id == plan.id,
                PlatformPlanVersion.status == "published",
            )
            .order_by(PlatformPlanVersion.version_no.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def resolve_effective_plan_limits(
    db: AsyncSession, tenant_id: int
) -> dict[str, Any]:
    """Return effective seats + features for a tenant subscription."""
    sub = (
        await db.execute(select(TenantSubscription).where(TenantSubscription.tenant_id == tenant_id))
    ).scalar_one_or_none()
    if not sub:
        return {
            "subscription": None,
            "plan": None,
            "plan_version": None,
            "max_users": 0,
            "features_included": {},
        }
    plan = await db.get(PlatformPlan, sub.plan_id)
    version: PlatformPlanVersion | None = None
    if sub.plan_version_id:
        version = await db.get(PlatformPlanVersion, sub.plan_version_id)
    if version is None and plan is not None:
        version = await get_published_version(db, plan)

    max_users = 0
    features: dict[str, Any] = {}
    if sub.seat_limit_override is not None and int(sub.seat_limit_override) > 0:
        max_users = int(sub.seat_limit_override)
    elif version is not None and int(version.max_users or 0) > 0:
        max_users = int(version.max_users)
    elif plan is not None:
        max_users = int(plan.max_users or 0)

    if version and isinstance(version.features_included, dict):
        features = dict(version.features_included)
    elif plan and isinstance(plan.features_included, dict):
        features = dict(plan.features_included)

    return {
        "subscription": sub,
        "plan": plan,
        "plan_version": version,
        "max_users": max_users,
        "features_included": features,
    }


def apply_plan_entitlements(
    tenant: Tenant,
    plan: PlatformPlan,
    plan_version: PlatformPlanVersion | None = None,
    *,
    overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Merge plan-owned feature keys into tenant.feature_flags (in-memory; caller flushes).

    Preserves non-plan tenant flags. Always sets commercial_freemium_v1 for freemium plan codes.
    """
    flags = dict(tenant.feature_flags) if isinstance(tenant.feature_flags, dict) else {}
    source = {}
    if plan_version and isinstance(plan_version.features_included, dict):
        source = dict(plan_version.features_included)
    elif isinstance(plan.features_included, dict):
        source = dict(plan.features_included)

    for key in PLAN_MANAGED_FEATURE_FLAG_KEYS:
        if key in source:
            flags[key] = bool(source[key])

    if plan.code in FREEMIUM_PLAN_CODES:
        flags["commercial_freemium_v1"] = True

    if overrides:
        for key, value in overrides.items():
            if key in PLAN_MANAGED_FEATURE_FLAG_KEYS:
                flags[key] = bool(value)

    tenant.feature_flags = normalize_feature_flags(flags) or flags
    return dict(tenant.feature_flags or {})


def plan_allows_feature(features_included: dict[str, Any] | None, key: str) -> bool:
    if not isinstance(features_included, dict):
        return True
    if key not in features_included:
        return True
    return features_included.get(key) is not False

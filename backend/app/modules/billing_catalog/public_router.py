"""Unauthenticated public pricing catalog."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import get_db
from app.models import PlatformPlan, PlatformPlanVersion
from app.modules.billing_catalog.constants import snapshot_catalog_version
from app.modules.billing_catalog.service import ensure_freemium_plans, get_published_version
from app.modules.billing_catalog.trusted_geo import resolve_visitor_country

router = APIRouter(prefix="/public", tags=["public-pricing"])


class PublicPlanPriceOut(BaseModel):
    currency: str
    price_monthly: str | None = None
    price_yearly: str | None = None


class PublicPlanOut(BaseModel):
    code: str
    display_name: str
    max_users: int
    public_blurb: str | None = None
    cta_label: str | None = None
    cta_href: str | None = None
    comparison_bullets: list[str] = Field(default_factory=list)
    price: PublicPlanPriceOut
    features: dict[str, bool] = Field(default_factory=dict)


class PublicPlansResponse(BaseModel):
    catalog_version: str
    country_code: str
    display_currency: str
    plans: list[PublicPlanOut]


def _money(value: Any) -> str | None:
    if value is None:
        return None
    return format(Decimal(str(value)), "f")


def _price_for_country(version: PlatformPlanVersion, country: str) -> PublicPlanPriceOut:
    regional = version.regional_prices_json if isinstance(version.regional_prices_json, dict) else {}
    entry = regional.get(country.upper()) if isinstance(regional, dict) else None
    if isinstance(entry, dict) and entry.get("currency"):
        return PublicPlanPriceOut(
            currency=str(entry["currency"]).upper(),
            price_monthly=_money(entry.get("price_monthly")),
            price_yearly=_money(entry.get("price_yearly")),
        )
    if country.upper() == "BD":
        return PublicPlanPriceOut(
            currency="BDT",
            price_monthly=_money(version.price_monthly_bdt),
            price_yearly=_money(version.price_yearly_bdt),
        )
    return PublicPlanPriceOut(
        currency="USD",
        price_monthly=_money(version.price_monthly_usd),
        price_yearly=_money(version.price_yearly_usd),
    )


@router.get("/plans", response_model=PublicPlansResponse)
async def list_public_plans(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> PublicPlansResponse:
    response.headers["Cache-Control"] = "private, no-store"
    settings = get_settings()
    country = resolve_visitor_country(request)

    if settings.freemium_catalog_enabled:
        await ensure_freemium_plans(db)
        await db.commit()

    rows = (
        await db.execute(
            select(PlatformPlan)
            .where(PlatformPlan.is_active.is_(True), PlatformPlan.is_public.is_(True))
            .order_by(PlatformPlan.sort_order.asc(), PlatformPlan.id.asc())
        )
    ).scalars().all()

    plans_out: list[PublicPlanOut] = []
    for plan in rows:
        version = await get_published_version(db, plan)
        if version is None or not version.is_public or version.status != "published":
            continue
        features_src = version.features_included if isinstance(version.features_included, dict) else {}
        # Never leak Lemon variant IDs or draft fields.
        features = {k: bool(v) for k, v in features_src.items() if isinstance(k, str)}
        bullets = [str(b) for b in (version.comparison_bullets or []) if b is not None]
        price = _price_for_country(version, country)
        plans_out.append(
            PublicPlanOut(
                code=plan.code,
                display_name=version.display_name or plan.name,
                max_users=int(version.max_users or plan.max_users or 0),
                public_blurb=version.public_blurb,
                cta_label=version.cta_label,
                cta_href=version.cta_href,
                comparison_bullets=bullets,
                price=price,
                features=features,
            )
        )

    display_currency = "BDT" if country.upper() == "BD" else "USD"
    if plans_out:
        display_currency = plans_out[0].price.currency

    return PublicPlansResponse(
        catalog_version=snapshot_catalog_version(),
        country_code=country.upper(),
        display_currency=display_currency,
        plans=plans_out,
    )


@router.get("/legal-packs/status")
async def public_legal_pack_status(
    response: Response,
    country_code: str = "",
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Which legal pack applies to a signup country (read-only; no draft details)."""
    from app.modules.billing_catalog.legal_packs import resolve_legal_pack

    response.headers["Cache-Control"] = "private, no-store"
    resolved = await resolve_legal_pack(db, country_code[:2] if country_code else None)
    return resolved.as_dict()

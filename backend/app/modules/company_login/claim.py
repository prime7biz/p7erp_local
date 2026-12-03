"""Atomic claim / rename of login_subdomain (unique + history)."""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Tenant
from app.models.company_login import LoginSlugHistory
from app.modules.company_login.host import company_login_urls_enabled
from app.modules.company_login.slug import (
    check_slug_status,
    filter_available_suggestions,
    normalize_slug,
    suggest_from_company_name,
    validate_slug_format,
)

SLUG_HOLD_DAYS = 90


class SlugConflictError(Exception):
    def __init__(self, message: str, suggestions: list[str] | None = None):
        super().__init__(message)
        self.suggestions = suggestions or []


async def _conflict_suggestions(db: AsyncSession, slug: str, tenant: Tenant) -> list[str]:
    base = suggest_from_company_name(tenant.name or slug) or suggest_from_company_name(slug)
    return await filter_available_suggestions(db, base, exclude_tenant_id=tenant.id)


async def claim_login_subdomain(
    db: AsyncSession,
    tenant: Tenant,
    raw_slug: str,
    *,
    clear_requested: bool = True,
) -> str:
    """Validate and set ``tenant.login_subdomain``. Raises SlugConflictError / ValueError."""
    if not company_login_urls_enabled():
        raise ValueError("Company login URLs are disabled")
    slug = normalize_slug(raw_slug)
    fmt = validate_slug_format(slug)
    if fmt == "invalid":
        raise ValueError("Invalid login subdomain")
    if fmt == "reserved":
        raise ValueError("That login subdomain is reserved")

    if tenant.login_subdomain == slug:
        if clear_requested:
            tenant.requested_login_subdomain = None
        return slug

    status_code, _ = await check_slug_status(db, slug, exclude_tenant_id=tenant.id)
    if status_code != "available":
        suggestions = await _conflict_suggestions(db, slug, tenant)
        raise SlugConflictError("That login subdomain was just taken", suggestions=suggestions)

    try:
        async with db.begin_nested():
            tenant.login_subdomain = slug
            if clear_requested:
                tenant.requested_login_subdomain = None
            await db.flush()
    except IntegrityError as exc:
        suggestions = await _conflict_suggestions(db, slug, tenant)
        raise SlugConflictError("That login subdomain was just taken", suggestions=suggestions) from exc
    return slug


async def store_requested_login_subdomain(tenant: Tenant, raw_slug: str | None) -> str | None:
    """Pending factory: store preferred slug only (non-unique). Returns normalized or None."""
    if not company_login_urls_enabled():
        tenant.requested_login_subdomain = None
        return None
    if not raw_slug or not str(raw_slug).strip():
        tenant.requested_login_subdomain = None
        return None
    slug = normalize_slug(raw_slug)
    fmt = validate_slug_format(slug)
    if fmt is not None:
        raise ValueError("Invalid or reserved login subdomain")
    tenant.requested_login_subdomain = slug
    # Never claim unique login_subdomain for pending factories.
    return slug


async def rename_login_subdomain(db: AsyncSession, tenant: Tenant, raw_slug: str) -> str:
    """Claim a new slug and hold the old one for 90 days (released_at NULL until expiry job)."""
    if not company_login_urls_enabled():
        raise ValueError("Company login URLs are disabled")
    old = (tenant.login_subdomain or "").strip().lower() or None
    new_slug = await claim_login_subdomain(db, tenant, raw_slug, clear_requested=True)
    if old and old != new_slug:
        try:
            async with db.begin_nested():
                db.add(
                    LoginSlugHistory(
                        tenant_id=tenant.id,
                        slug=old,
                        held_until=datetime.utcnow() + timedelta(days=SLUG_HOLD_DAYS),
                        released_at=None,
                    )
                )
                await db.flush()
        except IntegrityError as exc:
            raise SlugConflictError("Could not hold previous subdomain") from exc
    return new_slug


def slug_conflict_http(exc: SlugConflictError) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "code": "LOGIN_SUBDOMAIN_TAKEN",
            "message": str(exc) or "That login subdomain was just taken",
            "suggestions": exc.suggestions,
        },
    )

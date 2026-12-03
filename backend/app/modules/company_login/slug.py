"""Slug normalize, reserved/brand checks, suggestions, availability."""

from __future__ import annotations

import re
from typing import Literal

from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Tenant
from app.models.company_login import LoginSlugHistory

SlugStatus = Literal["available", "taken", "reserved", "invalid"]

_SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,38}[a-z0-9])?$")
_STRIP_CORP = re.compile(
    r"\b(ltd|limited|pvt|private|inc|incorporated|llc|plc|co|company|corp|corporation|gmbh|sarl|bv)\b",
    re.IGNORECASE,
)
_NON_ALNUM = re.compile(r"[^a-z0-9]+")

RESERVED_SLUGS: frozenset[str] = frozenset(
    {
        "www",
        "api",
        "app",
        "admin",
        "platform",
        "portal",
        "login",
        "signup",
        "register",
        "static",
        "media",
        "mail",
        "ftp",
        "cdn",
        "status",
        "help",
        "support",
        "billing",
        "auth",
        "external",
        "customer",
        "financier",
        "supplier",
        "prime7",
        "prime7erp",
        "prime7biz",
        "p7",
        "p7erp",
        "docs",
        "blog",
        "www2",
        "staging",
        "dev",
        "test",
        "demo",
        "null",
        "undefined",
        "assets",
        "images",
        "files",
        "download",
        "uploads",
        "webhook",
        "webhooks",
        "oauth",
        "sso",
        "mfa",
        "health",
        "metrics",
        "internal",
        "root",
        "superadmin",
        "super-admin",
    }
)

# Competitor / brand squat protection (lowercase ASCII after normalize).
BRAND_BLOCKLIST: frozenset[str] = frozenset(
    {
        "google",
        "microsoft",
        "amazon",
        "facebook",
        "meta",
        "apple",
        "oracle",
        "sap",
        "salesforce",
        "tally",
        "akij",
        "ibos",
        "erpnext",
        "odoo",
        "netsuite",
        "quickbooks",
        "xero",
        "shopify",
        "stripe",
        "paypal",
        "whatsapp",
        "telegram",
        "linkedin",
        "twitter",
        "instagram",
        "youtube",
        "github",
        "gitlab",
        "cloudflare",
        "nginx",
        "docker",
        "kubernetes",
        "openai",
        "anthropic",
        "cursor",
    }
)


def normalize_slug(raw: str | None) -> str:
    """Lowercase, strip, collapse non-alnum to hyphens, trim hyphens."""
    s = (raw or "").strip().lower()
    s = _NON_ALNUM.sub("-", s)
    s = re.sub(r"-{2,}", "-", s).strip("-")
    return s


def validate_slug_format(slug: str) -> SlugStatus | None:
    """Return invalid/reserved status, or None if format is OK (availability not checked)."""
    if not slug or len(slug) < 3 or len(slug) > 40:
        return "invalid"
    if not _SLUG_RE.match(slug):
        return "invalid"
    if slug in RESERVED_SLUGS or slug in BRAND_BLOCKLIST:
        return "reserved"
    return None


def suggest_from_company_name(name: str, *, limit: int = 5) -> list[str]:
    """Suggest slugs: first word → first+second → first+second+third → first-2, …"""
    cleaned = _STRIP_CORP.sub(" ", name or "")
    words = [w for w in _NON_ALNUM.split(cleaned.lower()) if w]
    if not words:
        return []
    candidates: list[str] = []
    for n in range(1, min(4, len(words) + 1)):
        candidates.append("-".join(words[:n]))
    base = words[0]
    for i in range(2, 10):
        candidates.append(f"{base}-{i}")
    out: list[str] = []
    seen: set[str] = set()
    for c in candidates:
        n = normalize_slug(c)
        if not n or n in seen:
            continue
        if validate_slug_format(n) is not None:
            continue
        seen.add(n)
        out.append(n)
        if len(out) >= limit:
            break
    return out


async def release_expired_slug_holds(db: AsyncSession) -> None:
    """Set released_at on holds past held_until so they leave the partial unique index."""
    now = datetime.utcnow()
    await db.execute(
        update(LoginSlugHistory)
        .where(
            LoginSlugHistory.released_at.is_(None),
            LoginSlugHistory.held_until < now,
        )
        .values(released_at=now)
    )


async def slug_is_taken(
    db: AsyncSession,
    slug: str,
    *,
    exclude_tenant_id: int | None = None,
) -> bool:
    """True if login_subdomain is claimed or an active history hold exists (released_at IS NULL).

    Pending ``requested_login_subdomain`` does **not** block.
    """
    await release_expired_slug_holds(db)
    q = select(Tenant.id).where(Tenant.login_subdomain == slug, Tenant.deleted_at.is_(None))
    if exclude_tenant_id is not None:
        q = q.where(Tenant.id != exclude_tenant_id)
    if (await db.execute(q.limit(1))).scalar_one_or_none() is not None:
        return True
    hist = await db.execute(
        select(LoginSlugHistory.id)
        .where(LoginSlugHistory.slug == slug, LoginSlugHistory.released_at.is_(None))
        .limit(1)
    )
    return hist.scalar_one_or_none() is not None


async def check_slug_status(
    db: AsyncSession,
    raw: str | None,
    *,
    exclude_tenant_id: int | None = None,
) -> tuple[SlugStatus, list[str]]:
    slug = normalize_slug(raw)
    fmt = validate_slug_format(slug)
    if fmt is not None:
        suggestions = suggest_from_company_name(raw or slug) if fmt in ("reserved", "invalid") else []
        return fmt, suggestions
    if await slug_is_taken(db, slug, exclude_tenant_id=exclude_tenant_id):
        return "taken", suggest_from_company_name(slug)
    return "available", []


async def filter_available_suggestions(
    db: AsyncSession,
    candidates: list[str],
    *,
    exclude_tenant_id: int | None = None,
    limit: int = 5,
) -> list[str]:
    out: list[str] = []
    for c in candidates:
        status, _ = await check_slug_status(db, c, exclude_tenant_id=exclude_tenant_id)
        if status == "available":
            out.append(normalize_slug(c))
        if len(out) >= limit:
            break
    return out

"""Legal packs: map a company's country to a legal pack region (Milestone 2).

Only packs that a lawyer approved (``legal_pack_approvals.status == 'lawyer_approved'``)
are used for public signup. A draft pack falls back to the global + "other" pack.
A pack with ``signup_blocked`` (or status ``blocked``) stops public signup for that region.
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import LegalPackApproval, Tenant

PACK_BANGLADESH = "bangladesh"
PACK_INDIA = "india"
PACK_EU = "eu"
PACK_USA = "usa"
PACK_OTHER = "other"

STATUS_APPROVED = "lawyer_approved"
STATUS_BLOCKED = "blocked"

# EU member states + EEA (Iceland, Liechtenstein, Norway).
EU_EEA_COUNTRIES = frozenset(
    {
        "AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IE", "IT",
        "LV", "LT", "LU", "MT", "NL", "PL", "PT", "RO", "SK", "SI", "ES", "SE", "IS", "LI", "NO",
    }
)


def country_to_pack_region(country_code: str | None) -> str:
    """BD -> bangladesh, IN -> india, EU/EEA -> eu, US -> usa, anything else -> other."""
    cc = (country_code or "").strip().upper()[:2]
    if cc == "BD":
        return PACK_BANGLADESH
    if cc == "IN":
        return PACK_INDIA
    if cc in EU_EEA_COUNTRIES:
        return PACK_EU
    if cc == "US":
        return PACK_USA
    return PACK_OTHER


@dataclass(frozen=True)
class ResolvedLegalPack:
    country_code: str | None
    country_region: str  # region the country maps to
    pack_region: str  # pack that will actually apply (country pack if approved, else "other")
    pack_version: str | None
    country_pack_approved: bool
    signup_blocked: bool
    dpa_e_accept_allowed: bool

    def as_dict(self) -> dict:
        return {
            "country_code": self.country_code,
            "country_region": self.country_region,
            "pack_region": self.pack_region,
            "pack_version": self.pack_version,
            "country_pack_approved": self.country_pack_approved,
            "signup_blocked": self.signup_blocked,
            "dpa_e_accept_allowed": self.dpa_e_accept_allowed,
        }


async def _latest_pack(db: AsyncSession, region: str) -> LegalPackApproval | None:
    return (
        await db.execute(
            select(LegalPackApproval)
            .where(LegalPackApproval.pack_region == region)
            .order_by(LegalPackApproval.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def resolve_legal_pack(db: AsyncSession, country_code: str | None) -> ResolvedLegalPack:
    """Pick the pack for public signup. Never uses draft/blocked packs."""
    cc = (country_code or "").strip().upper()[:2] or None
    region = country_to_pack_region(cc)
    row = await _latest_pack(db, region)

    blocked = bool(row and (row.signup_blocked or row.status == STATUS_BLOCKED))
    approved = bool(row and row.status == STATUS_APPROVED and not blocked)
    if approved:
        return ResolvedLegalPack(
            country_code=cc,
            country_region=region,
            pack_region=region,
            pack_version=row.pack_version,
            country_pack_approved=True,
            signup_blocked=False,
            dpa_e_accept_allowed=bool(row.dpa_e_accept_allowed),
        )

    # Draft / missing / blocked country pack: fall back to the global "other" pack.
    other = await _latest_pack(db, PACK_OTHER) if region != PACK_OTHER else row
    other_approved = bool(other and other.status == STATUS_APPROVED and not other.signup_blocked)
    return ResolvedLegalPack(
        country_code=cc,
        country_region=region,
        pack_region=PACK_OTHER,
        pack_version=other.pack_version if other_approved else None,
        country_pack_approved=False,
        signup_blocked=blocked,
        dpa_e_accept_allowed=False,
    )


async def apply_legal_pack_to_tenant(db: AsyncSession, tenant: Tenant, country_code: str | None) -> ResolvedLegalPack:
    """Resolve the pack, refuse blocked regions, and store region + country on the tenant."""
    resolved = await resolve_legal_pack(db, country_code or tenant.country_code)
    if resolved.signup_blocked:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "SIGNUP_BLOCKED",
                "message": "Public signup is not available for this country yet.",
                "country_code": resolved.country_code,
            },
        )
    tenant.legal_pack_region = resolved.pack_region
    tenant.legal_country_code = resolved.country_code
    return resolved

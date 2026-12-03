"""Public subdomain check / resolve (no auth, rate-limited, no tenant leak)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.login_lockout import enforce_login_rate_limit
from app.common.rls import bind_session_bypass
from app.database import get_db, rls_request_scope, safe_async_session_rollback
from app.models import Tenant
from app.modules.company_login.host import company_login_urls_enabled, extract_slug_from_host
from app.modules.company_login.slug import check_slug_status, filter_available_suggestions, suggest_from_company_name

router = APIRouter(prefix="/public/subdomains", tags=["public-subdomains"])

_NOT_FOUND = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")


class SubdomainCheckResponse(BaseModel):
    status: str
    suggestions: list[str] | None = None


class SubdomainResolveResponse(BaseModel):
    tenant_name: str
    logo_url: str | None = None


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"


@router.get("/check", response_model=SubdomainCheckResponse)
async def check_subdomain(
    request: Request,
    response: Response,
    slug: str = Query(..., min_length=1, max_length=80),
    db: AsyncSession = Depends(get_db),
    _rls: None = Depends(rls_request_scope),
):
    _no_store(response)
    await enforce_login_rate_limit(request, company_key="subdomain_check", scope="subdomain_check")
    if not company_login_urls_enabled():
        # Fully inert: same shape as invalid (no leak that feature exists via taken vs reserved).
        return SubdomainCheckResponse(status="invalid", suggestions=None)
    try:
        await bind_session_bypass(db)
        status_code, suggestions = await check_slug_status(db, slug)
        if status_code == "taken":
            suggestions = await filter_available_suggestions(
                db, suggest_from_company_name(slug) or [f"{slug}-2", f"{slug}-3"]
            )
        elif status_code in ("reserved", "invalid"):
            suggestions = await filter_available_suggestions(db, suggest_from_company_name(slug))
        else:
            suggestions = None
        return SubdomainCheckResponse(
            status=status_code,
            suggestions=suggestions or None,
        )
    except Exception:
        await safe_async_session_rollback(db)
        raise HTTPException(status_code=503, detail="Unavailable") from None


@router.get("/resolve", response_model=SubdomainResolveResponse)
async def resolve_subdomain(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    _rls: None = Depends(rls_request_scope),
):
    """Resolve Host → public tenant branding. Identical 404 for missing/pending/inactive/kill-switch off."""
    _no_store(response)
    await enforce_login_rate_limit(request, company_key="subdomain_resolve", scope="subdomain_resolve")
    if not company_login_urls_enabled():
        raise _NOT_FOUND
    slug = extract_slug_from_host(request.headers.get("host"))
    if not slug:
        raise _NOT_FOUND
    try:
        await bind_session_bypass(db)
        tenant = (
            await db.execute(
                select(Tenant).where(
                    Tenant.login_subdomain == slug,
                    Tenant.is_active.is_(True),
                    Tenant.deleted_at.is_(None),
                ).limit(1)
            )
        ).scalar_one_or_none()
        if tenant is None:
            raise _NOT_FOUND
        return SubdomainResolveResponse(tenant_name=tenant.name, logo_url=tenant.logo)
    except HTTPException:
        raise
    except Exception:
        await safe_async_session_rollback(db)
        raise _NOT_FOUND from None

"""Minimal admin/manager GET/PUT for own tenant login_subdomain."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.auth import get_current_user
from app.common.tenant import require_tenant
from app.database import get_db
from app.models import Role, Tenant, User
from app.modules.audit.service import log_action
from app.modules.company_login.claim import SlugConflictError, rename_login_subdomain, slug_conflict_http
from app.modules.company_login.host import build_company_host, company_login_urls_enabled

router = APIRouter(prefix="/settings/company-login", tags=["company-login"])

_MANAGER_ROLES = frozenset({"admin", "manager", "super_admin", "superadmin", "owner"})


class CompanyLoginSlugResponse(BaseModel):
    login_subdomain: str | None = None
    host: str | None = None
    enabled: bool


class CompanyLoginSlugUpdate(BaseModel):
    login_subdomain: str = Field(min_length=3, max_length=40)


async def _require_admin_or_manager(db: AsyncSession, user: User, tenant_id: int) -> None:
    if user.tenant_id != tenant_id:
        raise HTTPException(status_code=403, detail="Tenant mismatch")
    role = (
        await db.execute(select(Role).where(Role.id == user.role_id, Role.tenant_id == tenant_id).limit(1))
    ).scalar_one_or_none()
    name = (role.name or "").lower() if role else ""
    if name in _MANAGER_ROLES or bool(getattr(user, "is_tenant_super_admin", False)):
        return
    raise HTTPException(status_code=403, detail="Admin or manager access required")


@router.get("", response_model=CompanyLoginSlugResponse)
async def get_company_login_slug(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _require_admin_or_manager(db, user, tenant.id)
    enabled = company_login_urls_enabled()
    slug = tenant.login_subdomain if enabled else None
    return CompanyLoginSlugResponse(
        login_subdomain=slug,
        host=build_company_host(slug) if slug else None,
        enabled=enabled,
    )


@router.put("", response_model=CompanyLoginSlugResponse)
async def put_company_login_slug(
    body: CompanyLoginSlugUpdate,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if not company_login_urls_enabled():
        raise HTTPException(status_code=404, detail="Not found")
    await _require_admin_or_manager(db, user, tenant.id)
    # Re-load with lock for rename.
    locked = (
        await db.execute(select(Tenant).where(Tenant.id == tenant.id).with_for_update())
    ).scalar_one()
    old_slug = (locked.login_subdomain or "").strip().lower() or None
    try:
        slug = await rename_login_subdomain(db, locked, body.login_subdomain)
    except SlugConflictError as exc:
        raise slug_conflict_http(exc) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="COMPANY_LOGIN_SUBDOMAIN_CHANGED",
        resource="company_login",
        details=f"old={old_slug or '-'} new={slug}",
    )
    return CompanyLoginSlugResponse(
        login_subdomain=slug,
        host=build_company_host(slug),
        enabled=True,
    )

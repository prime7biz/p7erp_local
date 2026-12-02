"""Platform admin: review tenant offboarding requests (never deletes data)."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Tenant, TenantOffboardingRequest
from app.modules.admin.auth import AdminContext, log_admin_action, super_only, super_or_support

router = APIRouter(prefix="/offboarding-requests", tags=["platform-admin-offboarding"])

REVIEW_STATUSES = ("approved", "rejected", "completed")


class OffboardingReview(BaseModel):
    status: str = Field(pattern="^(approved|rejected|completed)$")
    admin_notes: str | None = Field(default=None, max_length=2000)


def _out(r: TenantOffboardingRequest, tenant_name: str | None = None) -> dict:
    return {
        "id": r.id,
        "tenant_id": r.tenant_id,
        "tenant_name": tenant_name,
        "status": r.status,
        "reason": r.reason,
        "admin_notes": r.admin_notes,
        "created_at": r.created_at.isoformat() if r.created_at else None,
        "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else None,
    }


@router.get("")
async def list_offboarding_requests(
    status_filter: str | None = Query(default=None, alias="status"),
    db: AsyncSession = Depends(get_db),
    ctx: AdminContext = Depends(super_or_support),
):
    q = select(TenantOffboardingRequest, Tenant.name).join(Tenant, Tenant.id == TenantOffboardingRequest.tenant_id)
    if status_filter:
        q = q.where(TenantOffboardingRequest.status == status_filter)
    rows = (await db.execute(q.order_by(TenantOffboardingRequest.id.desc()).limit(200))).all()
    return {"items": [_out(r, name) for r, name in rows]}


@router.patch("/{request_id}")
async def review_offboarding_request(
    request_id: int,
    body: OffboardingReview,
    db: AsyncSession = Depends(get_db),
    ctx: AdminContext = Depends(super_only),
):
    """Record a decision. Closing the company data is a separate, manual, approved step."""
    r = await db.get(TenantOffboardingRequest, request_id)
    if r is None:
        raise HTTPException(status_code=404, detail="Request not found")
    r.status = body.status
    r.admin_notes = (body.admin_notes or "").strip() or None
    r.reviewed_by_admin_id = ctx.admin.id
    r.reviewed_at = datetime.utcnow()
    await log_admin_action(
        db,
        admin_id=ctx.admin.id,
        action="TENANT_OFFBOARDING_REVIEWED",
        target_tenant_id=r.tenant_id,
        resource="tenant_offboarding",
        details=f"request:{r.id}:{body.status}",
    )
    await db.commit()
    return _out(r)

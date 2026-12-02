"""Tenant data export + offboarding request endpoints (mounted under /api/v1/settings)."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.auth import get_current_user, verify_password
from app.common.authz import ensure_user_is_tenant_admin
from app.common.permissions import explicit_permission_granted
from app.common.storage import get_media_root
from app.common.tenant import require_tenant
from app.config import get_settings
from app.database import get_db
from app.models import Role, Tenant, TenantDataExportJob, TenantOffboardingRequest, User
from app.modules.audit.service import log_action
from app.modules.tenant_data_export.service import path_inside_dir

logger = logging.getLogger(__name__)

router = APIRouter(tags=["settings-data-export"])

ACTIVE_JOB_STATUSES = ("pending", "running")


class DataExportCreate(BaseModel):
    password: str = Field(min_length=1, max_length=256)


class OffboardingCreate(BaseModel):
    password: str = Field(min_length=1, max_length=256)
    company_code: str = Field(min_length=1, max_length=32)
    reason: str | None = Field(default=None, max_length=1000)


def _job_out(job: TenantDataExportJob) -> dict:
    return {
        "id": job.id,
        "status": job.status,
        "file_name": job.file_name,
        "byte_size": job.byte_size,
        "include_hr_sensitive": job.include_hr_sensitive,
        "error_message": job.error_message,
        "expires_at": job.expires_at.isoformat() if job.expires_at else None,
        "downloaded_at": job.downloaded_at.isoformat() if job.downloaded_at else None,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "ready": job.status == "ready",
    }


def _same_tenant(user: User, tenant: Tenant) -> None:
    if user.tenant_id != tenant.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant mismatch")


async def _confirm_password(user: User, password: str) -> None:
    if not user.password_hash or not await verify_password(password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Password is incorrect")


@router.post("/data-exports", status_code=status.HTTP_202_ACCEPTED)
async def create_data_export(
    body: DataExportCreate,
    tenant: Annotated[Tenant, Depends(require_tenant)],
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    _same_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    await _confirm_password(user, body.password)

    # Serialise requests per tenant so the limits below cannot be raced.
    await db.execute(select(Tenant.id).where(Tenant.id == tenant.id).with_for_update())
    active = (
        await db.execute(
            select(func.count())
            .select_from(TenantDataExportJob)
            .where(TenantDataExportJob.tenant_id == tenant.id, TenantDataExportJob.status.in_(ACTIVE_JOB_STATUSES))
        )
    ).scalar_one()
    if int(active or 0) >= 1:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="An export is already running")
    since = datetime.utcnow() - timedelta(hours=24)
    today = (
        await db.execute(
            select(func.count())
            .select_from(TenantDataExportJob)
            .where(TenantDataExportJob.tenant_id == tenant.id, TenantDataExportJob.created_at >= since)
        )
    ).scalar_one()
    if int(today or 0) >= int(get_settings().freemium_data_export_max_per_day):
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Daily export limit reached")

    role = await db.get(Role, user.role_id)
    allow_payroll = explicit_permission_granted(role=role, permission_key="hr.payroll.manage")
    allow_identity = explicit_permission_granted(role=role, permission_key="hr.identity.manage")
    job = TenantDataExportJob(
        tenant_id=tenant.id,
        requested_by_user_id=user.id,
        status="pending",
        include_hr_sensitive=bool(allow_payroll or allow_identity),
        manifest_json={"allow_hr_payroll": allow_payroll, "allow_hr_identity": allow_identity},
    )
    db.add(job)
    await db.flush()
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="TENANT_DATA_EXPORT_REQUESTED",
        resource="tenant_data_export",
        details=f"job:{job.id}",
    )
    await db.commit()

    try:
        from app.workers.data_export_worker import build_tenant_export_task

        build_tenant_export_task.delay(job.id)
    except Exception:  # noqa: BLE001 - queue down: fail the job so it cannot block the tenant forever
        logger.warning("could not queue export job %s", job.id, exc_info=True)
        job.status = "failed"
        job.error_message = "queue_unavailable"
        await db.commit()
    return _job_out(job)


@router.get("/data-exports")
async def list_data_exports(
    tenant: Annotated[Tenant, Depends(require_tenant)],
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    _same_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    rows = (
        await db.execute(
            select(TenantDataExportJob)
            .where(TenantDataExportJob.tenant_id == tenant.id)
            .order_by(TenantDataExportJob.id.desc())
            .limit(50)
        )
    ).scalars().all()
    return {"items": [_job_out(j) for j in rows]}


async def _get_job(db: AsyncSession, tenant: Tenant, job_id: int) -> TenantDataExportJob:
    job = (
        await db.execute(
            select(TenantDataExportJob).where(TenantDataExportJob.id == job_id, TenantDataExportJob.tenant_id == tenant.id)
        )
    ).scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Export not found")
    return job


@router.get("/data-exports/{job_id}")
async def get_data_export(
    job_id: int,
    tenant: Annotated[Tenant, Depends(require_tenant)],
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    _same_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    return _job_out(await _get_job(db, tenant, job_id))


@router.get("/data-exports/{job_id}/download")
async def download_data_export(
    job_id: int,
    tenant: Annotated[Tenant, Depends(require_tenant)],
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    _same_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    job = await _get_job(db, tenant, job_id)
    if job.status != "ready" or not job.storage_path:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Export is not ready")
    if job.expires_at is not None and job.expires_at <= datetime.utcnow():
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="Export has expired")
    root = get_media_root().resolve()
    tenant_exports_dir = (root / str(tenant.id) / "tenant_exports").resolve()
    path = (root / job.storage_path).resolve()
    # File must live in this tenant's export folder (is_relative_to, not fragile startswith).
    if (
        not path_inside_dir(path, tenant_exports_dir)
        or path.parent != tenant_exports_dir
        or not path.is_file()
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Export not found")
    data = path.read_bytes()
    job.downloaded_at = datetime.utcnow()
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="TENANT_DATA_EXPORT_DOWNLOADED",
        resource="tenant_data_export",
        details=f"job:{job.id}",
    )
    await db.commit()
    return Response(
        content=data,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{job.file_name or "export.zip"}"',
            "Cache-Control": "private, no-store",
        },
    )


def _offboarding_out(req: TenantOffboardingRequest) -> dict:
    return {
        "id": req.id,
        "status": req.status,
        "reason": req.reason,
        "admin_notes": req.admin_notes,
        "created_at": req.created_at.isoformat() if req.created_at else None,
    }


@router.get("/offboarding-requests")
async def list_offboarding_requests(
    tenant: Annotated[Tenant, Depends(require_tenant)],
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    _same_tenant(user, tenant)
    await ensure_user_is_tenant_admin(db, user, tenant.id)
    rows = (
        await db.execute(
            select(TenantOffboardingRequest)
            .where(TenantOffboardingRequest.tenant_id == tenant.id)
            .order_by(TenantOffboardingRequest.id.desc())
            .limit(20)
        )
    ).scalars().all()
    return {"items": [_offboarding_out(r) for r in rows]}


@router.post("/offboarding-requests", status_code=status.HTTP_201_CREATED)
async def create_offboarding_request(
    body: OffboardingCreate,
    tenant: Annotated[Tenant, Depends(require_tenant)],
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict:
    """Owner asks to close the company. This only records a request: nothing is deleted."""
    _same_tenant(user, tenant)
    if not bool(getattr(user, "is_tenant_super_admin", False)):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the company owner can request offboarding")
    await _confirm_password(user, body.password)
    typed = body.company_code.strip().lower()
    if not tenant.company_code or typed != tenant.company_code.strip().lower():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Company code does not match")

    await db.execute(select(Tenant.id).where(Tenant.id == tenant.id).with_for_update())
    existing = (
        await db.execute(
            select(TenantOffboardingRequest).where(
                TenantOffboardingRequest.tenant_id == tenant.id, TenantOffboardingRequest.status == "pending"
            )
        )
    ).scalars().first()
    if existing is not None:
        return {**_offboarding_out(existing), "already_requested": True}
    req = TenantOffboardingRequest(
        tenant_id=tenant.id,
        requested_by_user_id=user.id,
        status="pending",
        confirmation_company_code=tenant.company_code,
        reason=(body.reason or "").strip() or None,
    )
    db.add(req)
    await db.flush()
    await log_action(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="TENANT_OFFBOARDING_REQUESTED",
        resource="tenant_offboarding",
        details=f"request:{req.id}",
    )
    await db.commit()
    return {**_offboarding_out(req), "already_requested": False}

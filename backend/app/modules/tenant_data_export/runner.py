"""Run one export job (used by the Celery worker and by tests) + expire old exports."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.rls import bind_session_bypass, bind_session_tenant
from app.config import get_settings
from app.common.storage import get_media_root
from app.database import safe_async_session_rollback
from app.models import TenantDataExportJob
from app.modules.tenant_data_export.service import build_export_zip, export_directory, new_private_file_name

logger = logging.getLogger(__name__)


async def process_export_job(db: AsyncSession, job_id: int) -> str:
    """Build the ZIP for a pending job. Returns the final status. Never raises."""
    await bind_session_bypass(db)
    job = (
        await db.execute(select(TenantDataExportJob).where(TenantDataExportJob.id == job_id).with_for_update())
    ).scalar_one_or_none()
    if job is None or job.status != "pending":
        return "skipped"
    tenant_id = job.tenant_id
    manifest_in = job.manifest_json if isinstance(job.manifest_json, dict) else {}
    allow_payroll = bool(manifest_in.get("allow_hr_payroll"))
    allow_identity = bool(manifest_in.get("allow_hr_identity"))
    job.status = "running"
    await db.commit()
    try:
        await bind_session_tenant(db, tenant_id)
        name = new_private_file_name()
        target = export_directory(tenant_id) / name
        manifest = await build_export_zip(
            db,
            tenant_id=tenant_id,
            target_path=target,
            allow_hr_payroll=allow_payroll,
            allow_hr_identity=allow_identity,
        )
        job = await db.get(TenantDataExportJob, job_id)
        job.status = "ready"
        job.storage_path = str(target.relative_to(get_media_root()))
        job.file_name = f"p7erp-data-export-{datetime.utcnow().strftime('%Y%m%d')}.zip"
        job.byte_size = target.stat().st_size
        job.manifest_json = manifest
        job.expires_at = datetime.utcnow() + timedelta(hours=int(get_settings().freemium_data_export_ttl_hours))
        await db.commit()
        return "ready"
    except Exception as exc:  # noqa: BLE001 - fail closed: mark failed, keep nothing half-written
        logger.exception("tenant data export failed job_id=%s", job_id)
        await safe_async_session_rollback(db)
        try:
            job = await db.get(TenantDataExportJob, job_id)
            if job is not None:
                job.status = "failed"
                job.error_message = type(exc).__name__
                await db.commit()
        except Exception:  # noqa: BLE001
            await safe_async_session_rollback(db)
        return "failed"


async def expire_old_exports(db: AsyncSession) -> int:
    """Delete expired ZIP files (the job row stays for audit, status becomes 'expired')."""
    await bind_session_bypass(db)
    now = datetime.utcnow()
    rows = (
        await db.execute(
            select(TenantDataExportJob).where(TenantDataExportJob.status == "ready", TenantDataExportJob.expires_at <= now)
        )
    ).scalars().all()
    for job in rows:
        if job.storage_path:
            try:
                from app.modules.tenant_data_export.service import path_inside_dir

                root = get_media_root().resolve()
                path = (root / job.storage_path).resolve()
                if path_inside_dir(path, root) and path.is_file():
                    Path(path).unlink(missing_ok=True)
            except OSError:
                logger.warning("could not delete export file job_id=%s", job.id)
        job.status = "expired"
        job.storage_path = None
    await db.commit()
    return len(rows)

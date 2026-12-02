"""Celery: governed AI exception scan + owner-brief precompute.

- ``governed_ai.exception_scan_daily``: detectors + optional manager digest (confirm still required).
- ``governed_ai.owner_brief_precompute_daily``: rules-only brief into cache (Wave 2); send still needs
  ``POST /governed-ai/owner-brief/send``. Fail closed per tenant.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import text

from app.common.business_date import today_local
from app.common.celery_app import celery_app
from app.common.rls import bind_session_tenant
from app.common.tenant_feature_keys import is_ai_exception_agents_enabled
from app.database import AsyncSessionLocal, safe_async_session_rollback
from app.models import Tenant
from app.workers.async_runner import run_async
from app.workers.tenant_rows import active_tenant_rows

logger = logging.getLogger(__name__)
STATEMENT_TIMEOUT = "120s"


async def run_tenant(db, tenant_id: int) -> dict[str, Any]:
    from app.modules.governed_ai.scan_service import scan_tenant

    await bind_session_tenant(db, tenant_id)
    await db.execute(text(f"SET LOCAL statement_timeout = '{STATEMENT_TIMEOUT}'"))
    tenant = await db.get(Tenant, tenant_id)
    if not tenant:
        return {"tenant_id": tenant_id, "skipped": True, "reason": "missing"}
    return await scan_tenant(db, tenant)


async def run_all() -> dict[str, Any]:
    summary = {"tenants": 0, "scanned": 0, "digests": 0, "errors": 0}
    async with AsyncSessionLocal() as db:
        rows = await active_tenant_rows(db)
    for tenant_id, flags in rows:
        summary["tenants"] += 1
        if not is_ai_exception_agents_enabled(flags):
            continue
        async with AsyncSessionLocal() as db:
            try:
                out = await run_tenant(db, tenant_id)
                await db.commit()
                if not out.get("skipped"):
                    summary["scanned"] += 1
                if out.get("digest_sent"):
                    summary["digests"] += 1
            except Exception:
                summary["errors"] += 1
                logger.exception("governed_ai_exception_scan_failed tenant=%s", tenant_id)
                await safe_async_session_rollback(db)
    return summary


@celery_app.task(name="governed_ai.exception_scan_daily")
def exception_scan_daily() -> dict[str, Any]:
    return run_async(run_all())


async def run_owner_brief_tenant(db, tenant_id: int) -> dict[str, Any]:
    from app.modules.governed_ai.owner_brief_precompute import precompute_owner_brief

    await bind_session_tenant(db, tenant_id)
    await db.execute(text(f"SET LOCAL statement_timeout = '{STATEMENT_TIMEOUT}'"))
    tenant = await db.get(Tenant, tenant_id)
    if not tenant:
        return {"tenant_id": tenant_id, "skipped": True, "reason": "missing"}
    as_of = today_local(tenant)
    return await precompute_owner_brief(db, tenant, as_of=as_of)


async def run_owner_brief_all() -> dict[str, Any]:
    summary = {"tenants": 0, "cached": 0, "skipped": 0, "errors": 0}
    async with AsyncSessionLocal() as db:
        rows = await active_tenant_rows(db)
    for tenant_id, flags in rows:
        summary["tenants"] += 1
        if not is_ai_exception_agents_enabled(flags):
            summary["skipped"] += 1
            continue
        async with AsyncSessionLocal() as db:
            try:
                out = await run_owner_brief_tenant(db, tenant_id)
                await db.commit()
                if out.get("cached"):
                    summary["cached"] += 1
                else:
                    summary["skipped"] += 1
            except Exception:
                summary["errors"] += 1
                logger.exception("governed_ai_owner_brief_precompute_failed tenant=%s", tenant_id)
                await safe_async_session_rollback(db)
    return summary


@celery_app.task(name="governed_ai.owner_brief_precompute_daily")
def owner_brief_precompute_daily() -> dict[str, Any]:
    return run_async(run_owner_brief_all())

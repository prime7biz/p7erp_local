"""Celery: re-embed stale AI chunks + per-document knowledge embedding (no ERP writes)."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from sqlalchemy import text

from app.common.celery_app import celery_app
from app.common.rls import bind_session_tenant
from app.database import AsyncSessionLocal, safe_async_session_rollback
from app.workers.async_runner import run_async
from app.workers.tenant_rows import active_tenant_rows

logger = logging.getLogger(__name__)
STATEMENT_TIMEOUT = "120s"
BATCH_SIZE = 100


async def run_tenant(db, tenant_id: int) -> dict[str, Any]:
    from app.modules.ai_tool.retrieval.index_manager import reindex_stale

    await bind_session_tenant(db, tenant_id)
    await db.execute(text(f"SET LOCAL statement_timeout = '{STATEMENT_TIMEOUT}'"))
    reindexed = await reindex_stale(db, tenant_id=tenant_id, batch_size=BATCH_SIZE)
    return {"tenant_id": tenant_id, "reindexed": reindexed}


async def run_all() -> dict[str, Any]:
    summary = {"tenants": 0, "reindexed": 0, "errors": 0}
    async with AsyncSessionLocal() as db:
        rows = await active_tenant_rows(db)
    for tenant_id, _flags in rows:
        summary["tenants"] += 1
        async with AsyncSessionLocal() as db:
            try:
                out = await run_tenant(db, tenant_id)
                await db.commit()
                summary["reindexed"] += int(out.get("reindexed") or 0)
            except Exception:
                summary["errors"] += 1
                logger.exception("ai_embedding_reindex_failed tenant=%s", tenant_id)
                await safe_async_session_rollback(db)
    return summary


@celery_app.task(name="ai.embedding_reindex_stale")
def embedding_reindex_stale() -> dict[str, Any]:
    return run_async(run_all())


async def _embed_one_document(
    db,
    *,
    tenant_id: int,
    document_id: int,
    job_id: int | None,
) -> dict[str, Any]:
    from app.models.ai_tool import AiIngestionJob
    from app.modules.ai_tool.retrieval.index_manager import embed_knowledge_document

    await bind_session_tenant(db, tenant_id)
    await db.execute(text(f"SET LOCAL statement_timeout = '{STATEMENT_TIMEOUT}'"))
    job = None
    if job_id is not None:
        job = await db.get(AiIngestionJob, job_id)
        if job is not None and job.tenant_id == tenant_id:
            job.status = "running"
            job.started_at = datetime.utcnow()
            await db.flush()
    try:
        count = await embed_knowledge_document(db, tenant_id=tenant_id, document_id=document_id)
        if job is not None and job.tenant_id == tenant_id:
            job.status = "completed"
            job.completed_at = datetime.utcnow()
            job.chunks_processed = count
            await db.flush()
        return {"tenant_id": tenant_id, "document_id": document_id, "embedded": count}
    except Exception:
        if job is not None and job.tenant_id == tenant_id:
            job.status = "failed"
            job.completed_at = datetime.utcnow()
            await db.flush()
        raise


async def run_knowledge_embed_document(
    tenant_id: int,
    document_id: int,
    job_id: int | None = None,
) -> dict[str, Any]:
    async with AsyncSessionLocal() as db:
        try:
            out = await _embed_one_document(
                db, tenant_id=tenant_id, document_id=document_id, job_id=job_id
            )
            await db.commit()
            return out
        except Exception:
            logger.exception(
                "knowledge_embed_document_failed tenant=%s document_id=%s",
                tenant_id,
                document_id,
            )
            await safe_async_session_rollback(db)
            raise


@celery_app.task(name="ai.knowledge_embed_document")
def knowledge_embed_document(
    tenant_id: int,
    document_id: int,
    job_id: int | None = None,
) -> dict[str, Any]:
    """P2-13: embed one tenant knowledge document after upload."""
    return run_async(run_knowledge_embed_document(tenant_id, document_id, job_id))

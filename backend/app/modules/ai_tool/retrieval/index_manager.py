"""Stale flags, re-embedding, cleanup for ai_embedding_chunks."""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ai_tool import AiEmbeddingChunk
from app.modules.ai_tool.retrieval.embeddings import MODEL_NAME, embed_texts
from app.modules.ai_tool.retrieval.ingestion import EmbeddingChunkingAdapter
from app.modules.ai_tool.retrieval.source_registry import SOURCE_REGISTRY, permission_key_for_module

ERP_RECORD_VISIBILITY = "internal"


async def mark_stale(
    db: AsyncSession,
    *,
    tenant_id: int,
    source_type: str,
    source_ref: str,
) -> None:
    await db.execute(
        update(AiEmbeddingChunk)
        .where(
            AiEmbeddingChunk.tenant_id == tenant_id,
            AiEmbeddingChunk.source_type == source_type,
            AiEmbeddingChunk.source_ref == source_ref,
        )
        .values(is_stale=True)
    )


async def reindex_stale(db: AsyncSession, *, tenant_id: int, batch_size: int = 100) -> int:
    """Re-embed rows marked stale using existing content_text."""
    q = await db.scalars(
        select(AiEmbeddingChunk)
        .where(AiEmbeddingChunk.tenant_id == tenant_id, AiEmbeddingChunk.is_stale.is_(True))
        .limit(batch_size)
    )
    rows = list(q.all())
    if not rows:
        return 0
    texts = [r.content_text for r in rows]
    vectors = embed_texts(texts)
    now = datetime.utcnow()
    for row, vec in zip(rows, vectors):
        row.embedding = vec
        row.is_stale = False
        if not row.permission_key:
            row.permission_key = permission_key_for_module(row.source_module)
        row.indexed_at = now
        row.embedding_model = MODEL_NAME
    await db.flush()
    return len(rows)


async def cleanup_orphaned(db: AsyncSession, *, tenant_id: int, older_than_days: int = 90) -> int:
    cutoff = datetime.utcnow() - timedelta(days=older_than_days)
    res = await db.execute(
        delete(AiEmbeddingChunk).where(
            AiEmbeddingChunk.tenant_id == tenant_id,
            AiEmbeddingChunk.indexed_at < cutoff,
            AiEmbeddingChunk.is_stale.is_(True),
        )
    )
    return int(res.rowcount or 0)


async def embed_knowledge_document(
    db: AsyncSession,
    *,
    tenant_id: int,
    document_id: int,
) -> int:
    """P2-13: upsert ``sop_text`` embedding chunks from one tenant knowledge document."""
    from app.models.ai_tool import AiKnowledgeChunk, AiKnowledgeDocument

    doc = await db.get(AiKnowledgeDocument, document_id)
    if doc is None or doc.tenant_id != tenant_id or not doc.is_active:
        return 0
    source_type = "sop_text"
    source_ref = f"sop:{doc.document_code}"
    await db.execute(
        delete(AiEmbeddingChunk).where(
            AiEmbeddingChunk.tenant_id == tenant_id,
            AiEmbeddingChunk.source_type == source_type,
            AiEmbeddingChunk.source_ref == source_ref,
        )
    )
    chunks = list(
        (
            await db.execute(
                select(AiKnowledgeChunk)
                .where(AiKnowledgeChunk.document_id == doc.id, AiKnowledgeChunk.tenant_id == tenant_id)
                .order_by(AiKnowledgeChunk.chunk_index, AiKnowledgeChunk.id)
                .limit(200)
            )
        )
        .scalars()
        .all()
    )
    if not chunks:
        return 0
    texts = [(c.content_text or "").strip() for c in chunks]
    texts = [t for t in texts if len(t) >= 8]
    if not texts:
        return 0
    vectors = embed_texts(texts)
    now = datetime.utcnow()
    permission_key = doc.permission_key or permission_key_for_module("knowledge")
    for idx, (text, vec) in enumerate(zip(texts, vectors)):
        db.add(
            AiEmbeddingChunk(
                tenant_id=tenant_id,
                source_type=source_type,
                source_ref=source_ref,
                source_module="knowledge",
                chunk_index=idx,
                content_text=text,
                heading=None,
                embedding=vec,
                document_type=doc.doc_type,
                order_id=None,
                style_id=None,
                date_reference=None,
                metadata_json={"document_type": "sop", "document_code": doc.document_code},
                token_count=max(1, len(text.split())),
                embedding_model=MODEL_NAME,
                is_stale=False,
                indexed_at=now,
                source_updated_at=now,
                permission_key=permission_key,
                visibility=doc.visibility or ERP_RECORD_VISIBILITY,
            )
        )
    await db.flush()
    return len(texts)


async def full_reindex_source_type(db: AsyncSession, *, tenant_id: int, source_type: str) -> int:
    """Replace all chunks for a source_type from SOURCE_REGISTRY."""
    source = SOURCE_REGISTRY.get(source_type)
    if not source:
        return 0
    await db.execute(
        delete(AiEmbeddingChunk).where(
            AiEmbeddingChunk.tenant_id == tenant_id,
            AiEmbeddingChunk.source_type == source_type,
        )
    )
    records = await source.fetch_fn(db, tenant_id)
    chunker = EmbeddingChunkingAdapter()
    now = datetime.utcnow()
    count = 0
    for rec in records:
        text = rec.get("text") or ""
        if len(text.strip()) < 8:
            continue
        chunks = chunker.chunk(text)
        if not chunks:
            continue
        permission_key = rec.get("permission_key") or permission_key_for_module(source.source_module)
        visibility = rec.get("visibility") or ERP_RECORD_VISIBILITY
        vectors = embed_texts([c["content_text"] for c in chunks])
        for idx, (ch, vec) in enumerate(zip(chunks, vectors)):
            db.add(
                AiEmbeddingChunk(
                    tenant_id=tenant_id,
                    source_type=source_type,
                    source_ref=str(rec["source_ref"]),
                    source_module=source.source_module,
                    chunk_index=idx,
                    content_text=ch["content_text"],
                    heading=ch.get("heading"),
                    embedding=vec,
                    document_type=rec.get("metadata", {}).get("document_type"),
                    order_id=rec.get("order_id"),
                    style_id=rec.get("style_id"),
                    date_reference=rec.get("date_reference"),
                    metadata_json=rec.get("metadata") or {},
                    token_count=ch.get("token_count"),
                    embedding_model=MODEL_NAME,
                    is_stale=False,
                    indexed_at=now,
                    source_updated_at=now,
                    permission_key=permission_key,
                    visibility=visibility,
                )
            )
            count += 1
    await db.flush()
    return count

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AiKnowledgeChunk, User
from app.modules.ai_tool import audit, repository
from app.modules.ai_tool.authz import get_role_name, has_tool_permission
from app.modules.ai_tool.retrieval.adapters import SqlKeywordRetrievalAdapter
from app.modules.ai_tool.retrieval.ingestion import IngestionDocument, SimpleTextChunkingAdapter
from app.modules.ai_tool.schemas import (
    AiKnowledgeDocumentResponse,
    AiKnowledgeQueryResponse,
    AiKnowledgeSourceReference,
    AiKnowledgeUploadResponse,
)

_ALLOWED_DOC_TYPES = frozenset({"sop", "manual", "policy", "buyer_requirement", "erp_help", "custom"})
_DOC_CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9_-]{2,62}$")
_KNOWLEDGE_MANAGERS = frozenset({"admin", "manager", "owner", "super_admin", "superadmin"})
_TEXT_FILE_EXTS = (".txt", ".md", ".markdown")
_PDF_EXTS = (".pdf",)
_TEXT_CONTENT_TYPES = frozenset({"text/plain", "text/markdown", "text/x-markdown", "application/octet-stream", ""})
_PDF_CONTENT_TYPES = frozenset({"application/pdf", "application/x-pdf"})
_MAX_TEXT_UPLOAD_BYTES = 1_000_000


def _decode_pdf_literal(raw: bytes) -> str:
    """Decode a PDF literal string (``(...)``) with basic escape handling."""
    out = bytearray()
    i = 0
    while i < len(raw):
        b = raw[i]
        if b == 0x5C and i + 1 < len(raw):  # backslash
            nxt = raw[i + 1]
            mapping = {ord("n"): 10, ord("r"): 13, ord("t"): 9, ord("b"): 8, ord("f"): 12}
            if nxt in mapping:
                out.append(mapping[nxt])
                i += 2
                continue
            if nxt in (ord("("), ord(")"), ord("\\")):
                out.append(nxt)
                i += 2
                continue
            # Octal escape \ddd
            octal = bytearray()
            j = i + 1
            while j < len(raw) and len(octal) < 3 and 0x30 <= raw[j] <= 0x37:
                octal.append(raw[j])
                j += 1
            if octal:
                out.append(int(octal.decode("ascii"), 8) & 0xFF)
                i = j
                continue
            i += 2
            continue
        out.append(b)
        i += 1
    return out.decode("latin-1", errors="replace")


def extract_text_from_pdf_bytes(data: bytes) -> str:
    """Best-effort text extraction for simple text PDFs (no new dependency).

    Prefers ``pypdf`` when installed; otherwise pulls literal strings from content streams.
    Scanned/image-only PDFs return empty (caller surfaces a clear error).
    """
    try:
        from pypdf import PdfReader  # type: ignore[import-not-found]
        from io import BytesIO

        reader = PdfReader(BytesIO(data))
        parts: list[str] = []
        for page in reader.pages[:50]:
            try:
                parts.append(page.extract_text() or "")
            except Exception:  # noqa: BLE001 - page failures should not abort the upload
                continue
        text = "\n".join(parts).strip()
        if text:
            return text
    except Exception:  # noqa: BLE001 - optional dependency / parse errors fall through
        pass

    # Stdlib fallback: collect PDF literal strings `(...)` near text-showing operators.
    chunks: list[str] = []
    i = 0
    n = len(data)
    while i < n:
        if data[i] == 0x28:  # '('
            i += 1
            start = i
            depth = 1
            while i < n and depth:
                if data[i] == 0x5C and i + 1 < n:
                    i += 2
                    continue
                if data[i] == 0x28:
                    depth += 1
                elif data[i] == 0x29:
                    depth -= 1
                    if depth == 0:
                        break
                i += 1
            lit = _decode_pdf_literal(data[start:i])
            if lit.strip():
                chunks.append(lit)
        i += 1
    # Keep only chunks that look like human text (letters/digits), drop font noise.
    kept = [c for c in chunks if sum(ch.isalnum() for ch in c) >= 3]
    return "\n".join(kept).strip()


def extract_plain_text_from_upload(
    *,
    filename: str | None,
    content_type: str | None,
    data: bytes,
) -> str:
    """P2-13: accept UTF-8 .txt/.md or text-extractable PDF. Raises HTTPException on reject."""
    name = (filename or "").strip().lower()
    ct = (content_type or "").split(";")[0].strip().lower()
    is_pdf = any(name.endswith(ext) for ext in _PDF_EXTS) or ct in _PDF_CONTENT_TYPES
    is_text = any(name.endswith(ext) for ext in _TEXT_FILE_EXTS)

    if not is_pdf and not is_text:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Only .txt, .md, or .pdf files are accepted.",
        )
    if not is_pdf and ct and ct not in _TEXT_CONTENT_TYPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Only plain text, markdown, or PDF content types are accepted.",
        )
    if len(data) > _MAX_TEXT_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File too large (max {_MAX_TEXT_UPLOAD_BYTES // 1024} KB).",
        )
    if not data:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="File is empty.",
        )

    if is_pdf:
        if not data.startswith(b"%PDF"):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="File is not a valid PDF.",
            )
        text = extract_text_from_pdf_bytes(data)
        if len(text.strip()) < 20:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    "Could not read enough text from this PDF (scanned or encrypted files are not supported). "
                    "Paste the text or upload a .txt / .md file."
                ),
            )
        return text

    if b"\x00" in data[:8192]:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="File looks binary or empty. Save as UTF-8 text (.txt or .md) and try again.",
        )
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="File must be UTF-8 text.",
        ) from exc


@dataclass(slots=True)
class SeedDocument:
    code: str
    title: str
    doc_type: str
    source_area: str
    body: str
    visibility: str = "public"
    permission_key: str | None = None


SEED_GLOBAL_DOCUMENTS: list[SeedDocument] = [
    SeedDocument(
        code="SOP-ORDER-LIFECYCLE",
        title="SOP: Sales Order Lifecycle",
        doc_type="sop",
        source_area="orders",
        body=(
            "Order lifecycle SOP: Validate buyer profile, confirm price, lock delivery date, and issue internal order code. "
            "Any amendment must be recorded with reason, approver, and timestamp. Late risk must be escalated in daily standup."
        ),
    ),
    SeedDocument(
        code="MANUAL-INVENTORY-CONTROL",
        title="Manual: Inventory Control and Reorder",
        doc_type="manual",
        source_area="inventory",
        body=(
            "Inventory manual: classify A/B/C items, maintain minimum and reorder levels, review stockout risk weekly. "
            "For shortages, procurement must raise purchase request with lead time and safety stock assumptions."
        ),
    ),
    SeedDocument(
        code="POLICY-COMPLIANCE-AUDIT",
        title="Policy: Compliance and Audit Trail",
        doc_type="policy",
        source_area="compliance",
        body=(
            "Compliance policy: all approvals require identity, timestamp, and reason. AI suggestions are advisory only. "
            "No automated posting without explicit user confirmation and role permission."
        ),
    ),
    SeedDocument(
        code="BUYER-REQ-QA-PACK",
        title="Buyer Requirement: QA and Packing Checklist",
        doc_type="buyer_requirement",
        source_area="quality",
        body=(
            "Buyer requirement summary: maintain inline quality checks, final AQL verification, carton labeling standards, "
            "and shipment document completeness before gate pass."
        ),
    ),
    SeedDocument(
        code="ERP-HELP-AI-MODULE",
        title="ERP Help: AI Tool Usage Guide",
        doc_type="erp_help",
        source_area="help",
        body=(
            "AI Tool help: use summaries for operational snapshot, reports for structured KPI outputs, forecasts for projections, "
            "and knowledge queries for SOP/manual/policy answers with citations."
        ),
    ),
    SeedDocument(
        code="POLICY-FINANCE-CONTROLS",
        title="Policy: Finance Posting Controls",
        doc_type="policy",
        source_area="finance",
        body=(
            "Finance control policy: posting, reversals, and payment releases require maker-checker approval. "
            "AI outputs are advisory and cannot directly post vouchers or payments."
        ),
        visibility="restricted",
        permission_key="ai.tools.finance.read",
    ),
]


def _doc_to_schema(row) -> AiKnowledgeDocumentResponse:
    return AiKnowledgeDocumentResponse(
        id=row.id,
        tenant_id=row.tenant_id,
        document_code=row.document_code,
        title=row.title,
        doc_type=row.doc_type,
        source_area=row.source_area,
        owner_scope=row.owner_scope,
        visibility=row.visibility,
        permission_key=row.permission_key,
        version_tag=row.version_tag,
        metadata_json=row.metadata_json or {},
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


async def ensure_seed_knowledge_documents(db: AsyncSession) -> None:
    chunker = SimpleTextChunkingAdapter()
    for seed in SEED_GLOBAL_DOCUMENTS:
        existing = await repository.get_knowledge_document_by_code(db, tenant_id=None, document_code=seed.code)
        if existing:
            continue
        doc = IngestionDocument(
            tenant_id=None,
            document_code=seed.code,
            title=seed.title,
            doc_type=seed.doc_type,
            source_area=seed.source_area,
            owner_scope="global",
            visibility=seed.visibility,
            permission_key=seed.permission_key,
            version_tag="v1",
            metadata_json={"seeded": True},
            body=seed.body,
        )
        await chunker.ingest(db, doc)


async def list_knowledge_documents(
    db: AsyncSession,
    *,
    tenant_id: int,
    user: User,
    limit: int = 100,
) -> list[AiKnowledgeDocumentResponse]:
    if not await has_tool_permission(db, user, "ai.tools.knowledge.read"):
        # fallback to normal ai.read gate for existing roles
        if not await has_tool_permission(db, user, "ai.read"):
            return []
    await ensure_seed_knowledge_documents(db)
    rows = await repository.list_accessible_knowledge_documents(db, tenant_id=tenant_id, limit=limit)
    allowed: list[AiKnowledgeDocumentResponse] = []
    for row in rows:
        if row.permission_key:
            ok = await has_tool_permission(db, user, row.permission_key)
            if not ok:
                continue
        allowed.append(_doc_to_schema(row))
    return allowed


async def query_knowledge(
    db: AsyncSession,
    *,
    tenant_id: int,
    user: User,
    query: str,
    top_k: int,
    request_id: str | None,
    session_id: int | None,
    message_id: int | None,
) -> AiKnowledgeQueryResponse:
    if not await has_tool_permission(db, user, "ai.tools.knowledge.read"):
        if not await has_tool_permission(db, user, "ai.read"):
            return AiKnowledgeQueryResponse(
                answer="You are not allowed to access document knowledge sources.",
                used_sources=[],
                retrieved_from_knowledge=True,
                disclaimer="Access denied for knowledge retrieval.",
            )

    await ensure_seed_knowledge_documents(db)
    await audit.log_ai_event(
        db,
        tenant_id=tenant_id,
        user_id=user.id,
        session_id=session_id,
        message_id=message_id,
        action="RETRIEVAL_QUERY",
        request_id=request_id,
        resource="ai.knowledge",
        details=query[:500],
        details_json={"top_k": top_k},
    )

    adapter = SqlKeywordRetrievalAdapter(db=db, tenant_id=tenant_id, user=user)
    hits = await adapter.search(query, top_k=top_k)
    sources = [
        AiKnowledgeSourceReference(
            document_code=h.document_code,
            document_title=h.title,
            doc_type=h.doc_type,
            source_area=h.source_area,
            heading=h.heading,
            snippet=h.snippet,
            score=h.score,
            metadata=h.metadata,
        )
        for h in hits
    ]
    if not sources:
        answer = "I could not find a reliable match in the approved knowledge documents. Please refine the question."
    else:
        bullets = "\n".join(f"- {s.document_title}: {s.snippet}" for s in sources[:3])
        answer = (
            "Based on approved knowledge documents, here are the most relevant points:\n"
            f"{bullets}\n"
            "These are document-based references, not live ERP transactional calculations."
        )
    await audit.log_ai_event(
        db,
        tenant_id=tenant_id,
        user_id=user.id,
        session_id=session_id,
        message_id=message_id,
        action="RETRIEVAL_RESULT",
        request_id=request_id,
        resource="ai.knowledge",
        details=f"Retrieved {len(sources)} source(s)",
        details_json={"source_codes": [s.document_code for s in sources]},
    )
    return AiKnowledgeQueryResponse(
        answer=answer,
        used_sources=sources,
        retrieved_from_knowledge=True,
        disclaimer="Knowledge answers depend on indexed documents and may be outdated if source docs are not refreshed.",
    )


def build_knowledge_tool_payload(result: AiKnowledgeQueryResponse) -> dict[str, Any]:
    return {
        "retrieved_from_knowledge": result.retrieved_from_knowledge,
        "disclaimer": result.disclaimer,
        "sources": [x.model_dump() for x in result.used_sources],
    }


async def can_manage_tenant_knowledge(db: AsyncSession, user: User) -> bool:
    """Fail-closed write gate: managers, or an explicit ai.tools.knowledge.write grant."""
    role_name = await get_role_name(db, user)
    if role_name in _KNOWLEDGE_MANAGERS:
        return True
    from app.common.authz import get_user_role_scoped_to_tenant

    role = await get_user_role_scoped_to_tenant(db, user, user.tenant_id)
    perms = role.permissions if role and isinstance(role.permissions, dict) else {}
    value = perms.get("ai.tools.knowledge.write")
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes", "allow", "enabled", "write"}
    return False


def _normalize_document_code(raw: str | None, *, title: str, tenant_id: int) -> str:
    if raw:
        code = raw.strip().upper().replace(" ", "-")
        if not _DOC_CODE_RE.match(code):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="document_code must be 3–63 chars: letters, digits, _ or -",
            )
        return code
    slug = re.sub(r"[^A-Z0-9]+", "-", title.upper()).strip("-")[:40] or "DOC"
    digest = hashlib.sha1(f"{tenant_id}:{title}".encode("utf-8")).hexdigest()[:8].upper()
    return f"T-{slug}-{digest}"[:64]


async def upload_tenant_knowledge_document(
    db: AsyncSession,
    *,
    tenant_id: int,
    user: User,
    title: str,
    body: str,
    document_code: str | None,
    doc_type: str,
    source_area: str,
    version_tag: str | None,
    upload_source: str = "tenant_paste",
    source_filename: str | None = None,
) -> AiKnowledgeUploadResponse:
    if not await can_manage_tenant_knowledge(db, user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not allowed to upload knowledge documents")

    clean_type = (doc_type or "sop").strip().lower()
    if clean_type not in _ALLOWED_DOC_TYPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"doc_type must be one of: {', '.join(sorted(_ALLOWED_DOC_TYPES))}",
        )
    clean_area = (source_area or "knowledge").strip()[:64] or "knowledge"
    code = _normalize_document_code(document_code, title=title.strip(), tenant_id=tenant_id)
    text = body.strip()
    if len(text) < 20:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="body is too short")

    meta: dict[str, Any] = {
        "uploaded_by_user_id": user.id,
        "upload_source": (upload_source or "tenant_paste").strip()[:64] or "tenant_paste",
        # Short excerpt for SOP fetch fallback / audit; full text lives in knowledge chunks.
        "body": text[:4000],
    }
    if source_filename:
        meta["source_filename"] = source_filename.strip()[:255]

    chunker = SimpleTextChunkingAdapter()
    doc = IngestionDocument(
        tenant_id=tenant_id,
        document_code=code,
        title=title.strip(),
        doc_type=clean_type,
        source_area=clean_area,
        owner_scope="tenant",
        visibility="public",
        permission_key=None,
        version_tag=(version_tag or "v1").strip()[:64] or "v1",
        metadata_json=meta,
        body=text,
    )
    document_id = await chunker.ingest(db, doc)
    row = await repository.get_knowledge_document_by_id(db, document_id=document_id)
    if row is None or row.tenant_id != tenant_id:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Upload failed")

    chunk_count = int(
        (
            await db.execute(
                select(func.count())
                .select_from(AiKnowledgeChunk)
                .where(AiKnowledgeChunk.document_id == row.id)
            )
        ).scalar_one()
        or 0
    )

    job = await repository.create_ai_ingestion_job(
        db,
        tenant_id=tenant_id,
        source_type="tenant_knowledge_upload",
        status="queued",
        trigger="manual_upload",
        source_checksum=hashlib.sha256(text.encode("utf-8")).hexdigest()[:40],
    )
    job.chunks_processed = chunk_count
    await db.flush()

    await audit.log_ai_event(
        db,
        tenant_id=tenant_id,
        user_id=user.id,
        session_id=None,
        message_id=None,
        action="KNOWLEDGE_UPLOAD",
        request_id=None,
        resource="ai.knowledge",
        details=f"Uploaded {code}",
        details_json={"document_id": row.id, "chunk_count": chunk_count, "job_id": job.id},
    )

    return AiKnowledgeUploadResponse(
        document=_doc_to_schema(row),
        chunk_count=chunk_count,
        ingestion_job_id=job.id,
    )


async def deactivate_tenant_knowledge_document(
    db: AsyncSession,
    *,
    tenant_id: int,
    user: User,
    document_id: int,
) -> AiKnowledgeDocumentResponse:
    if not await can_manage_tenant_knowledge(db, user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not allowed to remove knowledge documents")

    row = await repository.get_knowledge_document_by_id(db, document_id=document_id)
    # Other tenant / global seed / missing → same 404 (no leakage).
    if row is None or row.tenant_id != tenant_id or not row.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    row.is_active = False
    row.updated_at = datetime.utcnow()
    await db.flush()
    await audit.log_ai_event(
        db,
        tenant_id=tenant_id,
        user_id=user.id,
        session_id=None,
        message_id=None,
        action="KNOWLEDGE_DEACTIVATE",
        request_id=None,
        resource="ai.knowledge",
        details=f"Deactivated {row.document_code}",
        details_json={"document_id": row.id},
    )
    return _doc_to_schema(row)


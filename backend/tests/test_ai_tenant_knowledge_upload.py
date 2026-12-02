"""P2-13: tenant knowledge upload (strict flag OFF) + tenant isolation."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.common.auth import create_access_token, get_current_user
from app.common.tenant import require_tenant
from app.common.tenant_feature_keys import (
    AI_TENANT_KNOWLEDGE_UPLOAD_V1,
    DEFAULT_ON_FEATURE_FLAGS,
    is_ai_tenant_knowledge_upload_v1_enabled,
)
from app.database import get_db
from app.main import app
from sqlalchemy import select
from sqlalchemy.orm.attributes import flag_modified

from app.models import AiKnowledgeChunk, AiKnowledgeDocument
from tests.go_live_fixtures import create_admin_tenant_with_user
from tests.merch_fixtures import create_merch_tenant_with_user


def test_knowledge_upload_flag_strict_default_off():
    assert AI_TENANT_KNOWLEDGE_UPLOAD_V1 not in DEFAULT_ON_FEATURE_FLAGS
    assert is_ai_tenant_knowledge_upload_v1_enabled({}) is False
    assert is_ai_tenant_knowledge_upload_v1_enabled({AI_TENANT_KNOWLEDGE_UPLOAD_V1: "true"}) is False
    assert is_ai_tenant_knowledge_upload_v1_enabled({AI_TENANT_KNOWLEDGE_UPLOAD_V1: True}) is True


@pytest.mark.asyncio
async def test_upload_404_when_flag_off(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    await db.commit()

    async def o_db():
        yield db

    async def o_user():
        return user

    async def o_tenant():
        return tenant

    app.dependency_overrides[get_db] = o_db
    app.dependency_overrides[get_current_user] = o_user
    app.dependency_overrides[require_tenant] = o_tenant
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            token = create_access_token(
                user.id, tenant_id=tenant.id, session_version=user.auth_session_version
            )
            r = await ac.post(
                "/api/v1/ai-tool/knowledge/documents",
                headers={"Authorization": f"Bearer {token}", "X-Tenant-Id": str(tenant.id)},
                json={
                    "title": "Factory packing SOP",
                    "body": "Always verify carton labels before gate pass. Amendments need an approver.",
                    "doc_type": "sop",
                },
            )
            assert r.status_code == 404
    finally:
        for dep in (get_db, get_current_user, require_tenant):
            app.dependency_overrides.pop(dep, None)


@pytest.mark.asyncio
async def test_upload_403_for_non_manager_without_write_key(db_session_integration):
    """SEC-P2-AI-02: fail-closed write gate — ai.read alone is not enough."""
    db = db_session_integration
    tenant, user, _ = await create_merch_tenant_with_user(
        db, permissions={"ai.read": True, "ai.chat": True}
    )
    flags = dict(tenant.feature_flags or {})
    flags[AI_TENANT_KNOWLEDGE_UPLOAD_V1] = True
    tenant.feature_flags = flags
    flag_modified(tenant, "feature_flags")
    await db.commit()
    await db.refresh(tenant)

    async def o_db():
        yield db

    async def o_user():
        return user

    async def o_tenant():
        return tenant

    app.dependency_overrides[get_db] = o_db
    app.dependency_overrides[get_current_user] = o_user
    app.dependency_overrides[require_tenant] = o_tenant
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            token = create_access_token(
                user.id, tenant_id=tenant.id, session_version=user.auth_session_version
            )
            r = await ac.post(
                "/api/v1/ai-tool/knowledge/documents",
                headers={"Authorization": f"Bearer {token}", "X-Tenant-Id": str(tenant.id)},
                json={
                    "title": "Should be refused",
                    "body": "This analyst has ai.read only and must not upload company SOPs without write grant.",
                    "doc_type": "sop",
                },
            )
            assert r.status_code == 403
    finally:
        for dep in (get_db, get_current_user, require_tenant):
            app.dependency_overrides.pop(dep, None)


@pytest.mark.asyncio
async def test_upload_creates_tenant_chunks_and_cross_tenant_delete_404(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    other, other_user, _ = await create_admin_tenant_with_user(db)
    flags = dict(tenant.feature_flags or {})
    flags[AI_TENANT_KNOWLEDGE_UPLOAD_V1] = True
    tenant.feature_flags = flags
    flag_modified(tenant, "feature_flags")
    other_flags = dict(other.feature_flags or {})
    other_flags[AI_TENANT_KNOWLEDGE_UPLOAD_V1] = True
    other.feature_flags = other_flags
    flag_modified(other, "feature_flags")
    await db.commit()
    await db.refresh(tenant)
    await db.refresh(other)

    async def o_db():
        yield db

    app.dependency_overrides[get_db] = o_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            # Owner uploads
            app.dependency_overrides[get_current_user] = lambda: user
            app.dependency_overrides[require_tenant] = lambda: tenant
            token = create_access_token(
                user.id, tenant_id=tenant.id, session_version=user.auth_session_version
            )
            r = await ac.post(
                "/api/v1/ai-tool/knowledge/documents",
                headers={"Authorization": f"Bearer {token}", "X-Tenant-Id": str(tenant.id)},
                json={
                    "title": "Carton labelling SOP",
                    "body": (
                        "Carton labelling SOP for exports. Verify buyer code, style, and size on every carton "
                        "before the gate pass is printed. Late amendments need a manager approval."
                    ),
                    "document_code": "SOP-CARTON-LABEL",
                    "doc_type": "sop",
                },
            )
            assert r.status_code == 201, r.text
            payload = r.json()
            assert payload["document"]["tenant_id"] == tenant.id
            assert payload["document"]["owner_scope"] == "tenant"
            assert payload["document"]["document_code"] == "SOP-CARTON-LABEL"
            assert payload["chunk_count"] >= 1
            doc_id = payload["document"]["id"]

            # Chunks are tenant-scoped
            chunks = (
                await db.execute(select(AiKnowledgeChunk).where(AiKnowledgeChunk.document_id == doc_id))
            ).scalars().all()
            assert chunks
            assert all(c.tenant_id == tenant.id for c in chunks)

            # Other tenant cannot deactivate (looks like not found)
            app.dependency_overrides[get_current_user] = lambda: other_user
            app.dependency_overrides[require_tenant] = lambda: other
            other_token = create_access_token(
                other_user.id, tenant_id=other.id, session_version=other_user.auth_session_version
            )
            deny = await ac.delete(
                f"/api/v1/ai-tool/knowledge/documents/{doc_id}",
                headers={"Authorization": f"Bearer {other_token}", "X-Tenant-Id": str(other.id)},
            )
            assert deny.status_code == 404

            # Owner can deactivate
            app.dependency_overrides[get_current_user] = lambda: user
            app.dependency_overrides[require_tenant] = lambda: tenant
            ok = await ac.delete(
                f"/api/v1/ai-tool/knowledge/documents/{doc_id}",
                headers={"Authorization": f"Bearer {token}", "X-Tenant-Id": str(tenant.id)},
            )
            assert ok.status_code == 200
            row = await db.get(AiKnowledgeDocument, doc_id)
            assert row is not None
            assert row.is_active is False
    finally:
        for dep in (get_db, get_current_user, require_tenant):
            app.dependency_overrides.pop(dep, None)


def _minimal_text_pdf(message: str) -> bytes:
    """Build a tiny PDF with one Helvetica text string (stdlib extractor target)."""
    # Keep the literal long enough for the knowledge 20-char minimum.
    stream = f"BT /F1 12 Tf 40 700 Td ({message}) Tj ET".encode("latin-1")
    objects = [
        b"1 0 obj<< /Type /Catalog /Pages 2 0 R >>endobj\n",
        b"2 0 obj<< /Type /Pages /Kids [3 0 R] /Count 1 >>endobj\n",
        (
            b"3 0 obj<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Contents 4 0 R /Resources<< /Font<< /F1 5 0 R >> >> >>endobj\n"
        ),
        f"4 0 obj<< /Length {len(stream)} >>stream\n".encode("ascii") + stream + b"\nendstream\nendobj\n",
        b"5 0 obj<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>endobj\n",
    ]
    out = bytearray(b"%PDF-1.1\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def test_extract_plain_text_from_upload_accepts_utf8_md():
    from app.modules.ai_tool.knowledge import extract_plain_text_from_upload
    from fastapi import HTTPException

    text = extract_plain_text_from_upload(
        filename="packing.md",
        content_type="text/markdown",
        data=b"# Packing\nAlways check labels before gate pass.\n",
    )
    assert "Packing" in text

    try:
        extract_plain_text_from_upload(
            filename="scan.pdf",
            content_type="application/pdf",
            data=b"%PDF-1.4 fake",
        )
        assert False, "expected HTTPException"
    except HTTPException as exc:
        assert exc.status_code == 422

    try:
        extract_plain_text_from_upload(
            filename="notes.bin",
            content_type="application/octet-stream",
            data=b"\x00\x01binary",
        )
        assert False, "expected HTTPException"
    except HTTPException as exc:
        assert exc.status_code == 422


def test_extract_plain_text_from_upload_accepts_simple_pdf():
    from app.modules.ai_tool.knowledge import extract_plain_text_from_upload

    msg = "Always verify carton labels before gate pass export."
    text = extract_plain_text_from_upload(
        filename="packing-sop.pdf",
        content_type="application/pdf",
        data=_minimal_text_pdf(msg),
    )
    assert "carton" in text.lower() or "gate" in text.lower()


def test_clamav_scan_bytes_found_and_unavailable(monkeypatch):
    from app.common import clamav_scan as scan
    from app.config import get_settings
    from fastapi import HTTPException

    settings = get_settings()
    monkeypatch.setattr(settings, "hr_clamav_host", "")
    scan.clamav_scan_bytes(b"clean")  # no-op

    monkeypatch.setattr(settings, "hr_clamav_host", "127.0.0.1:3310")

    class Boom:
        def __enter__(self):
            raise OSError("down")

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(scan.socket, "create_connection", lambda *a, **k: Boom())
    try:
        scan.clamav_scan_bytes(b"x")
        assert False, "expected 503"
    except HTTPException as exc:
        assert exc.status_code == 503

    class FakeSock:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def sendall(self, _b):
            return None

        def recv(self, _n):
            return b"stream: Eicar-Test-Signature FOUND\0"

    monkeypatch.setattr(scan.socket, "create_connection", lambda *a, **k: FakeSock())
    try:
        scan.clamav_scan_bytes(b"eicar")
        assert False, "expected 400"
    except HTTPException as exc:
        assert exc.status_code == 400

    class ErrorSock(FakeSock):
        def recv(self, _n):
            return b"stream: ERROR\0"

    monkeypatch.setattr(scan.socket, "create_connection", lambda *a, **k: ErrorSock())
    try:
        scan.clamav_scan_bytes(b"x")
        assert False, "expected 503 for unclear reply"
    except HTTPException as exc:
        assert exc.status_code == 503

    class OkSock(FakeSock):
        def recv(self, _n):
            return b"stream: OK\0"

    monkeypatch.setattr(scan.socket, "create_connection", lambda *a, **k: OkSock())
    scan.clamav_scan_bytes(b"clean")  # clean OK passes


@pytest.mark.asyncio
async def test_embed_knowledge_document_tenant_scoped(db_session_integration, monkeypatch):
    from app.models.ai_tool import AiEmbeddingChunk, AiIngestionJob
    from app.modules.ai_tool.knowledge import upload_tenant_knowledge_document
    from app.modules.ai_tool.retrieval import index_manager
    from app.modules.ai_tool.retrieval.source_registry import _fetch_sop_docs

    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    other, _, _ = await create_admin_tenant_with_user(db)
    flags = dict(tenant.feature_flags or {})
    flags[AI_TENANT_KNOWLEDGE_UPLOAD_V1] = True
    tenant.feature_flags = flags
    flag_modified(tenant, "feature_flags")
    await db.commit()
    await db.refresh(tenant)

    monkeypatch.setattr(
        index_manager,
        "embed_texts",
        lambda texts: [[0.01] * 384 for _ in texts],
    )

    body = (
        "Always verify carton labels before gate pass. Amendments need an approver on site. "
        "CHUNK_ONLY_MARKER_XYZ must appear from knowledge chunks not metadata."
    )
    result = await upload_tenant_knowledge_document(
        db,
        tenant_id=tenant.id,
        user=user,
        title="Packing SOP",
        body=body,
        document_code=None,
        doc_type="sop",
        source_area="knowledge",
        version_tag="v1",
    )
    await db.commit()
    assert result.ingestion_job_id is not None
    job = await db.get(AiIngestionJob, result.ingestion_job_id)
    assert job is not None
    assert job.tenant_id == tenant.id
    assert job.status == "queued"

    # SOP fetch prefers joined chunk text (overwrite metadata body to prove preference).
    from app.models.ai_tool import AiKnowledgeDocument

    doc = await db.get(AiKnowledgeDocument, result.document.id)
    assert doc is not None
    doc.metadata_json = {**(doc.metadata_json or {}), "body": "METADATA_ONLY_SHOULD_NOT_WIN"}
    flag_modified(doc, "metadata_json")
    await db.flush()
    sop_rows = await _fetch_sop_docs(db, tenant.id)
    matched = [r for r in sop_rows if r.get("source_ref") == f"sop:{doc.document_code}"]
    assert matched
    assert "CHUNK_ONLY_MARKER_XYZ" in matched[0]["text"]
    assert "METADATA_ONLY_SHOULD_NOT_WIN" not in matched[0]["text"]

    n = await index_manager.embed_knowledge_document(
        db, tenant_id=tenant.id, document_id=result.document.id
    )
    await db.commit()
    assert n >= 1
    rows = (
        await db.execute(
            select(AiEmbeddingChunk).where(AiEmbeddingChunk.tenant_id == tenant.id)
        )
    ).scalars().all()
    assert rows
    assert all(r.tenant_id == tenant.id for r in rows)

    # Other tenant cannot embed this document id.
    n_other = await index_manager.embed_knowledge_document(
        db, tenant_id=other.id, document_id=result.document.id
    )
    assert n_other == 0


@pytest.mark.asyncio
async def test_upload_file_txt_creates_document(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    flags = dict(tenant.feature_flags or {})
    flags[AI_TENANT_KNOWLEDGE_UPLOAD_V1] = True
    tenant.feature_flags = flags
    flag_modified(tenant, "feature_flags")
    await db.commit()
    await db.refresh(tenant)

    async def o_db():
        yield db

    async def o_user():
        return user

    async def o_tenant():
        return tenant

    app.dependency_overrides[get_db] = o_db
    app.dependency_overrides[get_current_user] = o_user
    app.dependency_overrides[require_tenant] = o_tenant
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            token = create_access_token(
                user.id, tenant_id=tenant.id, session_version=user.auth_session_version
            )
            body = (
                "Gate pass SOP for exports. Verify carton count and buyer labels "
                "before printing the gate pass. Manager approval is required for late changes."
            )
            r = await ac.post(
                "/api/v1/ai-tool/knowledge/documents/upload-file",
                headers={"Authorization": f"Bearer {token}", "X-Tenant-Id": str(tenant.id)},
                files={"file": ("gate-pass.txt", body.encode("utf-8"), "text/plain")},
                data={"doc_type": "sop"},
            )
            assert r.status_code == 201, r.text
            payload = r.json()
            assert payload["document"]["tenant_id"] == tenant.id
            assert payload["chunk_count"] >= 1
            assert "Gate" in payload["document"]["title"] or "gate" in payload["document"]["title"].lower()
    finally:
        for dep in (get_db, get_current_user, require_tenant):
            app.dependency_overrides.pop(dep, None)

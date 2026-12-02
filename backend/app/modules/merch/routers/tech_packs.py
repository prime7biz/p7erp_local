"""Structured Tech Pack API under /merch/tech-packs (flag structured_tech_pack_v1)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import Response

from app.common.auth import get_current_user
from app.common.pagination import MAX_PAGE_SIZE
from app.common.tenant import require_tenant
from app.database import get_db, safe_async_session_rollback
from app.models import GarmentStyle, Tenant, User
from app.modules.audit.service import log_action_best_effort
from app.modules.merch.deps import ensure_tenant
from app.modules.merch.doc_pdf import render_sectioned_doc_pdf
from app.modules.merch import tech_pack_service as svc
from app.modules.merch.tech_pack_schemas import TechPackCreate, TechPackUpdate

router = APIRouter(prefix="/merch/tech-packs", tags=["merch-tech-packs"])


@router.post("", status_code=201)
async def create_tech_pack(
    body: TechPackCreate,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    ensure_tenant(user, tenant)
    svc.require_tech_pack_flag(tenant)
    try:
        pack = await svc.create_tech_pack(db, tenant=tenant, user_id=user.id, body=body)
        await log_action_best_effort(
            db,
            tenant_id=tenant.id,
            action="TECH_PACK_CREATED",
            user_id=user.id,
            resource=f"tech_pack:{pack.id}",
            details=f"Created tech pack v{pack.version_no} for style {pack.style_id}",
        )
        await db.commit()
        await db.refresh(pack)
    except HTTPException:
        await safe_async_session_rollback(db)
        raise
    except Exception:
        await safe_async_session_rollback(db)
        raise
    return await svc.pack_detail_dict(db, pack)


@router.get("")
async def list_tech_packs(
    style_id: int | None = Query(default=None),
    order_id: int | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=MAX_PAGE_SIZE),
    offset: int = Query(default=0, ge=0),
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    ensure_tenant(user, tenant)
    svc.require_tech_pack_flag(tenant)
    rows = await svc.list_tech_packs(
        db, tenant_id=tenant.id, style_id=style_id, order_id=order_id, limit=limit, offset=offset
    )
    return [svc.pack_list_dict(r) for r in rows]


@router.get("/{pack_id}")
async def get_tech_pack(
    pack_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    ensure_tenant(user, tenant)
    svc.require_tech_pack_flag(tenant)
    pack = await svc.get_pack_or_404(db, tenant.id, pack_id)
    return await svc.pack_detail_dict(db, pack)


@router.put("/{pack_id}")
async def update_tech_pack(
    pack_id: int,
    body: TechPackUpdate,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    ensure_tenant(user, tenant)
    svc.require_tech_pack_flag(tenant)
    pack = await svc.get_pack_or_404(db, tenant.id, pack_id)
    try:
        pack = await svc.update_tech_pack(db, tenant=tenant, user_id=user.id, pack=pack, body=body)
        await log_action_best_effort(
            db,
            tenant_id=tenant.id,
            action="TECH_PACK_UPDATED",
            user_id=user.id,
            resource=f"tech_pack:{pack.id}",
            details=f"Updated tech pack #{pack.id}",
        )
        await db.commit()
        await db.refresh(pack)
    except HTTPException:
        await safe_async_session_rollback(db)
        raise
    except Exception:
        await safe_async_session_rollback(db)
        raise
    return await svc.pack_detail_dict(db, pack)


@router.post("/{pack_id}/revise", status_code=201)
async def revise_tech_pack(
    pack_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    ensure_tenant(user, tenant)
    svc.require_tech_pack_flag(tenant)
    source = await svc.get_pack_or_404(db, tenant.id, pack_id)
    try:
        pack = await svc.revise_tech_pack(db, tenant=tenant, user_id=user.id, source=source)
        await log_action_best_effort(
            db,
            tenant_id=tenant.id,
            action="TECH_PACK_REVISED",
            user_id=user.id,
            resource=f"tech_pack:{pack.id}",
            details=f"Revised tech pack from #{source.id} -> #{pack.id}",
        )
        await db.commit()
        await db.refresh(pack)
    except HTTPException:
        await safe_async_session_rollback(db)
        raise
    except Exception:
        await safe_async_session_rollback(db)
        raise
    return await svc.pack_detail_dict(db, pack)


@router.get("/{pack_id}/export.pdf")
async def export_tech_pack_pdf(
    pack_id: int,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    ensure_tenant(user, tenant)
    svc.require_tech_pack_flag(tenant)
    pack = await svc.get_pack_or_404(db, tenant.id, pack_id)
    detail = await svc.pack_detail_dict(db, pack)
    style = await db.get(GarmentStyle, pack.style_id)
    style_label = (
        f"{style.style_code} — {style.name}" if style and style.tenant_id == tenant.id else str(pack.style_id)
    )
    sections: list[tuple[str, list[tuple[str, object]]]] = [
        (
            "Header",
            [
                ("Title", pack.title),
                ("Style", style_label),
                ("Version", pack.version_no),
                ("Status", pack.status),
                ("Order id", pack.order_id or "—"),
                ("Notes", pack.notes or "—"),
            ],
        ),
        (
            "Measurements (POM)",
            [
                (
                    f"{m['pom_code']} / {m['size_label']}",
                    f"{m['pom_name']}: {m.get('value_cm') or '—'} cm (±{m.get('tolerance_cm') or '—'})",
                )
                for m in detail["measurements"]
            ]
            or [("—", "No measurements")],
        ),
        (
            "Construction notes",
            [
                (n.get("section") or "GENERAL", n.get("body") or "")
                for n in detail["construction_notes"]
            ]
            or [("—", "No construction notes")],
        ),
        (
            "Attachments",
            [
                (a.get("kind") or "FILE", f"{a.get('file_name')} ({a.get('content_type') or 'n/a'})")
                for a in detail["attachments"]
            ]
            or [("—", "No attachments")],
        ),
    ]
    content = render_sectioned_doc_pdf(
        tenant=tenant,
        title=f"Tech Pack v{pack.version_no}",
        sections=sections,
    )
    filename = f"tech-pack-{pack.id}-v{pack.version_no}.pdf"
    return Response(
        content=content,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

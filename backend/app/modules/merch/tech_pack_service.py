"""Structured Tech Pack service (flag ``structured_tech_pack_v1``)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.ownership import ensure_owned
from app.common.tenant_feature_keys import is_structured_tech_pack_v1_enabled
from app.models import GarmentStyle, Order, Tenant
from app.models.tech_pack import (
    StructuredTechPack,
    TechPackAttachment,
    TechPackConstructionNote,
    TechPackMeasurement,
)
from app.modules.merch.tech_pack_schemas import (
    AttachmentIn,
    ConstructionNoteIn,
    MeasurementIn,
    TechPackCreate,
    TechPackUpdate,
)

FLAG_OFF_CODE = "STRUCTURED_TECH_PACK_FLAG_OFF"


def require_tech_pack_flag(tenant: Tenant) -> None:
    if not is_structured_tech_pack_v1_enabled(tenant.feature_flags):
        raise HTTPException(
            status_code=409,
            detail={"code": FLAG_OFF_CODE, "message": "Structured Tech Pack is not enabled for this company"},
        )


def _dec(v: Decimal | None) -> str | None:
    if v is None:
        return None
    return format(v, "f")


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def measurement_dict(row: TechPackMeasurement) -> dict:
    return {
        "id": row.id,
        "pom_code": row.pom_code,
        "pom_name": row.pom_name,
        "size_label": row.size_label,
        "value_cm": _dec(row.value_cm),
        "tolerance_cm": _dec(row.tolerance_cm),
        "sort_order": row.sort_order,
        "notes": row.notes,
    }


def note_dict(row: TechPackConstructionNote) -> dict:
    return {
        "id": row.id,
        "section": row.section,
        "body": row.body,
        "sort_order": row.sort_order,
    }


def attachment_dict(row: TechPackAttachment) -> dict:
    return {
        "id": row.id,
        "file_name": row.file_name,
        "content_type": row.content_type,
        "storage_key": row.storage_key,
        "kind": row.kind,
        "notes": row.notes,
        "sort_order": row.sort_order,
        "created_at": _iso(row.created_at),
    }


def pack_list_dict(row: StructuredTechPack) -> dict:
    return {
        "id": row.id,
        "style_id": row.style_id,
        "order_id": row.order_id,
        "version_no": row.version_no,
        "status": row.status,
        "title": row.title,
        "revision_of_id": row.revision_of_id,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


async def pack_detail_dict(db: AsyncSession, pack: StructuredTechPack) -> dict:
    meas = (
        await db.execute(
            select(TechPackMeasurement)
            .where(
                TechPackMeasurement.tenant_id == pack.tenant_id,
                TechPackMeasurement.tech_pack_id == pack.id,
            )
            .order_by(TechPackMeasurement.sort_order, TechPackMeasurement.id)
        )
    ).scalars().all()
    notes = (
        await db.execute(
            select(TechPackConstructionNote)
            .where(
                TechPackConstructionNote.tenant_id == pack.tenant_id,
                TechPackConstructionNote.tech_pack_id == pack.id,
            )
            .order_by(TechPackConstructionNote.sort_order, TechPackConstructionNote.id)
        )
    ).scalars().all()
    atts = (
        await db.execute(
            select(TechPackAttachment)
            .where(
                TechPackAttachment.tenant_id == pack.tenant_id,
                TechPackAttachment.tech_pack_id == pack.id,
            )
            .order_by(TechPackAttachment.sort_order, TechPackAttachment.id)
        )
    ).scalars().all()
    out = pack_list_dict(pack)
    out["notes"] = pack.notes
    out["measurements"] = [measurement_dict(m) for m in meas]
    out["construction_notes"] = [note_dict(n) for n in notes]
    out["attachments"] = [attachment_dict(a) for a in atts]
    return out


async def get_pack_or_404(db: AsyncSession, tenant_id: int, pack_id: int) -> StructuredTechPack:
    pack = await db.get(StructuredTechPack, pack_id)
    if not pack or pack.tenant_id != tenant_id:
        raise HTTPException(status_code=404, detail="Tech pack not found")
    return pack


async def _replace_children(
    db: AsyncSession,
    *,
    tenant_id: int,
    pack_id: int,
    measurements: list[MeasurementIn] | None,
    construction_notes: list[ConstructionNoteIn] | None,
    attachments: list[AttachmentIn] | None,
) -> None:
    if measurements is not None:
        existing = (
            await db.execute(
                select(TechPackMeasurement).where(
                    TechPackMeasurement.tenant_id == tenant_id,
                    TechPackMeasurement.tech_pack_id == pack_id,
                )
            )
        ).scalars().all()
        for row in existing:
            await db.delete(row)
        await db.flush()
        for i, m in enumerate(measurements):
            db.add(
                TechPackMeasurement(
                    tenant_id=tenant_id,
                    tech_pack_id=pack_id,
                    pom_code=m.pom_code,
                    pom_name=m.pom_name,
                    size_label=m.size_label or "BASE",
                    value_cm=m.value_cm,
                    tolerance_cm=m.tolerance_cm,
                    sort_order=m.sort_order if m.sort_order else i,
                    notes=m.notes,
                )
            )
    if construction_notes is not None:
        existing_n = (
            await db.execute(
                select(TechPackConstructionNote).where(
                    TechPackConstructionNote.tenant_id == tenant_id,
                    TechPackConstructionNote.tech_pack_id == pack_id,
                )
            )
        ).scalars().all()
        for row in existing_n:
            await db.delete(row)
        await db.flush()
        for i, n in enumerate(construction_notes):
            db.add(
                TechPackConstructionNote(
                    tenant_id=tenant_id,
                    tech_pack_id=pack_id,
                    section=n.section or "GENERAL",
                    body=n.body,
                    sort_order=n.sort_order if n.sort_order else i,
                )
            )
    if attachments is not None:
        existing_a = (
            await db.execute(
                select(TechPackAttachment).where(
                    TechPackAttachment.tenant_id == tenant_id,
                    TechPackAttachment.tech_pack_id == pack_id,
                )
            )
        ).scalars().all()
        for row in existing_a:
            await db.delete(row)
        await db.flush()
        for i, a in enumerate(attachments):
            db.add(
                TechPackAttachment(
                    tenant_id=tenant_id,
                    tech_pack_id=pack_id,
                    file_name=a.file_name,
                    content_type=a.content_type,
                    storage_key=a.storage_key,
                    kind=a.kind or "ARTWORK",
                    notes=a.notes,
                    sort_order=a.sort_order if a.sort_order else i,
                )
            )


async def create_tech_pack(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user_id: int,
    body: TechPackCreate,
) -> StructuredTechPack:
    await ensure_owned(db, GarmentStyle, body.style_id, tenant.id, "Style", status_code=404)
    if body.order_id is not None:
        await ensure_owned(db, Order, body.order_id, tenant.id, "Order", status_code=404)
    mx = (
        await db.execute(
            select(func.coalesce(func.max(StructuredTechPack.version_no), 0)).where(
                StructuredTechPack.tenant_id == tenant.id,
                StructuredTechPack.style_id == body.style_id,
            )
        )
    ).scalar_one()
    pack = StructuredTechPack(
        tenant_id=tenant.id,
        style_id=body.style_id,
        order_id=body.order_id,
        version_no=int(mx) + 1,
        status="DRAFT",
        title=body.title,
        notes=body.notes,
        created_by=user_id,
        updated_by=user_id,
    )
    db.add(pack)
    await db.flush()
    await _replace_children(
        db,
        tenant_id=tenant.id,
        pack_id=pack.id,
        measurements=body.measurements,
        construction_notes=body.construction_notes,
        attachments=body.attachments,
    )
    await db.flush()
    return pack


async def list_tech_packs(
    db: AsyncSession,
    *,
    tenant_id: int,
    style_id: int | None = None,
    order_id: int | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[StructuredTechPack]:
    stmt = select(StructuredTechPack).where(StructuredTechPack.tenant_id == tenant_id)
    if style_id is not None:
        stmt = stmt.where(StructuredTechPack.style_id == style_id)
    if order_id is not None:
        stmt = stmt.where(StructuredTechPack.order_id == order_id)
    stmt = stmt.order_by(StructuredTechPack.style_id, StructuredTechPack.version_no.desc()).offset(offset).limit(limit)
    return list((await db.execute(stmt)).scalars().all())


async def update_tech_pack(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user_id: int,
    pack: StructuredTechPack,
    body: TechPackUpdate,
) -> StructuredTechPack:
    if (pack.status or "").upper() not in {"DRAFT", "ACTIVE"}:
        raise HTTPException(status_code=400, detail="Only DRAFT or ACTIVE tech packs can be edited")
    if body.title is not None:
        title = body.title.strip()
        if not title:
            raise HTTPException(status_code=400, detail="Title is required")
        pack.title = title
    if body.notes is not None:
        pack.notes = body.notes
    if body.status is not None:
        st = body.status.strip().upper()
        if st not in {"DRAFT", "ACTIVE", "ARCHIVED"}:
            raise HTTPException(status_code=400, detail="Invalid status")
        pack.status = st
    pack.updated_by = user_id
    await _replace_children(
        db,
        tenant_id=tenant.id,
        pack_id=pack.id,
        measurements=body.measurements,
        construction_notes=body.construction_notes,
        attachments=body.attachments,
    )
    await db.flush()
    return pack


async def revise_tech_pack(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user_id: int,
    source: StructuredTechPack,
) -> StructuredTechPack:
    """Create a new version copied from an existing pack."""
    detail = await pack_detail_dict(db, source)
    body = TechPackCreate(
        style_id=source.style_id,
        order_id=source.order_id,
        title=f"{source.title} (rev)",
        notes=source.notes,
        measurements=[
            MeasurementIn(
                pom_code=m["pom_code"],
                pom_name=m["pom_name"],
                size_label=m.get("size_label") or "BASE",
                value_cm=Decimal(m["value_cm"]) if m.get("value_cm") is not None else None,
                tolerance_cm=Decimal(m["tolerance_cm"]) if m.get("tolerance_cm") is not None else None,
                sort_order=int(m.get("sort_order") or 0),
                notes=m.get("notes"),
            )
            for m in detail["measurements"]
        ],
        construction_notes=[
            ConstructionNoteIn(
                section=n.get("section") or "GENERAL",
                body=n["body"],
                sort_order=int(n.get("sort_order") or 0),
            )
            for n in detail["construction_notes"]
        ],
        attachments=[
            AttachmentIn(
                file_name=a["file_name"],
                content_type=a.get("content_type"),
                storage_key=a.get("storage_key"),
                kind=a.get("kind") or "ARTWORK",
                notes=a.get("notes"),
                sort_order=int(a.get("sort_order") or 0),
            )
            for a in detail["attachments"]
        ],
    )
    new_pack = await create_tech_pack(db, tenant=tenant, user_id=user_id, body=body)
    new_pack.revision_of_id = source.id
    new_pack.title = source.title
    await db.flush()
    return new_pack

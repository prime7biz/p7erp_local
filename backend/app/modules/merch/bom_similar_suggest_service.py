"""Read-only similar-style BOM suggestions for the BOM builder (Wave 1A).

Reuses the same department / style matching idea as
``ai_tool.tools.bom_tools.suggest_bom_from_similar_style``, and adds line previews
so the UI can apply rows through the normal DRAFT add-line API.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Bom, BomItem, GarmentStyle, Item


async def list_similar_style_bom_suggestions(
    db: AsyncSession,
    *,
    tenant_id: int,
    bom_id: int,
    limit: int = 5,
) -> dict:
    bom = await db.get(Bom, bom_id)
    if not bom or bom.tenant_id != tenant_id or bom.order_id is None:
        return {"found": False, "reason": "not_found", "suggestions": []}

    style_id = bom.style_id
    department: str | None = None
    if style_id:
        style = await db.get(GarmentStyle, style_id)
        if style and style.tenant_id == tenant_id:
            department = (style.department or "").strip() or None
        else:
            style_id = None

    if not department and not style_id:
        return {
            "found": True,
            "bom_id": bom.id,
            "style_id": bom.style_id,
            "department": None,
            "suggestions": [],
            "summary": "This BOM has no style department to match.",
        }

    stmt = (
        select(Bom, GarmentStyle.style_code, GarmentStyle.name, GarmentStyle.department)
        .join(
            GarmentStyle,
            (GarmentStyle.id == Bom.style_id) & (GarmentStyle.tenant_id == tenant_id),
        )
        .where(Bom.tenant_id == tenant_id)
        .where(Bom.id != bom.id)
        .where(Bom.order_id.is_not(None))
    )
    if department:
        stmt = stmt.where(func.lower(GarmentStyle.department) == department.lower())
    if style_id:
        stmt = stmt.where(Bom.style_id != style_id)
    stmt = stmt.order_by(Bom.version_no.desc(), Bom.id.desc()).limit(max(1, min(limit, 10)))
    rows = (await db.execute(stmt)).all()

    suggestions: list[dict] = []
    for other, style_code, style_name, dept in rows:
        lines_result = await db.execute(
            select(BomItem, Item)
            .outerjoin(Item, (Item.id == BomItem.item_id) & (Item.tenant_id == tenant_id))
            .where(BomItem.tenant_id == tenant_id, BomItem.bom_id == other.id)
            .order_by(BomItem.sort_order.asc(), BomItem.id.asc())
            .limit(50)
        )
        preview_lines: list[dict] = []
        for line, item in lines_result.all():
            preview_lines.append(
                {
                    "source_line_id": line.id,
                    "item_id": line.item_id,
                    "item_code": getattr(item, "item_code", None) if item else None,
                    "item_name": getattr(item, "name", None) if item else None,
                    "description": line.description,
                    "uom": line.uom,
                    "category": line.category or line.material_type or "MATERIAL",
                    "bom_net_consumption_per_unit": float(line.bom_net_consumption_per_unit or 0),
                    "wastage_pct": float(line.wastage_pct or 0) if line.wastage_pct is not None else 0.0,
                    "process_loss_pct": float(line.process_loss_pct or 0) if line.process_loss_pct is not None else 0.0,
                    "bom_expected_unit_price": float(line.bom_expected_unit_price or 0)
                    if line.bom_expected_unit_price is not None
                    else 0.0,
                }
            )
        suggestions.append(
            {
                "bom_id": other.id,
                "bom_code": getattr(other, "bom_code", None),
                "style_id": other.style_id,
                "style_code": style_code,
                "style_name": style_name,
                "department": dept,
                "version_no": other.version_no,
                "status": other.status,
                "line_count": len(preview_lines),
                "lines": preview_lines,
            }
        )

    return {
        "found": True,
        "bom_id": bom.id,
        "style_id": bom.style_id,
        "department": department,
        "suggestions": suggestions,
        "summary": f"Found {len(suggestions)} similar BOM(s) in the same department.",
    }

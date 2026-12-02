"""Wave 3: one shared entry for the five entity document extracts.

Routes customer / inquiry / quotation / order / vendor through the same
provider + normalizer services in ``service.py``. Domain routers (orders AI,
vendors AI, quotations AI, ``/ai-extract/*``) should call ``extract_entity_document``
instead of picking a provider themselves. Confirm-first UX is unchanged — this
module never writes ERP rows.
"""

from __future__ import annotations

from typing import Any, Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ai_extract import service as extract_service

EntityExtractKind = Literal["customer", "inquiry", "quotation", "order", "vendor"]

ENTITY_EXTRACT_KINDS: tuple[EntityExtractKind, ...] = (
    "customer",
    "inquiry",
    "quotation",
    "order",
    "vendor",
)


async def extract_entity_document(
    db: AsyncSession,
    tenant_id: int,
    kind: EntityExtractKind,
    file_bytes: bytes,
    content_type: str,
) -> Any:
    """Dispatch to the shared ai_extract form helpers (stub in tests, Gemini otherwise)."""
    k = (kind or "").strip().lower()
    if k == "customer":
        return await extract_service.extract_customer_form(db, tenant_id, file_bytes, content_type)
    if k == "inquiry":
        return await extract_service.extract_inquiry_form(db, tenant_id, file_bytes, content_type)
    if k == "quotation":
        # Quotation autofill reuses the inquiry field map until a dedicated quotation schema ships.
        return await extract_service.extract_inquiry_form(db, tenant_id, file_bytes, content_type)
    if k == "order":
        return await extract_service.extract_order_form(db, tenant_id, file_bytes, content_type)
    if k == "vendor":
        return await extract_service.extract_vendor_form(db, tenant_id, file_bytes, content_type)
    raise ValueError(f"Unknown entity extract kind: {kind!r}")

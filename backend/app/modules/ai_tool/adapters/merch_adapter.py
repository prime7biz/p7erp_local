"""L4 merch adapter: draft sales inquiry only (flag ``ai_l4_draft_inquiry_v1``)."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.tenant_feature_keys import is_ai_l4_draft_inquiry_v1_enabled
from app.models import Tenant, User
from app.modules.ai_tool.authz import has_tool_permission
from app.modules.ai_tool.policy_eval import evaluate_ai_safety_for_user
from app.modules.ai_tool.screen_context import can_access_module
from app.modules.inquiries.inquiry_draft_service import create_inquiry_draft


async def commit_sales_inquiry_draft(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Create a real DRAFT inquiry from an approved artifact payload.

    Requires ``ai_l4_draft_inquiry_v1``, ``ai.tools.merch.write``, ``merch.access``,
    and ``ai_max_safety_class`` that allows COMMIT_REQUIRED. Never posts or advances status.
    """
    if not is_ai_l4_draft_inquiry_v1_enabled(tenant.feature_flags):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="L4 draft inquiry is not enabled for this company.",
        )
    if user.tenant_id != tenant.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant mismatch")

    allowed, reason = await evaluate_ai_safety_for_user(
        db,
        user=user,
        tenant=tenant,
        tool_name="create_sales_inquiry",
        safety_class="COMMIT_REQUIRED",
        permission_key="ai.tools.merch.write",
        module="merch",
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=reason or "Not allowed to commit sales inquiry drafts.",
        )
    if not await has_tool_permission(db, user, "ai.tools.merch.write"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Missing ai.tools.merch.write",
        )
    if not await can_access_module(db, tenant, user, "merch.access"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Missing merchandising module access.",
        )

    try:
        customer_id = int(payload.get("customer_id") or 0)
        style_id = int(payload.get("style_id") or 0)
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="customer_id and style_id are required for L4 draft inquiry.",
        ) from exc
    if customer_id < 1 or style_id < 1:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="customer_id and style_id are required for L4 draft inquiry.",
        )

    inquiry = await create_inquiry_draft(
        db,
        tenant=tenant,
        user=user,
        customer_id=customer_id,
        style_id=style_id,
        notes=str(payload.get("raw_notes") or payload.get("notes") or "")[:4000] or None,
        items=list(payload.get("items") or []),
        style_ref=str(payload.get("style_ref") or "").strip()[:128] or None,
    )
    return {
        "status": "COMMITTED",
        "simulation": False,
        "committed": True,
        "execution_mode": "l4_draft",
        "inquiry_id": int(inquiry.id),
        "inquiry_code": inquiry.inquiry_code,
        "tenant_id": tenant.id,
        "customer_id": customer_id,
        "style_id": style_id,
        "message": f"Draft inquiry {inquiry.inquiry_code} saved. Not sent to the buyer.",
    }

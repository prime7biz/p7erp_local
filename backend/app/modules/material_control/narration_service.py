"""Deterministic narration for Material Control action queue and soft 3-way match (Wave 1B).

Rules-only: counts and severities from existing read services. Never invents money or posts.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.material_control.action_queue_service import build_action_queue
from app.modules.material_control.schemas import ActionQueueNarration, ActionQueueResponse
from app.modules.material_control.three_way_match_service import list_three_way_exceptions


def narrate_action_queue(queue: ActionQueueResponse) -> ActionQueueNarration:
    """Pure summary from already-built action queue items."""
    items = queue.items or []
    if not items:
        return ActionQueueNarration(
            summary="Nothing waiting in today's material control action queue.",
            findings=[],
            source="rules",
        )

    by_kind = Counter(i.kind for i in items)
    by_sev = Counter(i.severity for i in items)
    findings: list[str] = []
    if by_sev.get("urgent"):
        findings.append(f"{by_sev['urgent']} urgent item(s) need attention first.")
    for kind, label in (
        ("GRN_DRAFT", "draft GRN(s) waiting to receive"),
        ("GRN_UNBILLED", "received GRN(s) still unbilled"),
        ("VENDOR_BILL_DRAFT", "draft vendor bill(s)"),
        ("PMI_DRAFT", "draft material issue(s)"),
        ("PO_OPEN", "open purchase order(s) to track"),
    ):
        n = by_kind.get(kind, 0)
        if n:
            findings.append(f"{n} {label}.")
    if queue.truncated:
        findings.append("List is truncated to the first 50 items.")

    top = items[0]
    summary = (
        f"{len(items)} action(s) today"
        f"{' (truncated)' if queue.truncated else ''}. "
        f"Top: {top.title}"
        f"{' — ' + top.detail if top.detail else ''}."
    )
    return ActionQueueNarration(summary=summary, findings=findings[:6], source="rules")


async def build_action_queue_with_narration(
    db: AsyncSession,
    *,
    tenant_id: int,
    as_of,
) -> ActionQueueResponse:
    queue = await build_action_queue(db, tenant_id=tenant_id, as_of=as_of)
    return ActionQueueResponse(
        items=queue.items,
        truncated=queue.truncated,
        narration=narrate_action_queue(queue),
    )


async def build_three_way_narration(
    db: AsyncSession,
    *,
    tenant_id: int,
    limit: int = 50,
) -> dict[str, Any]:
    data = await list_three_way_exceptions(db, tenant_id=tenant_id, limit=limit)
    items = list(data.get("items") or [])
    if not items:
        return {
            "summary": "No soft 3-way match exceptions in the recent GRN scan.",
            "findings": [],
            "exception_count": 0,
            "source": "rules",
            "warn_only": True,
        }

    by_status = Counter(str(i.get("status") or "UNKNOWN") for i in items)
    findings = [f"{n} GRN(s) with status {st}." for st, n in by_status.most_common(5)]
    sample = items[0]
    summary = (
        f"{len(items)} soft 3-way exception(s) (warn-only). "
        f"Example: GRN {sample.get('grn_code') or sample.get('grn_id')} → {sample.get('status')}."
    )
    return {
        "summary": summary,
        "findings": findings,
        "exception_count": len(items),
        "source": "rules",
        "warn_only": True,
        "truncated": bool(data.get("truncated")),
    }

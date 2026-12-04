"""Enterprise AI Phase 5: decision lifecycle (10 steps) stored in ``ai_decision_cases``.

DETECTED -> DIAGNOSED -> RECOMMENDED -> SIMULATED -> PROPOSED -> APPROVED -> EXECUTED -> MEASURED -> LEARNED -> CLOSED

Side exits: REJECTED (from RECOMMENDED / SIMULATED / PROPOSED) and CANCELLED (from any open step); both end the case.
SIMULATED is optional (RECOMMENDED -> PROPOSED is allowed). APPROVED needs a different person than the one who
proposed it (SEC-08 maker-checker). The case records status only: it never posts, edits or approves any ERP record;
"EXECUTED" means a human says they carried the decision out.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ai_tool.decision.sec08 import assert_maker_checker

STEPS: tuple[str, ...] = (
    "DETECTED",
    "DIAGNOSED",
    "RECOMMENDED",
    "SIMULATED",
    "PROPOSED",
    "APPROVED",
    "EXECUTED",
    "MEASURED",
    "LEARNED",
    "CLOSED",
)
TERMINAL = frozenset({"CLOSED", "REJECTED", "CANCELLED"})
ALL_STATUSES = frozenset(STEPS) | {"REJECTED", "CANCELLED"}

_NEXT: dict[str, frozenset[str]] = {
    "DETECTED": frozenset({"DIAGNOSED"}),
    "DIAGNOSED": frozenset({"RECOMMENDED"}),
    "RECOMMENDED": frozenset({"SIMULATED", "PROPOSED", "REJECTED"}),
    "SIMULATED": frozenset({"PROPOSED", "REJECTED"}),
    "PROPOSED": frozenset({"APPROVED", "REJECTED"}),
    "APPROVED": frozenset({"EXECUTED"}),
    "EXECUTED": frozenset({"MEASURED"}),
    "MEASURED": frozenset({"LEARNED"}),
    "LEARNED": frozenset({"CLOSED"}),
}


class LifecycleError(ValueError):
    pass


def allowed_next(status: str) -> list[str]:
    if status in TERMINAL:
        return []
    return sorted(_NEXT.get(status, frozenset()) | {"CANCELLED"})


def can_transition(current: str, target: str) -> bool:
    return target in allowed_next(current)


def _proposer(history: list[dict[str, Any]]) -> int | None:
    for h in reversed(history or []):
        if h.get("to") == "PROPOSED":
            return h.get("by_user_id")
    return None


def next_state(
    status: str,
    history: list[dict[str, Any]],
    target: str,
    actor_user_id: int,
    note: str | None = None,
    now: datetime | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Pure transition: returns ``(new_status, new_history)`` or raises ``LifecycleError``/``MakerCheckerError``."""
    if target not in ALL_STATUSES:
        raise LifecycleError("Unknown status.")
    if not can_transition(status, target):
        raise LifecycleError(f"Cannot move from {status} to {target}.")
    if target == "APPROVED":
        assert_maker_checker(_proposer(history), actor_user_id)
    entry = {
        "from": status,
        "to": target,
        "by_user_id": int(actor_user_id),
        "at": (now or datetime.now(timezone.utc)).isoformat(),
        "note": (note or "")[:500] or None,
    }
    return target, [*(history or []), entry]


async def create_case(
    db: AsyncSession,
    *,
    tenant_id: int,
    user_id: int,
    title: str,
    source_type: str | None = None,
    source_ref: str | None = None,
):
    from app.models.ai_enterprise import AiDecisionCase

    title = (title or "").strip()
    if not title:
        raise LifecycleError("title is required")
    case = AiDecisionCase(
        tenant_id=tenant_id,
        title=title[:200],
        source_type=(source_type or None) and source_type[:64],
        source_ref=(source_ref or None) and source_ref[:128],
        status="DETECTED",
        history_json=[],
        created_by_user_id=user_id,
        last_actor_user_id=user_id,
    )
    db.add(case)
    await db.flush()
    return case


async def transition_case(
    db: AsyncSession,
    *,
    tenant_id: int,
    case_id: int,
    actor_user_id: int,
    target: str,
    note: str | None = None,
):
    """Lock the row, check tenant, apply one transition. Caller commits. Returns None when not found."""
    from app.models.ai_enterprise import AiDecisionCase

    case = (
        await db.execute(
            select(AiDecisionCase)
            .where(AiDecisionCase.id == case_id, AiDecisionCase.tenant_id == tenant_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if case is None:
        return None
    new_status, history = next_state(case.status, list(case.history_json or []), target, actor_user_id, note)
    case.status = new_status
    case.history_json = history
    case.last_actor_user_id = actor_user_id
    case.updated_at = datetime.utcnow()
    await db.flush()
    return case


async def list_cases(db: AsyncSession, *, tenant_id: int, limit: int = 50):
    from app.models.ai_enterprise import AiDecisionCase

    limit = max(1, min(int(limit), 200))
    return list(
        (
            await db.execute(
                select(AiDecisionCase)
                .where(AiDecisionCase.tenant_id == tenant_id)
                .order_by(AiDecisionCase.id.desc())
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )

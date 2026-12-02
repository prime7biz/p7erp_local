"""Scheduled governed-exception scan: detect + optional manager digest (never auto-notifies findings).

Findings stay confirm-first via ``POST /governed-ai/exceptions/confirm``.
A once-per-day digest uses ``AiAgentDecision`` with key ``scan_digest:YYYY-MM-DD`` so we do not
need a new table.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.business_date import today_local
from app.common.tenant_feature_keys import is_ai_exception_agents_enabled
from app.database import safe_async_session_rollback
from app.models import Role, Tenant, User
from app.models.ai_agents import AiAgentDecision
from app.modules.governed_ai.detectors import AGENTS, DETECTORS, FINANCE_AGENTS, sort_findings
from app.modules.notifications.service import notify_user

logger = logging.getLogger(__name__)

NOTIFIED_HIDE_DAYS = 3
DISMISSED_HIDE_DAYS = 7
# Scheduled job skips finance/mfg agents that need per-user gates; inbox still shows them live.
SCAN_AGENTS = [a for a in AGENTS if a not in FINANCE_AGENTS and a != "mfg_bottleneck"]
DIGEST_AGENT = "tna_delay"  # stored under an existing agent name (column is short); key carries the digest id


async def _hidden_keys(db: AsyncSession, tenant_id: int) -> set[str]:
    since = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=max(NOTIFIED_HIDE_DAYS, DISMISSED_HIDE_DAYS))
    rows = (
        await db.execute(
            select(AiAgentDecision.exception_key, AiAgentDecision.decision, AiAgentDecision.decided_at).where(
                AiAgentDecision.tenant_id == tenant_id, AiAgentDecision.decided_at >= since
            )
        )
    ).all()
    now = datetime.now(UTC).replace(tzinfo=None)
    hidden: set[str] = set()
    for key, decision, at in rows:
        days = NOTIFIED_HIDE_DAYS if decision == "NOTIFIED" else DISMISSED_HIDE_DAYS
        if at >= now - timedelta(days=days):
            hidden.add(key)
    return hidden


async def _manager_ids(db: AsyncSession, tenant_id: int) -> list[int]:
    return list(
        (
            await db.execute(
                select(User.id)
                .join(Role, Role.id == User.role_id)
                .where(
                    User.tenant_id == tenant_id,
                    User.is_active.is_(True),
                    func.lower(Role.name).in_(("admin", "manager", "owner")),
                )
                .limit(20)
            )
        ).scalars()
    )


async def run_detectors_for_scan(db: AsyncSession, tenant_id: int) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for agent in SCAN_AGENTS:
        try:
            out.extend((await DETECTORS[agent](db, tenant_id))[:50])
        except Exception:
            logger.exception("governed_ai_scan_detector_failed agent=%s tenant_id=%s", agent, tenant_id)
            await safe_async_session_rollback(db)
    return sort_findings(out)


async def scan_tenant(db: AsyncSession, tenant: Tenant) -> dict[str, Any]:
    """Run detectors for one tenant. Optionally notify managers once per business day.

    Never sends per-finding notifications — those still require human confirm.
    """
    tid = tenant.id
    if not is_ai_exception_agents_enabled(tenant.feature_flags):
        return {"tenant_id": tid, "skipped": True, "reason": "flag_off"}

    findings = await run_detectors_for_scan(db, tid)
    hidden = await _hidden_keys(db, tid)
    visible = [f for f in findings if f["key"] not in hidden]
    counts: dict[str, int] = {}
    for f in visible:
        counts[f["agent"]] = counts.get(f["agent"], 0) + 1

    as_of = today_local(tenant)
    digest_key = f"scan_digest:{as_of.isoformat()}"
    notified = 0
    digest_sent = False
    if visible:
        # Serialize same-tenant digest writers (beat + manual overlap) without a new unique constraint.
        await db.execute(select(Tenant.id).where(Tenant.id == tid).with_for_update())
        already = (
            await db.execute(
                select(AiAgentDecision.id).where(
                    AiAgentDecision.tenant_id == tid,
                    AiAgentDecision.exception_key == digest_key,
                )
            )
        ).scalar_one_or_none()
        if already is None:
            managers = await _manager_ids(db, tid)
            top = ", ".join(f["title"] for f in visible[:3])
            body = (
                f"{len(visible)} open AI exception(s) need review. "
                f"Top: {top}. Open Exception agents to confirm notify or dismiss — nothing was emailed automatically."
            )
            for mid in managers:
                notify_user(
                    db,
                    tenant_id=tid,
                    user_id=mid,
                    kind="ai_agent_scan",
                    title=f"AI exceptions: {len(visible)} open",
                    body=body[:2000],
                    href="/app/ai/agents",
                )
                notified += 1
            db.add(
                AiAgentDecision(
                    tenant_id=tid,
                    agent=DIGEST_AGENT,
                    exception_key=digest_key,
                    decision="NOTIFIED",
                    note=f"Scheduled scan digest; counts={counts}",
                    recipients_count=notified,
                    decided_by=None,
                )
            )
            digest_sent = True

    return {
        "tenant_id": tid,
        "skipped": False,
        "open_count": len(visible),
        "counts": counts,
        "digest_sent": digest_sent,
        "managers_notified": notified,
    }

"""Governed AI endpoints.

- Exception agents (flag `ai_exception_agents_enabled`): findings are listed for review; a person
  must confirm before anyone is notified. Every confirm / dismiss is stored and audited.
- Owner brief: counts + optional AI narrative; sending it to managers needs confirmation.
- Dashboard metric cards (flag `ai_dashboard_cards_enabled`): a question picks ONE metric from a
  whitelisted catalog; values come from fixed queries.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.auth import get_current_user
from app.common.permissions import (
    PERMISSION_MIS_REPORT_VIEW,
    assert_delegate_manager_or_permission,
    assert_soft_permission_allowed,
)
from app.common.tenant import require_tenant
from app.common.tenant_feature_keys import (
    is_ai_dashboard_cards_enabled,
    is_ai_exception_agents_enabled,
    is_finance_ai_insights_v2_enabled,
    is_finance_control_tower_v2_enabled,
)
from app.database import get_db, safe_async_session_rollback
from app.models import Role, Tenant, User
from app.models.ai_agents import AiAgentDecision
from app.modules.ai_tool.audit import log_ai_event
from app.modules.ai_tool.authz import has_tool_permission
from app.modules.ai_tool.screen_context import can_access_module
from app.modules.governed_ai.detectors import AGENTS, DETECTORS, FINANCE_AGENTS, MFG_AGENTS, sort_findings
from app.modules.governed_ai.metrics import BY_ID, CATALOG, Metric, match_metric
from app.modules.notifications.service import notify_user

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/governed-ai", tags=["governed-ai"])

AGENT_PERMISSION = {
    "tna_delay": "merch.access",
    "lc_expiry": "trade.access",
    "bom_shortfall": "merch.access",
    "finance_exceptions": "finance.access",
    "mfg_bottleneck": "production.planning.read",
    "material_watchlist": "inventory.access",
    "qc_reject_unclaimed": "inventory.access",
    "commercial_drift": "merch.access",
}
NOTIFIED_HIDE_DAYS = 3
DISMISSED_HIDE_DAYS = 7
CONFIRM_PERMISSION = "ai.agents.confirm"
BRIEF_TIMEOUT_SECONDS = 20


def _tenant_guard(user: User, tenant: Tenant) -> None:
    if user.tenant_id != tenant.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant mismatch")


def _agents_guard(user: User, tenant: Tenant) -> None:
    _tenant_guard(user, tenant)
    if not is_ai_exception_agents_enabled(tenant.feature_flags):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "FEATURE_DISABLED", "message": "AI exception agents are not enabled for this company."},
        )


def _cards_guard(user: User, tenant: Tenant) -> None:
    _tenant_guard(user, tenant)
    if not is_ai_dashboard_cards_enabled(tenant.feature_flags):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "FEATURE_DISABLED", "message": "Ask-a-metric dashboard cards are not enabled for this company."},
        )


async def _can_confirm(db: AsyncSession, user: User, tenant: Tenant) -> bool:
    try:
        await assert_delegate_manager_or_permission(db, user, tenant.id, permission_key=CONFIRM_PERMISSION)
        return True
    except HTTPException:
        return False


async def _agent_allowed(db: AsyncSession, tenant: Tenant, user: User, agent: str) -> bool:
    if not await can_access_module(db, tenant, user, AGENT_PERMISSION[agent]):
        return False
    if agent in MFG_AGENTS:
        from app.modules.mfg_intelligence.flags import predictive_on

        return predictive_on(tenant)
    if agent in FINANCE_AGENTS:
        # Finance agents also need the finance AI flag, the source Control Tower flag, the fail-closed finance AI key
        # and the report view key.
        flags = tenant.feature_flags
        if not is_finance_ai_insights_v2_enabled(flags) or not is_finance_control_tower_v2_enabled(flags):
            return False
        if not await has_tool_permission(db, user, "ai.tools.finance.read"):
            return False
        try:
            await assert_soft_permission_allowed(db, user, tenant.id, permission_key=PERMISSION_MIS_REPORT_VIEW)
        except HTTPException:
            return False
    return True


async def _allowed_agents(db: AsyncSession, tenant: Tenant, user: User) -> list[str]:
    return [a for a in AGENTS if await _agent_allowed(db, tenant, user, a)]


async def _run_agents(db: AsyncSession, tenant_id: int, agents: list[str]) -> list[dict[str, Any]]:
    """Run detectors. Callers must finish permission checks first (a failed detector rolls back)."""
    out: list[dict[str, Any]] = []
    for agent in agents:
        try:
            out.extend((await DETECTORS[agent](db, tenant_id))[:50])
        except Exception:
            # One broken detector must not hide the others.
            logger.exception("governed_ai_detector_failed agent=%s tenant_id=%s", agent, tenant_id)
            await safe_async_session_rollback(db)
    return out


async def _hidden_keys(db: AsyncSession, tenant_id: int) -> set[str]:
    since = datetime.utcnow() - timedelta(days=max(NOTIFIED_HIDE_DAYS, DISMISSED_HIDE_DAYS))
    rows = (
        await db.execute(
            select(AiAgentDecision.exception_key, AiAgentDecision.decision, AiAgentDecision.decided_at).where(
                AiAgentDecision.tenant_id == tenant_id, AiAgentDecision.decided_at >= since
            )
        )
    ).all()
    now = datetime.utcnow()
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


async def _recipients(db: AsyncSession, tenant_id: int, finding: dict[str, Any]) -> list[int]:
    assignee = finding.get("assignee_user_id")
    if assignee:
        ok = (
            await db.execute(
                select(User.id).where(User.id == assignee, User.tenant_id == tenant_id, User.is_active.is_(True))
            )
        ).scalar_one_or_none()
        if ok:
            return [ok]
    return await _manager_ids(db, tenant_id)


def _public(f: dict[str, Any], recipients_hint: str) -> dict[str, Any]:
    if f.get("agent") in FINANCE_AGENTS:
        action = {"type": "acknowledge", "label": "Acknowledge (hide for 7 days)"}
    else:
        action = {"type": "notify", "label": recipients_hint}
    return {**{k: v for k, v in f.items() if k != "assignee_user_id"}, "suggested_action": action}


# ---------------------------------------------------------------- exception agents


@router.get("/exceptions")
async def list_exceptions(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _agents_guard(user, tenant)
    tid = tenant.id
    agents = await _allowed_agents(db, tenant, user)
    can_confirm = await _can_confirm(db, user, tenant)
    findings = await _drop_mfg_material_without_inventory(db, tenant, user, await _run_agents(db, tid, agents))
    hidden = await _hidden_keys(db, tid)
    visible = [f for f in findings if f["key"] not in hidden]
    counts = {a: sum(1 for f in visible if f["agent"] == a) for a in agents}
    return {
        "agents": [{"id": a, "label": AGENTS[a], "count": counts[a]} for a in agents],
        "can_confirm": can_confirm,
        "hidden_recently": len(findings) - len(visible),
        "items": [
            _public(f, "Notify the assignee" if f.get("assignee_user_id") else "Notify managers")
            for f in sort_findings(visible)
        ],
    }


class ConfirmBody(BaseModel):
    key: str = Field(..., min_length=3, max_length=160)
    decision: Literal["notify", "dismiss"]
    note: str | None = Field(default=None, max_length=500)


@router.post("/exceptions/confirm")
async def confirm_exception(
    body: ConfirmBody,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _agents_guard(user, tenant)
    tid, uid = tenant.id, user.id
    if not await _can_confirm(db, user, tenant):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Requires admin/manager role or permission '{CONFIRM_PERMISSION}'",
        )
    agent = next((a for a in AGENTS if body.key.startswith(_key_prefix(a))), None)
    if agent is None:
        raise HTTPException(status_code=400, detail="Unknown finding")
    if not await _agent_allowed(db, tenant, user, agent):
        raise HTTPException(status_code=403, detail="You cannot act on this finding")
    if body.key.startswith(MFG_MATERIAL_KEY_PREFIX) and not await _may_see_mfg_material(db, tenant, user):
        raise HTTPException(status_code=403, detail="Material recommendations need inventory read access")
    if agent in FINANCE_AGENTS and body.decision != "dismiss":
        raise HTTPException(status_code=400, detail="Finance findings can only be acknowledged (decision 'dismiss')")
    # Re-detect server-side: never trust a finding sent by the browser.
    current = {f["key"]: f for f in await _run_agents(db, tid, [agent])}
    finding = current.get(body.key)
    if finding is None:
        raise HTTPException(status_code=409, detail="This finding is no longer open. Refresh the list.")

    recipients: list[int] = []
    if body.decision == "notify":
        recipients = [r for r in await _recipients(db, tid, finding) if r != uid]
    note = (body.note or "").strip() or None
    decision = AiAgentDecision(
        tenant_id=tid,
        agent=agent,
        exception_key=body.key,
        decision="NOTIFIED" if body.decision == "notify" else "DISMISSED",
        note=note,
        recipients_count=len(recipients),
        decided_by=uid,
    )
    db.add(decision)
    if agent in MFG_AGENTS:
        # Plan 15 section 17.9: DISMISSED on a Phase 4 finding = REJECTED on the finding (shared writer).
        from app.modules.mfg_planning.predictive_writer import mark_rejected_from_governed

        finding_id = _mfg_finding_id(body.key)
        if finding_id is not None:
            decision.finding_id = finding_id if body.decision == "dismiss" else None
            if body.decision == "dismiss":
                await mark_rejected_from_governed(db, tid, finding_id)
    for rid in recipients:
        notify_user(
            db,
            tenant_id=tid,
            user_id=rid,
            kind="ai_agent",
            title=f"[{AGENTS[agent]}] {finding['title']}"[:200],
            body=(f"{finding['detail']} {finding['recommended_action']}" + (f" Note: {note}" if note else ""))[:1000],
            href=finding.get("href"),
            actor_user_id=uid,
        )
    await log_ai_event(
        db,
        tenant_id=tid,
        user_id=uid,
        action="AGENT_ACTION_CONFIRMED" if body.decision == "notify" else "AGENT_FINDING_DISMISSED",
        resource=f"governed_ai.{agent}",
        details=finding["title"][:300],
        details_json={"key": body.key, "recipients": len(recipients), "note": bool(note)},
        decision="allow",
        approval_status="approved" if body.decision == "notify" else "rejected",
    )
    await db.commit()
    return {"ok": True, "decision": decision.decision, "recipients": len(recipients)}


def _key_prefix(agent: str) -> str:
    return {
        "tna_delay": "tna_action_overdue:",
        "lc_expiry": "trade_lc_expiry_soon:",
        "bom_shortfall": "bom_shortfall:",
        "finance_exceptions": "finance_exception:",
        "mfg_bottleneck": "mfg_",
        # Wave 2 detectors — keys are "{agent}:..."
        "material_watchlist": "material_watchlist:",
        "qc_reject_unclaimed": "qc_reject_unclaimed:",
        "commercial_drift": "commercial_drift:",
    }[agent]


MFG_MATERIAL_KEY_PREFIX = "mfg_late_material:"


async def _may_see_mfg_material(db: AsyncSession, tenant: Tenant, user: User) -> bool:
    """Same inventory-read rule as the Manufacturing Intelligence /recommendations list (RBAC enforce only)."""
    from app.modules.mfg_intelligence.router import _may_see_material_detail

    return await _may_see_material_detail(db, user, tenant)


async def _drop_mfg_material_without_inventory(
    db: AsyncSession, tenant: Tenant, user: User, findings: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    if not any(f["key"].startswith(MFG_MATERIAL_KEY_PREFIX) for f in findings):
        return findings
    if await _may_see_mfg_material(db, tenant, user):
        return findings
    return [f for f in findings if not f["key"].startswith(MFG_MATERIAL_KEY_PREFIX)]


def _mfg_finding_id(key: str) -> int | None:
    """`mfg_<kind>:<finding id>` -> finding id."""
    tail = key.rsplit(":", 1)[-1]
    return int(tail) if tail.isdigit() else None


# ---------------------------------------------------------------- owner brief


async def _brief_payload(db: AsyncSession, tenant: Tenant, user: User) -> dict[str, Any]:
    tid = tenant.id
    # Finance findings never enter the owner brief: its narrative is not validated against a fact catalog.
    agents = [a for a in await _allowed_agents(db, tenant, user) if a not in FINANCE_AGENTS]
    # Phase 4 findings join the (LLM-worded) brief only when the predictive AI text switch is on (plan 15 D28).
    from app.modules.mfg_intelligence.flags import predictive_ai_text_on

    if not predictive_ai_text_on(tenant):
        agents = [a for a in agents if a not in MFG_AGENTS]
    brief_metrics = [
        BY_ID[mid]
        for mid in ("open_orders", "late_orders", "orders_due_14d", "vouchers_in_workflow", "open_pos")
        if await can_access_module(db, tenant, user, BY_ID[mid].permission)
    ]
    findings = sort_findings(await _drop_mfg_material_without_inventory(db, tenant, user, await _run_agents(db, tid, agents)))
    metrics: dict[str, Any] = {}
    for m in brief_metrics:
        try:
            metrics[m.label] = (await m.compute(db, tid))["value"]
        except Exception:
            logger.exception("governed_ai_brief_metric_failed metric=%s", m.id)
            await safe_async_session_rollback(db)
    counts = {AGENTS[a]: sum(1 for f in findings if f["agent"] == a) for a in agents}
    highlights = [{"title": f["title"], "detail": f["detail"], "href": f.get("href"), "severity": f["severity"]} for f in findings[:5]]
    lines = [f"{k}: {v}" for k, v in metrics.items()]
    lines += [f"{k} exceptions: {v}" for k, v in counts.items()]
    rules_text = "Today: " + "; ".join(lines) + "." if lines else "Nothing to report."
    if highlights:
        rules_text += " Top items: " + " | ".join(h["title"] for h in highlights[:3]) + "."
    return {"metrics": metrics, "exception_counts": counts, "highlights": highlights, "rules_text": rules_text}


@router.get("/owner-brief")
async def owner_brief(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    use_ai: bool = True,
):
    from app.common.business_date import today_local
    from app.modules.governed_ai.owner_brief_precompute import read_precomputed_owner_brief

    _agents_guard(user, tenant)
    tid, uid = tenant.id, user.id
    payload = await _brief_payload(db, tenant, user)
    narrative, source = payload["rules_text"], "rules"
    precomputed = await read_precomputed_owner_brief(tid, today_local(tenant))
    if use_ai:
        try:
            from app.common.gemini_client import generate_text_for_tenant

            prompt = (
                "Write a 4-6 sentence morning brief for the owner of a garment factory / buying house. "
                "Use ONLY these figures; do not invent numbers. Mention the most urgent items first.\n"
                f"Figures: {payload['metrics']}\nExceptions: {payload['exception_counts']}\n"
                f"Top items: {[h['title'] + ' — ' + h['detail'] for h in payload['highlights']]}"
            )
            text = await asyncio.wait_for(
                generate_text_for_tenant(db, tid, uid, "brief", prompt), timeout=BRIEF_TIMEOUT_SECONDS
            )
            if text and len(text.strip()) > 20:
                narrative, source = text.strip(), "ai"
        except Exception:
            logger.info("governed_ai_brief_ai_unavailable tenant_id=%s", tid)
            await safe_async_session_rollback(db)
    await log_ai_event(
        db,
        tenant_id=tid,
        user_id=uid,
        action="OWNER_BRIEF_GENERATED",
        resource="governed_ai.owner_brief",
        details=narrative[:300],
        details_json={"source": source, "had_precompute": bool(precomputed)},
        decision="allow",
    )
    await db.commit()
    return {
        **payload,
        "narrative": narrative,
        "source": source,
        "precomputed": bool(precomputed),
        "precomputed_rules_text": (precomputed or {}).get("rules_text") if precomputed else None,
        "generated_at": datetime.utcnow().isoformat() + "Z",
    }


class SendBriefBody(BaseModel):
    narrative: str = Field(..., min_length=10, max_length=4000)


@router.post("/owner-brief/send")
async def send_owner_brief(
    body: SendBriefBody,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _agents_guard(user, tenant)
    if not await _can_confirm(db, user, tenant):
        raise HTTPException(status_code=403, detail=f"Requires admin/manager role or permission '{CONFIRM_PERMISSION}'")
    recipients = [r for r in await _manager_ids(db, tenant.id) if r != user.id]
    for rid in recipients:
        notify_user(
            db,
            tenant_id=tenant.id,
            user_id=rid,
            kind="ai_brief",
            title="Owner brief",
            body=body.narrative[:1000],
            href="/app/ai/agents",
            actor_user_id=user.id,
        )
    await log_ai_event(
        db,
        tenant_id=tenant.id,
        user_id=user.id,
        action="OWNER_BRIEF_SENT",
        resource="governed_ai.owner_brief",
        details=body.narrative[:300],
        details_json={"recipients": len(recipients)},
        decision="allow",
        approval_status="approved",
    )
    await db.commit()
    return {"ok": True, "recipients": len(recipients)}


# ---------------------------------------------------------------- metric cards


async def _allowed_metrics(db: AsyncSession, tenant: Tenant, user: User) -> list[Metric]:
    return [m for m in CATALOG if await can_access_module(db, tenant, user, m.permission)]


def _metric_meta(m: Metric) -> dict[str, Any]:
    return {"id": m.id, "label": m.label, "description": m.description, "unit": m.unit, "href": m.href}


@router.get("/metrics")
async def list_metrics(
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _cards_guard(user, tenant)
    return {"items": [_metric_meta(m) for m in await _allowed_metrics(db, tenant, user)]}


async def _value(db: AsyncSession, tenant_id: int, m: Metric) -> dict[str, Any]:
    try:
        return await m.compute(db, tenant_id)
    except Exception:
        logger.exception("governed_ai_metric_failed metric=%s tenant_id=%s", m.id, tenant_id)
        await safe_async_session_rollback(db)
        raise HTTPException(status_code=503, detail="This figure could not be calculated right now") from None


@router.get("/metrics/{metric_id}")
async def get_metric(
    metric_id: str,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _cards_guard(user, tenant)
    m = BY_ID.get(metric_id)
    if m is None or not await can_access_module(db, tenant, user, m.permission):
        raise HTTPException(status_code=404, detail="Metric not found")
    return {**_metric_meta(m), **await _value(db, tenant.id, m)}


class AskBody(BaseModel):
    question: str = Field(..., min_length=2, max_length=300)


@router.post("/metrics/ask")
async def ask_metric(
    body: AskBody,
    tenant: Tenant = Depends(require_tenant),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _cards_guard(user, tenant)
    tid, uid = tenant.id, user.id
    allowed = await _allowed_metrics(db, tenant, user)
    allowed_ids = {m.id for m in allowed}
    metric, suggestions = match_metric(body.question, allowed_ids)
    method = "keywords"
    if metric is None and allowed:
        try:
            from app.common.gemini_client import generate_text_for_tenant

            menu = "\n".join(f"{m.id}: {m.label} — {m.description}" for m in allowed)
            prompt = (
                "Pick the ONE metric id that best answers the question, or reply NONE. "
                "Reply with the id only.\n"
                f"Metrics:\n{menu}\nQuestion: {body.question}"
            )
            raw = await asyncio.wait_for(
                generate_text_for_tenant(db, tid, uid, "brief", prompt), timeout=BRIEF_TIMEOUT_SECONDS
            )
            pick = (raw or "").strip().split()[0].strip("`'\".,") if raw and raw.strip() else ""
            if pick in allowed_ids:
                metric, method = BY_ID[pick], "ai"
        except Exception:
            await safe_async_session_rollback(db)
    await log_ai_event(
        db,
        tenant_id=tid,
        user_id=uid,
        action="METRIC_QUESTION",
        resource="governed_ai.metrics",
        details=body.question[:300],
        details_json={"metric_id": metric.id if metric else None, "method": method},
        decision="allow" if metric else "warn",
    )
    await db.commit()
    if metric is None:
        return {
            "matched": False,
            "message": "I can only answer from the metric list. Try one of these.",
            "suggestions": [_metric_meta(BY_ID[i]) for i in suggestions if i in BY_ID],
        }
    return {
        "matched": True,
        "method": method,
        "metric": {**_metric_meta(metric), **await _value(db, tid, metric)},
        "suggestions": [_metric_meta(BY_ID[i]) for i in suggestions if i in BY_ID],
    }

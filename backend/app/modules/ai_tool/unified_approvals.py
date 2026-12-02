"""Wave 3 / P2-2: unified AI approvals inbox (read + delegate approve/reject).

Behind tenant flag ``ai_unified_approvals_enabled`` (strict true, default OFF).
Does not replace existing artifact / governance / automation endpoints — it aggregates
pending items and routes approve/reject to the same services those UIs already use.

Action-run drafts: owner can Confirm (token required) or Cancel from this inbox;
other users still see the row but cannot decide it.

Wave 3: also surfaces governed-AI exception findings (confirm-first notify / dismiss)
when ``ai_exception_agents_enabled`` is on and the user may confirm.
"""

from __future__ import annotations

import zlib
from datetime import datetime
from typing import Literal

from fastapi import HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.tenant_feature_keys import (
    is_ai_exception_agents_enabled,
    is_ai_unified_approvals_enabled,
)
from app.models import Role, Tenant, User
from app.models.ai_tool import AiActionRun
from app.modules.ai_tool.artifacts import service as artifact_svc
from app.modules.ai_tool.authz import ensure_tenant_access, require_ai_access
from app.modules.erp_ai_phases import governance_service as gov_svc
from app.modules.erp_ai_phases.feature_flags import is_phase_enabled

ApprovalSource = Literal["artifact", "governance", "action_run", "governed_ai"]
ApprovalStatusFilter = Literal["pending", "all"]


class UnifiedApprovalItem(BaseModel):
    source: ApprovalSource
    id: int
    title: str
    status: str
    summary: str | None = None
    created_at: str | None = None
    href: str
    can_approve: bool = False
    can_reject: bool = False
    risk_level: str | None = None
    # Governed-AI findings are keyed by string; id is a stable crc32 for URL paths.
    exception_key: str | None = None
    # Hint only (****xxxx); plain token is never returned from the list.
    confirmation_token_hint: str | None = None


class UnifiedApprovalListResponse(BaseModel):
    enabled: bool
    items: list[UnifiedApprovalItem]
    counts: dict[str, int] = Field(default_factory=dict)


class UnifiedApprovalDecisionRequest(BaseModel):
    comments: str | None = Field(default=None, max_length=2000)
    exception_key: str | None = Field(default=None, max_length=160)
    # Required when approving source=action_run (same one-time token as Drafts).
    confirmation_token: str | None = Field(default=None, max_length=128)


class UnifiedApprovalDecisionResponse(BaseModel):
    source: ApprovalSource
    id: int
    status: str
    detail: str | None = None


_ADMIN_ROLES = frozenset({"admin", "super_admin", "superadmin", "owner"})


def _require_flag(tenant: Tenant) -> None:
    if not is_ai_unified_approvals_enabled(tenant.feature_flags):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Unified AI approvals are not enabled for this company.",
        )


async def _is_admin(db: AsyncSession, user: User) -> bool:
    if not user.role_id:
        return False
    role = await db.get(Role, user.role_id)
    name = (role.name if role else "") or ""
    return name.strip().lower() in _ADMIN_ROLES


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.isoformat()


def exception_key_to_id(key: str) -> int:
    """Stable positive int for path params (crc32); real lookup uses ``exception_key``)."""
    return zlib.crc32((key or "").encode("utf-8")) & 0x7FFFFFFF or 1


def approval_deep_link(source: ApprovalSource, record_id: int, *, exception_key: str | None = None) -> str:
    """Stable Automation deep link for a unified-approval row (P2-2 polish)."""
    rid = int(record_id)
    if source == "artifact":
        return f"/app/ai/automation?tab=approvals&highlight=artifact-{rid}"
    if source == "governance":
        return f"/app/ai/automation?tab=governance&highlight={rid}"
    if source == "governed_ai":
        key = exception_key or str(rid)
        return f"/app/ai/automation?tab=approvals&highlight=governed-{key}"
    return f"/app/ai/automation?tab=drafts&highlight={rid}"


async def list_unified_approvals(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    status_filter: ApprovalStatusFilter = "pending",
    limit: int = 50,
) -> UnifiedApprovalListResponse:
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    if not is_ai_unified_approvals_enabled(tenant.feature_flags):
        return UnifiedApprovalListResponse(enabled=False, items=[], counts={})

    cap = max(1, min(100, limit))
    per_source = max(1, min(50, cap))
    items: list[UnifiedApprovalItem] = []
    counts = {"artifact": 0, "governance": 0, "action_run": 0, "governed_ai": 0}
    is_admin = await _is_admin(db, user)

    art_status = "pending_review" if status_filter == "pending" else None
    artifacts = await artifact_svc.list_artifacts_for_tenant(
        db, tenant_id=tenant.id, status=art_status, limit=per_source
    )
    for row in artifacts:
        pending = row.status == "pending_review"
        counts["artifact"] += 1
        items.append(
            UnifiedApprovalItem(
                source="artifact",
                id=row.id,
                title=f"{row.artifact_type}: {row.source_tool}",
                status=row.status,
                summary=(row.artifact_code or None),
                created_at=_iso(row.created_at),
                href=approval_deep_link("artifact", row.id),
                can_approve=pending,
                can_reject=pending,
            )
        )

    if is_phase_enabled("ai_controlled_automation", tenant=tenant):
        gov_status = "proposed" if status_filter == "pending" else None
        proposals = await gov_svc.list_proposals(
            db, tenant_id=tenant.id, status_filter=gov_status, limit=per_source
        )
        for row in proposals:
            pending = row.status == "proposed"
            counts["governance"] += 1
            items.append(
                UnifiedApprovalItem(
                    source="governance",
                    id=row.id,
                    title=f"Governance: {row.rule_code}",
                    status=row.status,
                    summary=None,
                    created_at=_iso(row.created_at),
                    href=approval_deep_link("governance", row.id),
                    can_approve=pending and is_admin,
                    can_reject=pending and is_admin,
                )
            )

    run_q = select(AiActionRun).where(AiActionRun.tenant_id == tenant.id)
    if status_filter == "pending":
        run_q = run_q.where(AiActionRun.status == "PROPOSED")
    run_q = run_q.order_by(AiActionRun.created_at.desc()).limit(per_source)
    runs = list((await db.execute(run_q)).scalars().all())
    for row in runs:
        counts["action_run"] += 1
        pending = row.status == "PROPOSED"
        owned = row.user_id == user.id
        hint = f"****{row.confirmation_token_last4}" if owned and row.confirmation_token_last4 else None
        items.append(
            UnifiedApprovalItem(
                source="action_run",
                id=row.id,
                title=f"Draft action: {row.action_key}",
                status=row.status,
                summary=(row.preview_text or row.prompt_text or "")[:240] or None,
                created_at=_iso(row.created_at),
                href=approval_deep_link("action_run", row.id),
                # Owner may Confirm (token) or Cancel from this inbox.
                can_approve=pending and owned,
                can_reject=pending and owned,
                risk_level=row.risk_level,
                confirmation_token_hint=hint,
            )
        )

    # Governed-AI exception findings (live detectors; pending only — no stored history here).
    if is_ai_exception_agents_enabled(tenant.feature_flags) and status_filter in ("pending", "all"):
        from app.modules.governed_ai.detectors import FINANCE_AGENTS
        from app.modules.governed_ai.router import list_exceptions

        try:
            payload = await list_exceptions(tenant=tenant, user=user, db=db)
        except HTTPException:
            payload = None
        if payload and payload.get("can_confirm"):
            for finding in (payload.get("items") or [])[:per_source]:
                key = str(finding.get("key") or "")
                if not key:
                    continue
                agent = str(finding.get("agent") or "")
                is_finance = agent in FINANCE_AGENTS
                rid = exception_key_to_id(key)
                counts["governed_ai"] += 1
                items.append(
                    UnifiedApprovalItem(
                        source="governed_ai",
                        id=rid,
                        title=f"[{finding.get('agent_label') or agent}] {finding.get('title') or key}"[:200],
                        status="pending_confirm",
                        summary=(finding.get("detail") or "")[:240] or None,
                        created_at=None,
                        href=str(finding.get("href") or approval_deep_link("governed_ai", rid, exception_key=key)),
                        # Finance findings are acknowledge-only (dismiss).
                        can_approve=not is_finance,
                        can_reject=True,
                        risk_level=str(finding.get("severity") or "") or None,
                        exception_key=key,
                    )
                )

    items.sort(key=lambda x: x.created_at or "", reverse=True)
    return UnifiedApprovalListResponse(
        enabled=True,
        items=items[:cap],
        counts=counts,
    )


async def decide_unified_approval(
    db: AsyncSession,
    *,
    tenant: Tenant,
    user: User,
    source: ApprovalSource,
    record_id: int,
    decision: Literal["approve", "reject"],
    comments: str | None,
    exception_key: str | None = None,
    confirmation_token: str | None = None,
) -> UnifiedApprovalDecisionResponse:
    ensure_tenant_access(user, tenant)
    await require_ai_access(db, user)
    _require_flag(tenant)

    if source == "action_run":
        from app.modules.ai_tool.automation import cancel_proposed_action, confirm_and_execute_action

        if decision == "approve":
            token = (confirmation_token or "").strip()
            if not token:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="confirmation_token is required to confirm a draft action.",
                )
            run, _output, error = await confirm_and_execute_action(
                db,
                tenant_id=tenant.id,
                user=user,
                action_run_id=record_id,
                confirmation_token=token,
            )
            if run is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=error or "Action run not found",
                )
            # Token accepted and run left PROPOSED → deny (bad token / ownership).
            # EXECUTED / FAILED means the one-time confirm already consumed the draft.
            if run.status == "PROPOSED":
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=error or "Action confirmation blocked",
                )
            return UnifiedApprovalDecisionResponse(
                source=source,
                id=run.id,
                status=run.status,
                detail=error or run.action_key,
            )

        run, error = await cancel_proposed_action(
            db,
            tenant_id=tenant.id,
            user=user,
            action_run_id=record_id,
        )
        if error or not run:
            code = status.HTTP_404_NOT_FOUND if run is None else status.HTTP_403_FORBIDDEN
            raise HTTPException(status_code=code, detail=error or "Action cancel blocked")
        return UnifiedApprovalDecisionResponse(
            source=source,
            id=run.id,
            status=run.status,
            detail=comments,
        )

    if source == "governed_ai":
        key = (exception_key or "").strip()
        if not key:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="exception_key is required for governed_ai decisions.",
            )
        if exception_key_to_id(key) != int(record_id):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="exception_key does not match record id.",
            )
        from app.modules.governed_ai.router import ConfirmBody, confirm_exception

        gov_decision = "notify" if decision == "approve" else "dismiss"
        result = await confirm_exception(
            body=ConfirmBody(key=key, decision=gov_decision, note=comments),
            tenant=tenant,
            user=user,
            db=db,
        )
        return UnifiedApprovalDecisionResponse(
            source=source,
            id=record_id,
            status=str(result.get("decision") or gov_decision),
            detail=key,
        )

    if source == "artifact":
        if decision == "approve":
            row = await artifact_svc.approve_artifact(
                db,
                tenant_id=tenant.id,
                artifact_id=record_id,
                reviewer=user,
                comments=comments,
            )
            if not row:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Artifact not found or cannot be updated in its current state.",
                )
            # P2-2 single-artifact merge: approve then commit in one inbox action.
            # Default = simulation; with ai_l4_draft_inquiry_v1 a sales-inquiry draft can be a real DRAFT row.
            committed, erp_result, commit_err = await artifact_svc.commit_artifact(
                db,
                tenant_id=tenant.id,
                artifact_id=row.id,
                user=user,
            )
            if committed is not None and committed.status == "committed":
                detail = None
                if isinstance(erp_result, dict):
                    detail = str(
                        erp_result.get("message")
                        or erp_result.get("inquiry_code")
                        or erp_result.get("voucher_no")
                        or erp_result.get("grn_no")
                        or "Simulation commit completed."
                    )
                return UnifiedApprovalDecisionResponse(
                    source=source,
                    id=committed.id,
                    status=committed.status,
                    detail=detail,
                )
            # Approved but commit failed — leave approved so the dedicated Commit UI can retry.
            return UnifiedApprovalDecisionResponse(
                source=source,
                id=row.id,
                status=row.status,
                detail=commit_err or "Approved; simulation commit did not complete.",
            )
        row = await artifact_svc.reject_artifact(
            db,
            tenant_id=tenant.id,
            artifact_id=record_id,
            reviewer=user,
            comments=comments,
        )
        if not row:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Artifact not found or cannot be updated in its current state.",
            )
        return UnifiedApprovalDecisionResponse(source=source, id=row.id, status=row.status)

    # governance
    if not is_phase_enabled("ai_controlled_automation", tenant=tenant):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Controlled automation is not enabled for this company.",
        )
    if not await _is_admin(db, user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin only")
    if decision == "approve":
        row = await gov_svc.approve_proposal(
            db, tenant_id=tenant.id, proposal_id=record_id, approver_user_id=user.id
        )
    else:
        row = await gov_svc.reject_proposal(
            db,
            tenant_id=tenant.id,
            proposal_id=record_id,
            reviewer_user_id=user.id,
            reason=comments,
        )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Proposal not found")
    return UnifiedApprovalDecisionResponse(source=source, id=row.id, status=row.status)

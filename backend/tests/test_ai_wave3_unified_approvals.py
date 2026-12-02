"""Wave 3 / P2-2: unified AI approvals inbox (flag OFF by default)."""

from __future__ import annotations

import uuid

import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient

from app.common.auth import create_access_token
from app.database import get_db
from app.main import app
from app.models import User
from app.models.ai_controlled_action import AiControlledActionProposal
from app.models.ai_tool import AiApprovalArtifact
from app.modules.ai_tool.unified_approvals import (
    approval_deep_link,
    decide_unified_approval,
    list_unified_approvals,
)
from tests.go_live_fixtures import create_admin_tenant_with_user


def test_approval_deep_link_contract():
    """P2-2 polish: each source deep-links to the right Automation tab + highlight."""
    assert approval_deep_link("artifact", 12) == "/app/ai/automation?tab=approvals&highlight=artifact-12"
    assert approval_deep_link("governance", 7) == "/app/ai/automation?tab=governance&highlight=7"
    assert approval_deep_link("action_run", 99) == "/app/ai/automation?tab=drafts&highlight=99"
    assert (
        approval_deep_link("governed_ai", 1, exception_key="bom_shortfall:9")
        == "/app/ai/automation?tab=approvals&highlight=governed-bom_shortfall:9"
    )


@pytest.mark.asyncio
async def test_unified_approvals_disabled_by_default(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    out = await list_unified_approvals(db, tenant=tenant, user=user)
    assert out.enabled is False
    assert out.items == []


@pytest.mark.asyncio
async def test_unified_approvals_lists_pending_artifact(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {**(tenant.feature_flags or {}), "ai_unified_approvals_enabled": True}
    await db.flush()

    row = AiApprovalArtifact(
        tenant_id=tenant.id,
        user_id=user.id,
        artifact_code="ART-W3-1",
        artifact_type="sales_inquiry",
        source_tool="create_sales_inquiry",
        source_module="merch",
        status="pending_review",
        original_input_json={},
        generated_payload_json={"customer_id": 1, "items": [], "raw_notes": "x"},
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)

    out = await list_unified_approvals(db, tenant=tenant, user=user, status_filter="pending")
    assert out.enabled is True
    assert out.counts.get("artifact", 0) >= 1
    match = next(i for i in out.items if i.source == "artifact" and i.id == row.id)
    assert match.can_approve is True
    assert match.can_reject is True
    assert match.href == approval_deep_link("artifact", row.id)


@pytest.mark.asyncio
async def test_unified_approvals_history_hides_actions_for_reviewed_artifact(db_session_integration):
    """History (status=all) may include non-pending rows; can_approve only when pending_review."""
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {**(tenant.feature_flags or {}), "ai_unified_approvals_enabled": True}
    await db.flush()

    done = AiApprovalArtifact(
        tenant_id=tenant.id,
        user_id=user.id,
        artifact_code="ART-W3-DONE",
        artifact_type="sales_inquiry",
        source_tool="create_sales_inquiry",
        source_module="merch",
        status="approved",
        original_input_json={},
        generated_payload_json={"customer_id": 1, "items": [], "raw_notes": "x"},
    )
    db.add(done)
    await db.commit()
    await db.refresh(done)

    out = await list_unified_approvals(db, tenant=tenant, user=user, status_filter="all")
    match = next(i for i in out.items if i.source == "artifact" and i.id == done.id)
    assert match.can_approve is False
    assert match.can_reject is False
    assert match.href == f"/app/ai/automation?tab=approvals&highlight=artifact-{done.id}"


@pytest.mark.asyncio
async def test_unified_approvals_http_flag_off_returns_empty(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    token = create_access_token(
        user.id, tenant_id=tenant.id, session_version=user.auth_session_version
    )

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            res = await client.get(
                "/api/v1/ai-tool/approvals",
                headers={
                    "Authorization": f"Bearer {token}",
                    "X-Tenant-Id": str(tenant.id),
                },
            )
            assert res.status_code == 200
            body = res.json()
            assert body["enabled"] is False
            assert body["items"] == []
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_unified_approvals_action_run_confirm_requires_token_and_owner(
    db_session_integration,
):
    """P2-2: inbox can confirm (token) or cancel owned PROPOSED drafts."""
    from app.modules.ai_tool.automation import propose_action

    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    other_tenant, other_user, _ = await create_admin_tenant_with_user(db)
    # Same-tenant second user for ownership check.
    other = User(
        tenant_id=tenant.id,
        email=f"peer-{uuid.uuid4().hex[:8]}@example.com",
        username=f"peer_{uuid.uuid4().hex[:6]}",
        password_hash=user.password_hash,
        role_id=user.role_id,
        is_active=True,
    )
    db.add(other)
    tenant.feature_flags = {**(tenant.feature_flags or {}), "ai_unified_approvals_enabled": True}
    await db.flush()

    _rule, _proposal, run = await propose_action(
        db,
        tenant_id=tenant.id,
        user=user,
        prompt="Remind me to follow up on order delivery next week",
        request_id=uuid.uuid4().hex,
        session_id=None,
        message_id=None,
    )
    assert run is not None
    token = getattr(run, "_plain_confirmation_token")
    await db.flush()

    listed = await list_unified_approvals(db, tenant=tenant, user=user, status_filter="pending")
    mine = next(i for i in listed.items if i.source == "action_run" and i.id == run.id)
    assert mine.can_approve is True
    assert mine.can_reject is True
    assert mine.confirmation_token_hint and mine.confirmation_token_hint.startswith("****")

    peer_list = await list_unified_approvals(db, tenant=tenant, user=other, status_filter="pending")
    peer_row = next(i for i in peer_list.items if i.source == "action_run" and i.id == run.id)
    assert peer_row.can_approve is False
    assert peer_row.can_reject is False
    assert peer_row.confirmation_token_hint is None

    with pytest.raises(HTTPException) as missing_token:
        await decide_unified_approval(
            db,
            tenant=tenant,
            user=user,
            source="action_run",
            record_id=run.id,
            decision="approve",
            comments=None,
        )
    assert missing_token.value.status_code == 400

    with pytest.raises(HTTPException) as peer_deny:
        await decide_unified_approval(
            db,
            tenant=tenant,
            user=other,
            source="action_run",
            record_id=run.id,
            decision="approve",
            comments=None,
            confirmation_token=token,
        )
    assert peer_deny.value.status_code == 403

    # Cancel path (owner) — no ERP write.
    cancelled = await decide_unified_approval(
        db,
        tenant=tenant,
        user=user,
        source="action_run",
        record_id=run.id,
        decision="reject",
        comments="not needed",
    )
    assert cancelled.status == "CANCELLED"

    # Fresh draft for successful confirm.
    _r2, _p2, run2 = await propose_action(
        db,
        tenant_id=tenant.id,
        user=user,
        prompt="Create a reminder follow-up for the late order",
        request_id=uuid.uuid4().hex,
        session_id=None,
        message_id=None,
    )
    assert run2 is not None
    token2 = getattr(run2, "_plain_confirmation_token")
    await db.flush()
    confirmed = await decide_unified_approval(
        db,
        tenant=tenant,
        user=user,
        source="action_run",
        record_id=run2.id,
        decision="approve",
        comments=None,
        confirmation_token=token2,
    )
    # Reminder drafts without a resolvable order_id end FAILED after a valid token confirm.
    assert confirmed.status in {"EXECUTED", "FAILED"}
    await db.refresh(run2)
    assert run2.status == confirmed.status

    # Cross-tenant id must not leak as decidable.
    with pytest.raises(HTTPException) as cross:
        await decide_unified_approval(
            db,
            tenant=other_tenant,
            user=other_user,
            source="action_run",
            record_id=run2.id,
            decision="reject",
            comments=None,
        )
    assert cross.value.status_code in (403, 404)


@pytest.mark.asyncio
async def test_unified_approvals_cross_tenant_artifact_hidden(db_session_integration):
    db = db_session_integration
    tenant_a, user_a, _ = await create_admin_tenant_with_user(db)
    tenant_b, user_b, _ = await create_admin_tenant_with_user(db)
    tenant_a.feature_flags = {**(tenant_a.feature_flags or {}), "ai_unified_approvals_enabled": True}
    tenant_b.feature_flags = {**(tenant_b.feature_flags or {}), "ai_unified_approvals_enabled": True}
    await db.flush()

    db.add(
        AiApprovalArtifact(
            tenant_id=tenant_a.id,
            user_id=user_a.id,
            artifact_code="ART-W3-A",
            artifact_type="sales_inquiry",
            source_tool="create_sales_inquiry",
            source_module="merch",
            status="pending_review",
            original_input_json={},
            generated_payload_json={},
        )
    )
    await db.commit()

    out_b = await list_unified_approvals(db, tenant=tenant_b, user=user_b, status_filter="pending")
    assert all(i.source != "artifact" or i.summary != "ART-W3-A" for i in out_b.items)
    assert out_b.counts.get("artifact", 0) == 0


@pytest.mark.asyncio
async def test_unified_approvals_artifact_reject_and_approve_delegate(db_session_integration):
    db = db_session_integration
    tenant, requester, role = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {**(tenant.feature_flags or {}), "ai_unified_approvals_enabled": True}
    reviewer = User(
        tenant_id=tenant.id,
        role_id=role.id if hasattr(role, "id") else requester.role_id,
        username=f"rev{uuid.uuid4().hex[:8]}",
        email=f"rev{uuid.uuid4().hex[:8]}@example.com",
        password_hash="unused",
        is_active=True,
    )
    db.add(reviewer)
    await db.flush()

    to_reject = AiApprovalArtifact(
        tenant_id=tenant.id,
        user_id=requester.id,
        artifact_code="ART-W3-REJ",
        artifact_type="sales_inquiry",
        source_tool="create_sales_inquiry",
        source_module="merch",
        status="pending_review",
        original_input_json={},
        generated_payload_json={},
    )
    to_approve = AiApprovalArtifact(
        tenant_id=tenant.id,
        user_id=requester.id,
        artifact_code="ART-W3-APP",
        artifact_type="sales_inquiry",
        source_tool="create_sales_inquiry",
        source_module="merch",
        status="pending_review",
        original_input_json={},
        generated_payload_json={},
    )
    db.add_all([to_reject, to_approve])
    await db.commit()
    await db.refresh(to_reject)
    await db.refresh(to_approve)

    rejected = await decide_unified_approval(
        db,
        tenant=tenant,
        user=requester,
        source="artifact",
        record_id=to_reject.id,
        decision="reject",
        comments="not needed",
    )
    assert rejected.status == "rejected"
    await db.refresh(to_reject)
    assert to_reject.status == "rejected"

    approved = await decide_unified_approval(
        db,
        tenant=tenant,
        user=reviewer,
        source="artifact",
        record_id=to_approve.id,
        decision="approve",
        comments="ok",
    )
    # P2-2: inbox approve also runs simulation commit → committed (still not L4).
    assert approved.status == "committed"
    assert approved.detail is not None
    assert "SIMULATION" in approved.detail.upper() or "simulation" in approved.detail.lower()
    await db.refresh(to_approve)
    assert to_approve.status == "committed"
    assert to_approve.reviewer_user_id == reviewer.id
    assert to_approve.commit_reference
    # Simulation commit merges erp_backend result into committed_payload (still not L4).
    committed = to_approve.committed_payload_json or {}
    assert committed.get("simulation") is True or committed.get("status") == "SIMULATION"
    assert committed.get("committed") is False


@pytest.mark.asyncio
async def test_unified_approvals_governance_phase_gate_and_approve(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, admin, _ = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {
        **(tenant.feature_flags or {}),
        "ai_unified_approvals_enabled": True,
        "ai_controlled_automation_enabled": True,
    }
    await db.flush()

    prop = AiControlledActionProposal(
        tenant_id=tenant.id,
        created_by_user_id=admin.id,
        rule_code="wave3-gov",
        payload_json={},
        status="proposed",
    )
    db.add(prop)
    await db.commit()
    await db.refresh(prop)

    # Phase off → no governance rows in list; decide returns 404.
    monkeypatch.setattr(
        "app.modules.ai_tool.unified_approvals.is_phase_enabled",
        lambda *a, **k: False,
    )
    listed_off = await list_unified_approvals(db, tenant=tenant, user=admin, status_filter="pending")
    assert listed_off.counts.get("governance", 0) == 0
    with pytest.raises(HTTPException) as ei:
        await decide_unified_approval(
            db,
            tenant=tenant,
            user=admin,
            source="governance",
            record_id=prop.id,
            decision="approve",
            comments=None,
        )
    assert ei.value.status_code == 404

    monkeypatch.setattr(
        "app.modules.ai_tool.unified_approvals.is_phase_enabled",
        lambda *a, **k: True,
    )
    listed_on = await list_unified_approvals(db, tenant=tenant, user=admin, status_filter="pending")
    assert any(i.source == "governance" and i.id == prop.id for i in listed_on.items)

    decided = await decide_unified_approval(
        db,
        tenant=tenant,
        user=admin,
        source="governance",
        record_id=prop.id,
        decision="approve",
        comments=None,
    )
    assert decided.status == "approved"
    await db.refresh(prop)
    assert prop.status == "approved"
    assert prop.approved_by_user_id == admin.id

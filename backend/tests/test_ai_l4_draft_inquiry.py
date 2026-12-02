"""P3-1 / L4: draft sales inquiry adapter (strict flag OFF; voucher/GRN stay simulation)."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm.attributes import flag_modified

from app.common import tenant_feature_keys as fk
from app.models import User
from app.models.ai_tool import AiApprovalArtifact
from app.models.merch import Inquiry
from app.modules.ai_tool.artifacts import service as artifact_service
from app.modules.ai_tool.erp_tools.executor import ErpToolCommitBlocked, assert_simulation_only
from app.modules.mcp_server import erp_backend
from tests.go_live_fixtures import create_admin_tenant_with_user
from tests.merch_fixtures import create_customer, create_garment_style, create_merch_tenant_with_user


def test_l4_flag_strict_default_off():
    assert fk.AI_L4_DRAFT_INQUIRY_V1 not in fk.DEFAULT_ON_FEATURE_FLAGS
    assert fk.is_ai_l4_draft_inquiry_v1_enabled({}) is False
    assert fk.is_ai_l4_draft_inquiry_v1_enabled({fk.AI_L4_DRAFT_INQUIRY_V1: "true"}) is False
    assert fk.is_ai_l4_draft_inquiry_v1_enabled({fk.AI_L4_DRAFT_INQUIRY_V1: True}) is True


def test_assert_simulation_only_unlocks_inquiry_when_flag_on():
    assert_simulation_only("create_sales_inquiry", feature_flags={fk.AI_L4_DRAFT_INQUIRY_V1: True})
    with pytest.raises(ErpToolCommitBlocked):
        assert_simulation_only("create_sales_inquiry", feature_flags={})
    with pytest.raises(ErpToolCommitBlocked):
        assert_simulation_only(
            "create_financial_voucher",
            feature_flags={fk.AI_L4_DRAFT_INQUIRY_V1: True},
        )
    with pytest.raises(ErpToolCommitBlocked):
        assert_simulation_only(
            "process_goods_receipt",
            feature_flags={fk.AI_L4_DRAFT_INQUIRY_V1: True},
        )


@pytest.mark.asyncio
async def test_l4_flag_off_commit_stays_simulation(db_session_integration):
    db = db_session_integration
    tenant, requester, role = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {**(tenant.feature_flags or {}), fk.AI_L4_DRAFT_INQUIRY_V1: False}
    flag_modified(tenant, "feature_flags")
    reviewer = User(
        tenant_id=tenant.id,
        role_id=role.id if hasattr(role, "id") else requester.role_id,
        username=f"rev{uuid.uuid4().hex[:8]}",
        email=f"rev{uuid.uuid4().hex[:8]}@example.com",
        password_hash="unused",
        is_active=True,
    )
    db.add(reviewer)
    customer = await create_customer(db, tenant)
    style = await create_garment_style(db, tenant, customer)
    art = AiApprovalArtifact(
        tenant_id=tenant.id,
        user_id=requester.id,
        artifact_code=f"ART-L4-{uuid.uuid4().hex[:6].upper()}",
        artifact_type="sales_inquiry",
        source_tool="create_sales_inquiry",
        source_module="merch",
        status="pending_review",
        original_input_json={},
        generated_payload_json={
            "customer_id": customer.id,
            "style_id": style.id,
            "items": [{"sku": "SKU1", "qty": 10}],
            "raw_notes": "flag off must simulate",
        },
    )
    db.add(art)
    await db.commit()
    await db.refresh(art)

    await artifact_service.approve_artifact(
        db, tenant_id=tenant.id, artifact_id=art.id, reviewer=reviewer, comments="ok"
    )
    row, result, err = await artifact_service.commit_artifact(
        db, tenant_id=tenant.id, artifact_id=art.id, user=reviewer
    )
    assert err is None
    assert row is not None and row.status == "committed"
    assert result is not None
    assert result.get("simulation") is True
    assert result.get("committed") is False
    count = (
        await db.execute(select(func.count()).select_from(Inquiry).where(Inquiry.tenant_id == tenant.id))
    ).scalar_one()
    assert int(count or 0) == 0


@pytest.mark.asyncio
async def test_l4_approve_commit_creates_one_draft_and_is_idempotent(db_session_integration):
    db = db_session_integration
    tenant, requester, role = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {**(tenant.feature_flags or {}), fk.AI_L4_DRAFT_INQUIRY_V1: True}
    flag_modified(tenant, "feature_flags")
    reviewer = User(
        tenant_id=tenant.id,
        role_id=role.id if hasattr(role, "id") else requester.role_id,
        username=f"rev{uuid.uuid4().hex[:8]}",
        email=f"rev{uuid.uuid4().hex[:8]}@example.com",
        password_hash="unused",
        is_active=True,
    )
    db.add(reviewer)
    customer = await create_customer(db, tenant)
    style = await create_garment_style(db, tenant, customer)
    art = AiApprovalArtifact(
        tenant_id=tenant.id,
        user_id=requester.id,
        artifact_code=f"ART-L4-{uuid.uuid4().hex[:6].upper()}",
        artifact_type="sales_inquiry",
        source_tool="create_sales_inquiry",
        source_module="merch",
        status="pending_review",
        original_input_json={},
        generated_payload_json={
            "customer_id": customer.id,
            "style_id": style.id,
            "items": [{"sku": "TEE-S", "qty": 120}],
            "raw_notes": "L4 draft for buyer sample",
        },
    )
    db.add(art)
    await db.commit()
    await db.refresh(art)

    await artifact_service.approve_artifact(
        db, tenant_id=tenant.id, artifact_id=art.id, reviewer=reviewer, comments="ok"
    )
    row, result, err = await artifact_service.commit_artifact(
        db, tenant_id=tenant.id, artifact_id=art.id, user=reviewer
    )
    assert err is None, err
    assert result is not None
    assert result.get("committed") is True
    assert result.get("simulation") is False
    assert result.get("execution_mode") == "l4_draft"
    code = result.get("inquiry_code")
    assert code
    inquiries = (
        await db.execute(select(Inquiry).where(Inquiry.tenant_id == tenant.id))
    ).scalars().all()
    assert len(inquiries) == 1
    assert inquiries[0].status == "DRAFT"
    assert inquiries[0].inquiry_code == code

    # Double commit → same inquiry, no second row.
    row2, result2, err2 = await artifact_service.commit_artifact(
        db, tenant_id=tenant.id, artifact_id=art.id, user=reviewer
    )
    assert err2 is None
    assert row2 is not None and row2.status == "committed"
    assert result2 is not None
    assert result2.get("inquiry_code") == code or result2.get("replay") is True
    count = (
        await db.execute(select(func.count()).select_from(Inquiry).where(Inquiry.tenant_id == tenant.id))
    ).scalar_one()
    assert int(count or 0) == 1


@pytest.mark.asyncio
async def test_l4_cross_tenant_style_denied(db_session_integration):
    db = db_session_integration
    tenant_a, requester, role = await create_admin_tenant_with_user(db)
    tenant_b, _, _ = await create_admin_tenant_with_user(db)
    tenant_a.feature_flags = {**(tenant_a.feature_flags or {}), fk.AI_L4_DRAFT_INQUIRY_V1: True}
    flag_modified(tenant_a, "feature_flags")
    reviewer = User(
        tenant_id=tenant_a.id,
        role_id=role.id if hasattr(role, "id") else requester.role_id,
        username=f"rev{uuid.uuid4().hex[:8]}",
        email=f"rev{uuid.uuid4().hex[:8]}@example.com",
        password_hash="unused",
        is_active=True,
    )
    db.add(reviewer)
    customer_a = await create_customer(db, tenant_a)
    customer_b = await create_customer(db, tenant_b)
    style_b = await create_garment_style(db, tenant_b, customer_b)
    art = AiApprovalArtifact(
        tenant_id=tenant_a.id,
        user_id=requester.id,
        artifact_code=f"ART-L4-{uuid.uuid4().hex[:6].upper()}",
        artifact_type="sales_inquiry",
        source_tool="create_sales_inquiry",
        source_module="merch",
        status="approved",
        reviewer_user_id=reviewer.id,
        generated_payload_json={
            "customer_id": customer_a.id,
            "style_id": style_b.id,  # other tenant
            "items": [{"sku": "X", "qty": 1}],
            "raw_notes": "cross tenant",
        },
    )
    db.add(art)
    await db.commit()
    await db.refresh(art)
    tenant_a_id = tenant_a.id
    art_id = art.id

    _row, _result, err = await artifact_service.commit_artifact(
        db, tenant_id=tenant_a_id, artifact_id=art_id, user=reviewer
    )
    assert err is not None
    # Denial rolls the session back (expires ORM attrs) — use captured ids only.
    count = (
        await db.execute(select(func.count()).select_from(Inquiry).where(Inquiry.tenant_id == tenant_a_id))
    ).scalar_one()
    assert int(count or 0) == 0


@pytest.mark.asyncio
async def test_l4_permission_denial(db_session_integration):
    db = db_session_integration
    tenant, requester, _ = await create_merch_tenant_with_user(
        db, permissions={"ai.read": True, "ai.tools.merch.write": False, "merch.access": True}
    )
    tenant.feature_flags = {**(tenant.feature_flags or {}), fk.AI_L4_DRAFT_INQUIRY_V1: True}
    flag_modified(tenant, "feature_flags")
    customer = await create_customer(db, tenant)
    style = await create_garment_style(db, tenant, customer)
    # Approver is a different user with same weak permissions.
    peer = User(
        tenant_id=tenant.id,
        role_id=requester.role_id,
        username=f"peer{uuid.uuid4().hex[:8]}",
        email=f"peer{uuid.uuid4().hex[:8]}@example.com",
        password_hash="unused",
        is_active=True,
    )
    db.add(peer)
    art = AiApprovalArtifact(
        tenant_id=tenant.id,
        user_id=requester.id,
        artifact_code=f"ART-L4-{uuid.uuid4().hex[:6].upper()}",
        artifact_type="sales_inquiry",
        source_tool="create_sales_inquiry",
        source_module="merch",
        status="approved",
        reviewer_user_id=peer.id,
        generated_payload_json={
            "customer_id": customer.id,
            "style_id": style.id,
            "items": [{"sku": "X", "qty": 1}],
            "raw_notes": "no write key",
        },
    )
    db.add(art)
    await db.commit()
    await db.refresh(art)

    _row, _result, err = await artifact_service.commit_artifact(
        db, tenant_id=tenant.id, artifact_id=art.id, user=peer
    )
    assert err is not None
    assert "permission" in err.lower() or "not allowed" in err.lower() or "write" in err.lower()


@pytest.mark.asyncio
async def test_voucher_and_grn_paths_still_simulation():
    voucher = await erp_backend.create_financial_voucher(
        tenant_id=1,
        voucher_type="PAYMENT",
        amount=10.0,
        debit_account="Cash",
        credit_account="Bank",
        voucher_date=__import__("datetime").date.today(),
        narrative="test",
    )
    assert voucher["simulation"] is True
    assert voucher["committed"] is False
    grn = await erp_backend.process_goods_receipt(
        tenant_id=1,
        po_number="PO-1",
        received_items=[],
        reference_document="REF",
    )
    assert grn["simulation"] is True
    assert grn["committed"] is False

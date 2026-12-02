"""Wave 1A: ranked approvals briefing + class-request counts."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.common.auth import create_access_token
from app.common.authority.challan_gate_class_chain import STATUS_ENTERED
from app.database import get_db
from app.main import app
from app.models import DeliveryChallan
from app.models.hr_class_request import HrClassRequest
from app.modules.ai_tool.tools.approvals_tools import build_approvals_briefing, pending_approval_counts
from tests.go_live_fixtures import create_admin_tenant_with_user


@pytest.mark.asyncio
async def test_pending_counts_include_hr_and_challan_class(db_session_integration):
    db = db_session_integration
    tenant, _user, _ = await create_admin_tenant_with_user(db)
    db.add(
        HrClassRequest(
            tenant_id=tenant.id,
            request_no="HCR-1",
            request_id="req-brief-1",
            kind="LEAVE",
            status="SUBMITTED",
            payload={},
            before={},
            reason="test",
        )
    )
    db.add(
        DeliveryChallan(
            tenant_id=tenant.id,
            challan_code="DC-BRIEF-1",
            customer_name="Buyer Co",
            status="DRAFT",
            class_approval_status=STATUS_ENTERED,
        )
    )
    await db.commit()

    counts = await pending_approval_counts(
        db, tenant_id=tenant.id, include_finance=True, include_hr=True, include_inventory=True
    )
    assert counts.get("hr_class_requests", 0) >= 1
    assert counts.get("challan_class", 0) >= 1

    brief = await build_approvals_briefing(
        db, tenant_id=tenant.id, include_finance=True, include_hr=True, include_inventory=True
    )
    assert brief["total_pending"] >= 2
    assert brief["source"] == "rules"
    assert any(r["key"] == "hr_class_requests" for r in brief["ranked"])


@pytest.mark.asyncio
async def test_approvals_briefing_http_tenant_isolation(db_session_integration):
    db = db_session_integration
    t1, u1, _ = await create_admin_tenant_with_user(db)
    t2, u2, _ = await create_admin_tenant_with_user(db)
    db.add(
        HrClassRequest(
            tenant_id=t1.id,
            request_no="HCR-2",
            request_id="req-brief-2",
            kind="LEAVE",
            status="SUBMITTED",
            payload={},
            before={},
            reason="x",
        )
    )
    await db.commit()

    async def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            ok = await ac.get(
                "/api/v1/ai-tool/approvals-briefing",
                headers={
                    "Authorization": f"Bearer {create_access_token(u1.id, tenant_id=t1.id, session_version=u1.auth_session_version)}",
                    "X-Tenant-Id": str(t1.id),
                },
            )
            denied = await ac.get(
                "/api/v1/ai-tool/approvals-briefing",
                headers={
                    "Authorization": f"Bearer {create_access_token(u2.id, tenant_id=t2.id, session_version=u2.auth_session_version)}",
                    "X-Tenant-Id": str(t1.id),
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert ok.status_code == 200, ok.text
    assert ok.json()["counts"].get("hr_class_requests", 0) >= 1
    assert denied.status_code in (401, 403)

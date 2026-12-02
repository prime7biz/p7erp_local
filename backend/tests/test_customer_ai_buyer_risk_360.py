"""Wave 1A: Customer AI buyer-risk narrative uses permission-gated Customer 360 sections."""

from __future__ import annotations

import uuid
from datetime import date, timedelta

import pytest
from httpx import ASGITransport, AsyncClient

from app.common.auth import create_access_token
from app.database import get_db
from app.main import app
from app.models import Customer, OutstandingBill, Tenant, User
from app.models.tenant import TenantType
from app.models.user import Role
from app.modules.customers.customer_ai_schemas import CustomerAiSummaryRequest
from app.modules.customers.customer_ai_service import (
    _deterministic_buyer_risk,
    _sanitize_360_for_ai,
    ai_summary,
)


def test_sanitize_360_drops_denied_payloads():
    sections = {
        "summary": {"allowed": True, "counts": {"orders": 1}},
        "merch": {"allowed": True, "orders": []},
        "commercial": {"allowed": False, "secret": "x"},
        "finance": {"allowed": False, "ar_aging_rows": [{"amount": "999"}]},
    }
    ctx, gates = _sanitize_360_for_ai(sections)
    assert gates["summary"] is True
    assert gates["finance"] is False
    assert gates["commercial"] is False
    assert ctx["finance"] == {"allowed": False}
    assert "ar_aging_rows" not in ctx["finance"]
    assert ctx["commercial"] == {"allowed": False}
    assert "secret" not in ctx["commercial"]


def test_deterministic_buyer_risk_skips_finance_when_gated_off():
    context = {
        "summary": {
            "allowed": True,
            "health": {"outstanding_receivable_count": 7, "profile_completeness": 40, "is_active": True},
            "counts": {"orders": 0, "inquiries": 2},
        },
        "finance": {"allowed": False},
    }
    gates = {"summary": True, "merch": False, "commercial": False, "finance": False}
    risks = _deterministic_buyer_risk(context, gates)
    assert any("completeness" in r.lower() for r in risks)
    assert any("inquiries" in r.lower() for r in risks)
    assert not any("receivable" in r.lower() for r in risks)


async def _seed(db, *, role_name: str, permissions: dict):
    slug = uuid.uuid4().hex[:10]
    tenant = Tenant(
        name=f"BR {slug}",
        tenant_type=TenantType.both,
        is_active=True,
        company_code=f"br{slug}"[:18],
    )
    db.add(tenant)
    await db.flush()
    role = Role(
        tenant_id=tenant.id,
        name=role_name,
        display_name=role_name,
        permissions=permissions,
    )
    db.add(role)
    await db.flush()
    user = User(
        tenant_id=tenant.id,
        role_id=role.id,
        username=f"u{slug}",
        email=f"u{slug}@e.com",
        password_hash="x",
        is_active=True,
    )
    db.add(user)
    await db.flush()
    customer = Customer(
        tenant_id=tenant.id,
        customer_code=f"C{slug}"[:12],
        name="Buyer Risk Co",
        status="active",
        credit_limit="50000.00",
    )
    db.add(customer)
    await db.flush()
    today = date.today()
    bill = OutstandingBill(
        tenant_id=tenant.id,
        customer_id=customer.id,
        bill_type="RECEIVABLE",
        bill_no=f"AR-{slug}"[:20],
        party_name=customer.name,
        status="OPEN",
        amount="1000.00",
        paid_amount="0",
        bill_date=today - timedelta(days=30),
        due_date=today - timedelta(days=5),
    )
    db.add(bill)
    await db.commit()
    return tenant, user, customer


@pytest.mark.asyncio
async def test_ai_summary_finance_gate_omits_ar_from_context(db_session_integration, monkeypatch):
    db = db_session_integration
    # Non-admin without finance.access => finance gate closed (_fail_closed).
    tenant, user, customer = await _seed(
        db,
        role_name="merch_user",
        permissions={"merch.access": True, "customers.ai.summary": True, "ai.access": True},
    )

    async def _fake_llm(*_a, **_k):
        return None, "disabled_in_test", "stub"

    monkeypatch.setattr(
        "app.modules.customers.customer_ai_service.invoke_structured_llm",
        _fake_llm,
    )

    resp = await ai_summary(
        db,
        tenant=tenant,
        user=user,
        body=CustomerAiSummaryRequest(customer_id=customer.id),
    )
    assert resp.context_gates.get("finance") is False
    # Rule risks must not cite receivables when finance is closed
    assert not any("receivable" in r.lower() for r in resp.risk_indicators)
    assert not any("1000" in r for r in resp.risk_indicators)


@pytest.mark.asyncio
async def test_ai_summary_admin_sees_finance_gate(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, user, customer = await _seed(db, role_name="admin", permissions={})

    async def _fake_llm(*_a, **_k):
        return None, "disabled_in_test", "stub"

    monkeypatch.setattr(
        "app.modules.customers.customer_ai_service.invoke_structured_llm",
        _fake_llm,
    )

    resp = await ai_summary(
        db,
        tenant=tenant,
        user=user,
        body=CustomerAiSummaryRequest(customer_id=customer.id),
    )
    assert resp.context_gates.get("finance") is True
    assert any("receivable" in r.lower() for r in resp.risk_indicators)


@pytest.mark.asyncio
async def test_ai_summary_http_tenant_isolation(db_session_integration, monkeypatch):
    db = db_session_integration
    t1, u1, c1 = await _seed(db, role_name="admin", permissions={})
    t2, u2, _ = await _seed(db, role_name="admin", permissions={})

    async def _fake_llm(*_a, **_k):
        return None, "disabled_in_test", "stub"

    monkeypatch.setattr(
        "app.modules.customers.customer_ai_service.invoke_structured_llm",
        _fake_llm,
    )

    async def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            token = create_access_token(u2.id, tenant_id=t2.id, session_version=u2.auth_session_version)
            r = await ac.post(
                "/api/v1/customers/ai/summary",
                headers={"Authorization": f"Bearer {token}", "X-Tenant-Id": str(t1.id)},
                json={"customer_id": c1.id},
            )
    finally:
        app.dependency_overrides.clear()

    assert r.status_code in (401, 403)

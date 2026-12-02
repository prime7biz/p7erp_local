"""Milestone 2: subscription invoice PDF (tenant scoped, admin only).

Run:
    docker compose exec backend pytest tests/test_freemium_m2_invoice_pdf.py -q
"""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.database import get_db
from app.main import app
from app.models import BillingInvoice, BillingPayment, Role, User
from app.common.auth import create_access_token, hash_password
from tests.freemium_m2_fixtures import auth_headers, make_tenant


@pytest.fixture
def client_db(db_session_integration):
    async def override_db():
        yield db_session_integration

    app.dependency_overrides[get_db] = override_db
    try:
        yield db_session_integration
    finally:
        app.dependency_overrides.pop(get_db, None)


async def _invoice(db, ctx, status="pending") -> BillingInvoice:
    inv = BillingInvoice(
        tenant_id=ctx["tenant"].id,
        invoice_number=f"INV-PDF-{ctx['suffix'].upper()}",
        total=25,
        currency="USD",
        status=status,
        billing_cycle="monthly",
        billing_country_code="BD",
    )
    db.add(inv)
    await db.flush()
    db.add(BillingPayment(invoice_id=inv.id, tenant_id=ctx["tenant"].id, amount=25, reference="TXN-PDF-1", status="pending"))
    await db.flush()
    return inv


@pytest.mark.asyncio
async def test_invoice_pdf_download_and_cross_tenant_404(client_db):
    db = client_db
    a = await make_tenant(db)
    b = await make_tenant(db)
    inv = await _invoice(db, a)
    await db.commit()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        ok = await ac.get(f"/api/v1/settings/billing/invoices/{inv.id}/pdf", headers=auth_headers(a))
        assert ok.status_code == 200, ok.text
        assert ok.headers["content-type"] == "application/pdf"
        assert ok.content.startswith(b"%PDF")
        assert "no-store" in ok.headers["cache-control"]

        # Another tenant's owner sees "not found", never the file.
        cross = await ac.get(f"/api/v1/settings/billing/invoices/{inv.id}/pdf", headers=auth_headers(b))
        assert cross.status_code == 404

        missing = await ac.get("/api/v1/settings/billing/invoices/99999999/pdf", headers=auth_headers(a))
        assert missing.status_code == 404


@pytest.mark.asyncio
async def test_invoice_pdf_requires_tenant_admin(client_db):
    db = client_db
    a = await make_tenant(db)
    inv = await _invoice(db, a)
    plain_role = Role(tenant_id=a["tenant"].id, name="user", display_name="User", permissions={"settings.access": True})
    db.add(plain_role)
    await db.flush()
    plain = User(
        tenant_id=a["tenant"].id,
        role_id=plain_role.id,
        email=f"plain-{a['suffix']}@example.com",
        password_hash=await hash_password("TestPass123!"),
        is_active=True,
    )
    db.add(plain)
    await db.flush()
    await db.commit()
    token = create_access_token(plain.id, tenant_id=a["tenant"].id, session_version=plain.auth_session_version)
    headers = {"Authorization": f"Bearer {token}", "X-Tenant-Id": str(a["tenant"].id)}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        resp = await ac.get(f"/api/v1/settings/billing/invoices/{inv.id}/pdf", headers=headers)
        assert resp.status_code == 403

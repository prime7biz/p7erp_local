"""Wave 0: PO/BTB screen context, PI extract route, ERP LC discrepancy (Decimal, no LLM)."""

from __future__ import annotations

from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient

from app.common.auth import create_access_token
from app.main import app
from app.models.commercial import (
    BtbLc,
    CommercialInvoice,
    CommercialInvoiceLine,
    ExportCase,
    MasterContract,
    ProformaInvoice,
)
from app.models.inventory import PurchaseOrder
from app.models.merch import Order
from app.modules.ai_tool.screen_context import resolve_screen_context
from app.modules.commercial.erp_lc_discrepancy_service import build_master_contract_discrepancy
from tests.go_live_fixtures import create_admin_tenant_with_user
from tests.merch_fixtures import create_customer


def _auth_headers(user, tenant) -> dict[str, str]:
    token = create_access_token(
        user.id, tenant_id=tenant.id, session_version=user.auth_session_version
    )
    return {"Authorization": f"Bearer {token}", "X-Tenant-Id": str(tenant.id)}


@pytest.mark.asyncio
async def test_purchase_order_and_btb_screen_context(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    other, outsider, _ = await create_admin_tenant_with_user(db)

    po = PurchaseOrder(
        tenant_id=tenant.id,
        po_code="PO-AI-WAVE0-1",
        supplier_name="Demo Vendor",
        status="DRAFT",
    )
    db.add(po)
    await db.flush()

    btb = BtbLc(
        tenant_id=tenant.id,
        reference="BTB-AI-1",
        status="DRAFT",
        amount=Decimal("1000.00"),
        currency="USD",
    )
    db.add(btb)
    await db.commit()

    po_ctx = await resolve_screen_context(
        db, tenant=tenant, user=user, record_type="purchase_order", record_id=po.id
    )
    assert po_ctx is not None
    assert po_ctx.label == "PO PO-AI-WAVE0-1"
    assert "print" in po_ctx.href

    btb_ctx = await resolve_screen_context(
        db, tenant=tenant, user=user, record_type="btb_lc", record_id=btb.id
    )
    assert btb_ctx is not None
    assert btb_ctx.facts["reference"] == "BTB-AI-1"

    assert (
        await resolve_screen_context(
            db, tenant=other, user=outsider, record_type="purchase_order", record_id=po.id
        )
        is None
    )


@pytest.mark.asyncio
async def test_erp_lc_discrepancy_pi_mismatch(db_session_integration):
    db = db_session_integration
    tenant, _, _ = await create_admin_tenant_with_user(db)
    msc = MasterContract(
        tenant_id=tenant.id,
        reference="MSC-AI-1",
        contract_type="EXPORT_LC",
        status="ACTIVE",
        amount=Decimal("10000.00"),
        currency="USD",
    )
    db.add(msc)
    await db.flush()
    pi = ProformaInvoice(
        tenant_id=tenant.id,
        reference="PI-AI-1",
        status="ISSUED",
        direction="EXPORT",
        amount=Decimal("8000.00"),
        currency="USD",
        master_contract_id=msc.id,
    )
    db.add(pi)
    await db.commit()

    result = await build_master_contract_discrepancy(
        db, tenant_id=tenant.id, master_contract_id=msc.id
    )
    assert result["found"] is True
    codes = {a["code"] for a in result["alerts"]}
    assert "msc_pi_amount_mismatch" in codes


@pytest.mark.asyncio
async def test_erp_lc_discrepancy_flags_export_case_and_invoice_gaps(db_session_integration):
    """P2-12: MSC vs export-case and commercial-invoice totals (shipment-doc slice)."""
    db = db_session_integration
    tenant, _, _ = await create_admin_tenant_with_user(db)
    customer = await create_customer(db, tenant)
    msc = MasterContract(
        tenant_id=tenant.id,
        reference="MSC-SHIP-1",
        contract_type="EXPORT_LC",
        status="ACTIVE",
        amount=Decimal("10000.00"),
        currency="USD",
    )
    db.add(msc)
    await db.flush()
    order = Order(
        tenant_id=tenant.id,
        customer_id=customer.id,
        order_code="ORD-SHIP-1",
        status="CONFIRMED",
        quantity=100,
        master_contract_id=msc.id,
    )
    db.add(order)
    await db.flush()
    db.add(
        ExportCase(
            tenant_id=tenant.id,
            reference="EXP-1",
            status="SHIPPED",
            amount=Decimal("7000.00"),
            order_id=order.id,
            customer_id=customer.id,
        )
    )
    inv = CommercialInvoice(
        tenant_id=tenant.id,
        invoice_code="CI-SHIP-1",
        status="ISSUED",
        customer_id=customer.id,
        currency="USD",
        total_amount=Decimal("6500.00"),
        base_total_amount=Decimal("6500.00"),
    )
    db.add(inv)
    await db.flush()
    db.add(
        CommercialInvoiceLine(
            tenant_id=tenant.id,
            commercial_invoice_id=inv.id,
            order_id=order.id,
            quantity=Decimal("1"),
            unit_price=Decimal("6500.00"),
            line_amount=Decimal("6500.00"),
            currency="USD",
            price_source="ORDER",
        )
    )
    await db.commit()

    result = await build_master_contract_discrepancy(
        db, tenant_id=tenant.id, master_contract_id=msc.id
    )
    codes = {a["code"] for a in result["alerts"]}
    assert "msc_export_case_amount_mismatch" in codes
    assert "msc_invoice_amount_mismatch" in codes
    assert result["facts"]["export_case_total"] == "7000.00"
    assert result["facts"]["invoice_total"] == "6500.0000" or result["facts"]["invoice_total"].startswith("6500")


@pytest.mark.asyncio
async def test_erp_lc_discrepancy_flags_packing_qty_and_extra_sku(db_session_integration):
    """P2-12 packing-list slice: carton pcs vs order colour×size (qty + extra SKU)."""
    from app.models.logistics_packing import PackingList
    from app.models.order_matrix import OrderColorSizeLine
    from app.models.packing_cartons import PackingListCartonLine

    db = db_session_integration
    tenant, _, _ = await create_admin_tenant_with_user(db)
    customer = await create_customer(db, tenant)
    msc = MasterContract(
        tenant_id=tenant.id,
        reference="MSC-PL-1",
        contract_type="EXPORT_LC",
        status="ACTIVE",
        amount=Decimal("1000.00"),
        currency="USD",
    )
    db.add(msc)
    await db.flush()
    order = Order(
        tenant_id=tenant.id,
        customer_id=customer.id,
        order_code="ORD-PL-1",
        status="CONFIRMED",
        quantity=120,
        master_contract_id=msc.id,
    )
    db.add(order)
    await db.flush()
    db.add(
        OrderColorSizeLine(
            tenant_id=tenant.id,
            order_id=order.id,
            color_name="Navy",
            size="M",
            quantity=120,
            color_sort=0,
            size_sort=0,
        )
    )
    pl = PackingList(
        tenant_id=tenant.id,
        packing_list_number="PL-DISC-1",
        order_id=order.id,
        status="DRAFT",
        total_cartons=3,
    )
    db.add(pl)
    await db.flush()
    # 2×40 = 80 Navy/M (under order) + 20 Red/S not on the order grid → total packed 100 vs ordered 120.
    db.add(
        PackingListCartonLine(
            tenant_id=tenant.id,
            packing_list_id=pl.id,
            carton_from=1,
            carton_to=2,
            color_name="Navy",
            size="M",
            pcs_per_carton=40,
            sort_order=0,
        )
    )
    db.add(
        PackingListCartonLine(
            tenant_id=tenant.id,
            packing_list_id=pl.id,
            carton_from=3,
            carton_to=3,
            color_name="Red",
            size="S",
            pcs_per_carton=20,
            sort_order=1,
        )
    )
    await db.commit()

    result = await build_master_contract_discrepancy(
        db, tenant_id=tenant.id, master_contract_id=msc.id
    )
    codes = {a["code"] for a in result["alerts"]}
    assert "msc_packing_qty_mismatch" in codes
    assert "msc_packing_sku_qty_mismatch" in codes
    assert "msc_packing_extra_sku" in codes
    assert result["facts"]["packing_list_count"] == 1
    assert result["facts"]["packing_pcs_total"] == "100"
    assert result["facts"]["order_qty_for_packing"] == "120"


@pytest.mark.asyncio
async def test_erp_lc_discrepancy_skips_packing_without_carton_lines(db_session_integration):
    """Header packing list with no carton rows must not invent a pcs total."""
    from app.models.logistics_packing import PackingList

    db = db_session_integration
    tenant, _, _ = await create_admin_tenant_with_user(db)
    customer = await create_customer(db, tenant)
    msc = MasterContract(
        tenant_id=tenant.id,
        reference="MSC-PL-EMPTY",
        contract_type="EXPORT_LC",
        status="ACTIVE",
        amount=Decimal("500.00"),
        currency="USD",
    )
    db.add(msc)
    await db.flush()
    order = Order(
        tenant_id=tenant.id,
        customer_id=customer.id,
        order_code="ORD-PL-EMPTY",
        status="CONFIRMED",
        quantity=50,
        master_contract_id=msc.id,
    )
    db.add(order)
    await db.flush()
    db.add(
        PackingList(
            tenant_id=tenant.id,
            packing_list_number="PL-EMPTY-1",
            order_id=order.id,
            status="DRAFT",
            total_cartons=0,
        )
    )
    await db.commit()

    result = await build_master_contract_discrepancy(
        db, tenant_id=tenant.id, master_contract_id=msc.id
    )
    codes = {a["code"] for a in result["alerts"]}
    assert "msc_packing_qty_mismatch" not in codes
    assert result["facts"]["packing_list_count"] == 1
    assert result["facts"]["packing_pcs_total"] is None


@pytest.mark.asyncio
async def test_pi_extract_endpoint_permission_and_stub(db_session_integration, monkeypatch):
    from app.database import get_db

    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    await db.flush()
    headers = _auth_headers(user, tenant)

    monkeypatch.setenv("APP_ENV", "test")

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            files = {"file": ("demo.pdf", b"%PDF-1.4 stub content for pi extract", "application/pdf")}
            res = await client.post(
                "/api/v1/ai-extract/pi",
                headers=headers,
                files=files,
            )
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert res.status_code == 200, res.text
    body = res.json()
    assert body.get("document_type") == "pi_info"
    assert "fields" in body


@pytest.mark.asyncio
async def test_ai_rate_limit_memory_fallback(monkeypatch):
    from app.modules.ai_tool import guardrails

    guardrails._rate_buckets.clear()
    monkeypatch.setattr(guardrails, "get_redis", lambda: None)
    monkeypatch.setattr(
        "app.modules.ai_tool.guardrails.get_settings",
        lambda: type(
            "S",
            (),
            {
                "ai_rate_limit_window_seconds": 60,
                "ai_rate_limit_heavy_per_window": 2,
                "ai_rate_limit_chat_per_window": 10,
                "ai_rate_limit_read_per_window": 10,
            },
        )(),
    )
    await guardrails.enforce_route_rate_limit(key="t1:u1", category="heavy")
    await guardrails.enforce_route_rate_limit(key="t1:u1", category="heavy")
    with pytest.raises(Exception) as exc:
        await guardrails.enforce_route_rate_limit(key="t1:u1", category="heavy")
    assert getattr(exc.value, "status_code", None) == 429


def test_rate_limit_bucket_key_hashes_authorization():
    from starlette.requests import Request

    from app.modules.ai_tool.guardrails import _rate_limit_bucket_key

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "path": "/",
        "raw_path": b"/",
        "root_path": "",
        "scheme": "http",
        "query_string": b"",
        "headers": [
            (b"x-tenant-id", b"42"),
            (b"authorization", b"Bearer super-secret-jwt-token-value"),
        ],
        "client": ("127.0.0.1", 12345),
        "server": ("test", 80),
    }
    key = _rate_limit_bucket_key(Request(scope))
    assert key.startswith("42:tok:")
    assert "Bearer" not in key
    assert "super-secret" not in key


@pytest.mark.asyncio
async def test_pi_extract_denied_when_permission_false(db_session_integration, monkeypatch):
    """Admin soft-bypasses; staff with explicit ai.pi_extract=false must get 403."""
    from app.database import get_db
    from app.models.user import User
    from tests.merch_fixtures import _create_role_for_tenant

    db = db_session_integration
    tenant, _, _ = await create_admin_tenant_with_user(db)
    staff_role = await _create_role_for_tenant(
        db,
        tenant_id=tenant.id,
        name="staff",
        display_name="Staff",
        permissions={"ai.access": True, "ai.pi_extract": False},
    )
    import uuid as _uuid

    slug = _uuid.uuid4().hex[:8]
    staff = User(
        tenant_id=tenant.id,
        role_id=staff_role.id,
        username=f"pistaff{slug}",
        email=f"pistaff{slug}@example.com",
        password_hash="unused",
        is_active=True,
    )
    db.add(staff)
    await db.flush()
    headers = _auth_headers(staff, tenant)
    monkeypatch.setenv("APP_ENV", "test")

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            files = {"file": ("demo.pdf", b"%PDF-1.4 stub", "application/pdf")}
            res = await client.post("/api/v1/ai-extract/pi", headers=headers, files=files)
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert res.status_code == 403, res.text


@pytest.mark.asyncio
async def test_discrepancy_check_cross_tenant_404(db_session_integration):
    from app.database import get_db

    db = db_session_integration
    owner, _, _ = await create_admin_tenant_with_user(db)
    other, other_user, _ = await create_admin_tenant_with_user(db)
    msc = MasterContract(
        tenant_id=owner.id,
        reference="MSC-X-1",
        contract_type="EXPORT_LC",
        status="ACTIVE",
        amount=Decimal("5000.00"),
        currency="USD",
    )
    db.add(msc)
    await db.flush()

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            res = await client.get(
                f"/api/v1/commercial/master-contracts/{msc.id}/discrepancy-check",
                headers=_auth_headers(other_user, other),
            )
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert res.status_code == 404, res.text


@pytest.mark.asyncio
async def test_pi_extract_rejects_cross_tenant_header_mismatch(db_session_integration, monkeypatch):
    """Signed JWT tenant must match X-Tenant-Id — forged header must not extract."""
    from app.database import get_db

    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    other, _, _ = await create_admin_tenant_with_user(db)
    monkeypatch.setenv("APP_ENV", "test")

    async def _override():
        yield db

    headers = _auth_headers(user, tenant)
    headers["X-Tenant-Id"] = str(other.id)

    app.dependency_overrides[get_db] = _override
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            files = {"file": ("demo.pdf", b"%PDF-1.4 stub", "application/pdf")}
            res = await client.post("/api/v1/ai-extract/pi", headers=headers, files=files)
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert res.status_code in {401, 403, 404}, res.text


@pytest.mark.asyncio
async def test_pi_extract_redacts_pii_in_source_text(monkeypatch):
    from app.modules.ai_extract.schemas import ExtractedField
    from app.modules.ai_extract.service import _redact_pi_response_text

    fields = {
        "buyer_name": ExtractedField(
            value="Buyer contact@example.com",
            confidence=0.9,
            source_text="Call 01712345678 or contact@example.com",
        )
    }
    unmapped = ["Card 4111 1111 1111 1111 leftover"]
    cleaned, cleaned_unmapped = _redact_pi_response_text(fields, unmapped)
    assert "[EMAIL_REDACTED]" in str(cleaned["buyer_name"].value)
    assert "[PHONE_REDACTED]" in (cleaned["buyer_name"].source_text or "")
    assert "[EMAIL_REDACTED]" in (cleaned["buyer_name"].source_text or "")
    assert "[CARD_REDACTED]" in cleaned_unmapped[0]


@pytest.mark.asyncio
async def test_circuit_breaker_memory_opens_and_clears(monkeypatch):
    from app.modules.ai_tool import guardrails

    class _Settings:
        ai_circuit_breaker_failure_threshold = 2
        ai_circuit_breaker_cooldown_seconds = 60

    guardrails._breaker_state.clear()
    monkeypatch.setattr(guardrails, "get_redis", lambda: None)
    monkeypatch.setattr(guardrails, "get_settings", lambda: _Settings())
    assert guardrails.get_redis() is None
    assert guardrails.get_settings().ai_circuit_breaker_failure_threshold == 2
    assert await guardrails.should_block_circuit("tool.demo") is False
    await guardrails.record_circuit_failure("tool.demo")
    assert guardrails._breaker_state.get("tool.demo", {}).get("failures") == 1
    assert await guardrails.should_block_circuit("tool.demo") is False
    await guardrails.record_circuit_failure("tool.demo")
    state = guardrails._breaker_state.get("tool.demo") or {}
    assert int(state.get("failures", 0)) >= 2, state
    assert float(state.get("opened_until", 0.0)) > 0.0, state
    assert await guardrails.should_block_circuit("tool.demo") is True
    await guardrails.record_circuit_success("tool.demo")
    assert await guardrails.should_block_circuit("tool.demo") is False


@pytest.mark.asyncio
async def test_circuit_breaker_and_rate_limit_use_redis(monkeypatch):
    """Shared Redis path for rate-limit + circuit breaker (P0-1 / P0-4)."""
    from app.modules.ai_tool import guardrails

    class _FakeRedis:
        def __init__(self) -> None:
            self.store: dict[str, str | int] = {}
            self.ttls: dict[str, int] = {}

        async def incr(self, key: str) -> int:
            n = int(self.store.get(key, 0) or 0) + 1
            self.store[key] = n
            return n

        async def decr(self, key: str) -> int:
            n = int(self.store.get(key, 0) or 0) - 1
            self.store[key] = n
            return n

        async def expire(self, key: str, seconds: int) -> bool:
            self.ttls[key] = seconds
            return True

        async def get(self, key: str):
            return self.store.get(key)

        async def set(self, key: str, value: str, ex: int | None = None) -> bool:
            self.store[key] = value
            if ex is not None:
                self.ttls[key] = ex
            return True

        async def delete(self, *keys: str) -> int:
            n = 0
            for key in keys:
                if key in self.store:
                    del self.store[key]
                    n += 1
                self.ttls.pop(key, None)
            return n

    class _Settings:
        ai_rate_limit_window_seconds = 60
        ai_rate_limit_heavy_per_window = 2
        ai_rate_limit_chat_per_window = 10
        ai_rate_limit_read_per_window = 10
        ai_circuit_breaker_failure_threshold = 2
        ai_circuit_breaker_cooldown_seconds = 45

    fake = _FakeRedis()
    guardrails._breaker_state.clear()
    guardrails._rate_buckets.clear()
    monkeypatch.setattr(guardrails, "get_redis", lambda: fake)
    monkeypatch.setattr(guardrails, "get_settings", lambda: _Settings())

    await guardrails.enforce_route_rate_limit(key="t1:u1", category="heavy")
    await guardrails.enforce_route_rate_limit(key="t1:u1", category="heavy")
    with pytest.raises(Exception) as exc:
        await guardrails.enforce_route_rate_limit(key="t1:u1", category="heavy")
    assert getattr(exc.value, "status_code", None) == 429
    assert any(str(k).startswith("ai:rate:heavy:") for k in fake.store)

    await guardrails.record_circuit_failure("tool.redis")
    await guardrails.record_circuit_failure("tool.redis")
    assert await guardrails.should_block_circuit("tool.redis") is True
    assert fake.store.get("ai:breaker:open:tool.redis") == "1"
    await guardrails.record_circuit_success("tool.redis")
    assert await guardrails.should_block_circuit("tool.redis") is False


@pytest.mark.asyncio
async def test_commercial_module_gate_allows_trade_or_merch(monkeypatch):
    from app.modules.ai_tool.agent import catalog

    class _T:
        feature_flags = {"trade_enabled": True}

    class _Ctx:
        db = None
        tenant = _T()
        user = object()

    async def _access(_db, _tenant, _user, key: str) -> bool:
        return key == "trade.access"

    monkeypatch.setattr(catalog, "can_access_module", _access)
    assert await catalog._commercial_module_allowed(_Ctx()) is True

    class _TOff:
        feature_flags = {"trade_enabled": False}

    ctx_off = _Ctx()
    ctx_off.tenant = _TOff()
    assert await catalog._commercial_module_allowed(ctx_off) is False

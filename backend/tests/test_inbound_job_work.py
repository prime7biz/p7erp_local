"""Inbound Job Work (CMT) — flag, tenant isolation, zero-value materials, bill idempotency.

Run: docker compose exec backend pytest tests/test_inbound_job_work.py -q
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.common.auth import create_access_token, hash_password
from app.database import get_db
from app.main import app
from app.models import Role, StockMovement, Tenant, User
from app.models.costing import Item, ItemCategory, ItemUnit
from app.models.customer import Customer
from app.models.finance import AccountingPeriod, ChartOfAccount, Voucher, VoucherLine
from app.models.job_work import JobWorkMaterialLedger
from app.models.merch import Bom, BomItem
from app.models.tenant import TenantType
from app.modules.finance.system_coa_seeding_service import seed_tenant_system_coa

API = "/api/v1/job-work"


async def _seed(db, *, flag_on: bool = True):
    slug = uuid.uuid4().hex[:10]
    flags = {"inbound_job_work_v1": True} if flag_on else {}
    tenant = Tenant(
        name=f"JobWork {slug}",
        tenant_type=TenantType.both,
        is_active=True,
        company_code=f"JW{slug}"[:18].upper(),
        feature_flags=flags,
        base_currency="BDT",
    )
    db.add(tenant)
    await db.flush()
    role = Role(
        tenant_id=tenant.id,
        name="admin",
        display_name="Admin",
        permissions={"*": True, "production.access": True},
    )
    db.add(role)
    await db.flush()
    user = User(
        tenant_id=tenant.id,
        role_id=role.id,
        email=f"jw_{slug}@example.com",
        username=f"jw_{slug}",
        password_hash=await hash_password("StrongPass123!"),
        is_active=True,
    )
    db.add(user)
    await db.flush()

    customer = Customer(
        tenant_id=tenant.id,
        customer_code=f"C{slug[:8]}",
        name=f"Principal {slug}",
        status="active",
    )
    db.add(customer)
    cat = ItemCategory(tenant_id=tenant.id, category_code=f"C{slug[:6]}", name="Fabric")
    unit = ItemUnit(tenant_id=tenant.id, unit_code=f"U{slug[:6]}", name="Kg")
    db.add(cat)
    db.add(unit)
    await db.flush()
    item = Item(
        tenant_id=tenant.id,
        item_code=f"I{slug[:8]}",
        name="JW fabric",
        category_id=cat.id,
        unit_id=unit.id,
        default_cost=Decimal("0"),
        avg_cost=Decimal("0"),
    )
    db.add(item)
    db.add(
        AccountingPeriod(
            tenant_id=tenant.id,
            period_name="FY",
            start_date=date(2020, 1, 1),
            end_date=date(2035, 12, 31),
            is_closed=False,
        )
    )
    await seed_tenant_system_coa(db, tenant.id)
    await db.commit()
    return tenant, user, customer, item


def _headers(user: User, tenant: Tenant) -> dict[str, str]:
    uid = int(user.id)
    tid = int(tenant.id)
    sv = int(user.auth_session_version or 0)
    token = create_access_token(uid, tenant_id=tid, session_version=sv)
    return {"Authorization": f"Bearer {token}", "X-Tenant-Id": str(tid)}


@pytest.mark.asyncio
async def test_flag_off_returns_404(db_session_integration):
    db = db_session_integration
    tenant, user, _c, _i = await _seed(db, flag_on=False)

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            res = await client.get(f"{API}/contracts", headers=_headers(user, tenant))
        assert res.status_code == 404
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_cross_tenant_denied(db_session_integration):
    db = db_session_integration
    t1, u1, c1, i1 = await _seed(db, flag_on=True)
    t2, u2, _c2, _i2 = await _seed(db, flag_on=True)

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            created = await client.post(
                f"{API}/contracts",
                headers=_headers(u1, t1),
                json={
                    "customer_id": c1.id,
                    "cm_rate": "25",
                    "do_sewing": True,
                    "deliverables": [{"style_ref": "S1", "qty_ordered": "100"}],
                    "materials": [{"item_id": i1.id, "consumption_per_unit": "0.2", "qty_planned": "20"}],
                },
            )
            assert created.status_code == 201, created.text
            cid = created.json()["id"]
            denied = await client.get(f"{API}/contracts/{cid}", headers=_headers(u2, t2))
            assert denied.status_code == 404
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_receive_zero_value_no_stock_movement(db_session_integration):
    db = db_session_integration
    tenant, user, customer, item = await _seed(db, flag_on=True)
    tenant_id = int(tenant.id)
    customer_id = int(customer.id)
    item_id = int(item.id)

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        transport = ASGITransport(app=app)
        headers = _headers(user, tenant)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            created = await client.post(
                f"{API}/contracts",
                headers=headers,
                json={
                    "customer_id": customer_id,
                    "cm_rate": "10",
                    "do_cutting": True,
                    "deliverables": [{"qty_ordered": "50"}],
                    "materials": [{"item_id": item_id, "consumption_per_unit": "1", "qty_planned": "50"}],
                },
            )
            assert created.status_code == 201, created.text
            body = created.json()
            cid = body["id"]
            mid = body["materials"][0]["id"]
            assert (await client.post(f"{API}/contracts/{cid}/confirm", headers=headers)).status_code == 200
            recv = await client.post(
                f"{API}/contracts/{cid}/materials/receive",
                headers=headers,
                json={"material_id": mid, "qty": "50"},
            )
            assert recv.status_code == 200, recv.text
            assert recv.json()["materials"][0]["qty_received"] == "50.0000"
            over = await client.post(
                f"{API}/contracts/{cid}/materials/consume",
                headers=headers,
                json={"material_id": mid, "qty": "51"},
            )
            assert over.status_code == 400

        sm = (await db.execute(select(StockMovement).where(StockMovement.tenant_id == tenant_id))).scalars().all()
        assert sm == []
        ledger = (
            await db.execute(
                select(JobWorkMaterialLedger).where(
                    JobWorkMaterialLedger.tenant_id == tenant_id,
                    JobWorkMaterialLedger.contract_id == cid,
                )
            )
        ).scalars().all()
        assert len(ledger) == 1
        assert ledger[0].movement_kind == "RECEIVE"
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_bill_permission_denied_for_viewer(db_session_integration):
    """job_work.bill is fail-closed: non-admin without explicit true gets 403."""
    db = db_session_integration
    slug = uuid.uuid4().hex[:10]
    tenant = Tenant(
        name=f"JWView {slug}",
        tenant_type=TenantType.both,
        is_active=True,
        company_code=f"JV{slug}"[:18].upper(),
        feature_flags={"inbound_job_work_v1": True},
        base_currency="BDT",
    )
    db.add(tenant)
    await db.flush()
    role = Role(
        tenant_id=tenant.id,
        name="viewer",
        display_name="Viewer",
        permissions={"production.access": True, "job_work.view": True, "job_work.manage": True},
    )
    db.add(role)
    await db.flush()
    user = User(
        tenant_id=tenant.id,
        role_id=role.id,
        email=f"jv_{slug}@example.com",
        username=f"jv_{slug}",
        password_hash=await hash_password("StrongPass123!"),
        is_active=True,
    )
    db.add(user)
    customer = Customer(
        tenant_id=tenant.id,
        customer_code=f"C{slug[:8]}",
        name="Principal",
        status="active",
    )
    db.add(customer)
    await db.commit()

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        transport = ASGITransport(app=app)
        headers = _headers(user, tenant)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            created = await client.post(
                f"{API}/contracts",
                headers=headers,
                json={
                    "customer_id": customer.id,
                    "cm_rate": "10",
                    "do_sewing": True,
                    "deliverables": [{"qty_ordered": "1"}],
                },
            )
            assert created.status_code == 201, created.text
            cid = created.json()["id"]
            assert (await client.post(f"{API}/contracts/{cid}/confirm", headers=headers)).status_code == 200
            bill = await client.post(
                f"{API}/contracts/{cid}/bills",
                headers=headers,
                json={"request_id": "denied-1", "qty_billed": "1"},
            )
            assert bill.status_code == 403
            close = await client.post(f"{API}/contracts/{cid}/close", headers=headers)
            assert close.status_code == 403
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_bill_idempotent_and_close_blocked_by_ar(db_session_integration):
    db = db_session_integration
    tenant, user, customer, item = await _seed(db, flag_on=True)

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        transport = ASGITransport(app=app)
        headers = _headers(user, tenant)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            created = await client.post(
                f"{API}/contracts",
                headers=headers,
                json={
                    "customer_id": customer.id,
                    "cm_rate": "20",
                    "do_finishing": True,
                    "deliverables": [{"style_ref": "A", "qty_ordered": "10"}],
                    "materials": [{"item_id": item.id, "consumption_per_unit": "0", "qty_planned": "0"}],
                },
            )
            assert created.status_code == 201, created.text
            detail = created.json()
            cid = detail["id"]
            did = detail["deliverables"][0]["id"]
            assert (await client.post(f"{API}/contracts/{cid}/confirm", headers=headers)).status_code == 200
            deliv = await client.post(
                f"{API}/contracts/{cid}/deliveries",
                headers=headers,
                json={"lines": [{"deliverable_id": did, "qty_delivered": "10", "qty_rejected": "1"}]},
            )
            assert deliv.status_code == 201, deliv.text
            assert deliv.json()["qty_accepted"] == "9.0000"

            preview = await client.get(f"{API}/contracts/{cid}/close-preview", headers=headers)
            assert preview.status_code == 200
            assert preview.json()["can_close"] is False

            bill1 = await client.post(
                f"{API}/contracts/{cid}/bills",
                headers=headers,
                json={"request_id": "idem-1", "qty_billed": "9"},
            )
            assert bill1.status_code == 201, bill1.text
            assert bill1.json()["gross_amount"] == "180.00"
            bill2 = await client.post(
                f"{API}/contracts/{cid}/bills",
                headers=headers,
                json={"request_id": "idem-1", "qty_billed": "9"},
            )
            assert bill2.status_code == 201
            assert bill2.json()["id"] == bill1.json()["id"]

            preview2 = await client.get(f"{API}/contracts/{cid}/close-preview", headers=headers)
            assert preview2.json()["can_close"] is False
            assert any("AR" in b or "Open" in b for b in preview2.json()["blockers"])

        vouchers = (
            await db.execute(
                select(Voucher).where(Voucher.tenant_id == tenant.id, Voucher.source_module == "JOB_WORK")
            )
        ).scalars().all()
        assert len(vouchers) == 1
        lines = (
            await db.execute(select(VoucherLine).where(VoucherLine.voucher_id == vouchers[0].id))
        ).scalars().all()
        debits = sum((Decimal(str(ln.amount)) for ln in lines if (ln.entry_type or "").upper() == "DEBIT"), Decimal("0"))
        credits = sum((Decimal(str(ln.amount)) for ln in lines if (ln.entry_type or "").upper() == "CREDIT"), Decimal("0"))
        assert debits == credits
        assert debits == Decimal("180.00")
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_close_blocked_while_materials_remain(db_session_integration):
    db = db_session_integration
    tenant, user, customer, item = await _seed(db, flag_on=True)

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        transport = ASGITransport(app=app)
        headers = _headers(user, tenant)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            created = await client.post(
                f"{API}/contracts",
                headers=headers,
                json={
                    "customer_id": customer.id,
                    "cm_rate": "5",
                    "do_cutting": True,
                    "deliverables": [{"qty_ordered": "10"}],
                    "materials": [{"item_id": item.id, "consumption_per_unit": "1", "qty_planned": "10"}],
                },
            )
            assert created.status_code == 201, created.text
            body = created.json()
            cid = body["id"]
            mid = body["materials"][0]["id"]
            assert (await client.post(f"{API}/contracts/{cid}/confirm", headers=headers)).status_code == 200
            assert (
                await client.post(
                    f"{API}/contracts/{cid}/materials/receive",
                    headers=headers,
                    json={"material_id": mid, "qty": "10"},
                )
            ).status_code == 200
            # Receive only — remaining > 0 must block close
            preview = await client.get(f"{API}/contracts/{cid}/close-preview", headers=headers)
            assert preview.status_code == 200
            assert preview.json()["can_close"] is False
            assert any("material" in b.lower() or "remaining" in b.lower() for b in preview.json()["blockers"])
            close = await client.post(f"{API}/contracts/{cid}/close", headers=headers)
            assert close.status_code in (400, 409)

            # No inventory / finance vouchers from material receive
            vouchers = (await db.execute(select(Voucher).where(Voucher.tenant_id == tenant.id))).scalars().all()
            assert vouchers == []
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_multi_line_create_terms_signatories_and_print(db_session_integration):
    db = db_session_integration
    tenant, user, customer, item = await _seed(db, flag_on=True)

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        headers = _headers(user, tenant)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            created = await client.post(
                f"{API}/contracts",
                headers=headers,
                json={
                    "customer_id": customer.id,
                    "cm_rate": "12.50",
                    "do_sewing": True,
                    "do_finishing": True,
                    "payment_terms": "Net 30",
                    "terms_and_conditions": ["Principal supplies free-issue fabric", "CM billed on accepted delivery"],
                    "our_signatory_name": "Factory Manager",
                    "our_signatory_designation": "GM",
                    "principal_signatory_name": "Buyer Rep",
                    "principal_signatory_designation": "Director",
                    "deliverables": [
                        {"style_ref": "STY-A", "qty_ordered": "100", "color": "Red"},
                        {"style_ref": "STY-B", "qty_ordered": "50", "color": "Blue"},
                    ],
                    "materials": [
                        {"item_id": item.id, "consumption_per_unit": "0.5", "qty_planned": "75"},
                    ],
                },
            )
            assert created.status_code == 201, created.text
            body = created.json()
            assert body["qty_ordered_total"] == "150.0000"
            assert len(body["deliverables"]) == 2
            assert body["payment_terms"] == "Net 30"
            assert body["terms_and_conditions"] == [
                "Principal supplies free-issue fabric",
                "CM billed on accepted delivery",
            ]
            assert body["our_signatory_name"] == "Factory Manager"
            assert body["materials"][0]["item_code"] == item.item_code
            assert body["materials"][0]["item_name"] == item.name

            printed = await client.get(f"{API}/contracts/{body['id']}/print", headers=headers)
            assert printed.status_code == 200, printed.text
            payload = printed.json()
            assert payload["document_type"] == "JOB_WORK_CONTRACT_AGREEMENT"
            assert payload["estimated_cm"]["net_amount"] == "1875.00"
            assert payload["estimated_cm"]["gross_amount"] == "1875.00"
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_accounting_tags_require_bill_permission(db_session_integration):
    db = db_session_integration
    slug = uuid.uuid4().hex[:10]
    tenant = Tenant(
        name=f"JWAcct {slug}",
        tenant_type=TenantType.both,
        is_active=True,
        company_code=f"JA{slug}"[:18].upper(),
        feature_flags={"inbound_job_work_v1": True},
        base_currency="BDT",
    )
    db.add(tenant)
    await db.flush()
    role = Role(
        tenant_id=tenant.id,
        name="operator",
        display_name="Operator",
        permissions={
            "production.access": True,
            "job_work.view": True,
            "job_work.manage": True,
        },
    )
    db.add(role)
    await db.flush()
    user = User(
        tenant_id=tenant.id,
        role_id=role.id,
        email=f"ja_{slug}@example.com",
        username=f"ja_{slug}",
        password_hash=await hash_password("StrongPass123!"),
        is_active=True,
    )
    db.add(user)
    customer = Customer(
        tenant_id=tenant.id,
        customer_code=f"C{slug[:8]}",
        name="Principal",
        status="active",
    )
    db.add(customer)
    await seed_tenant_system_coa(db, tenant.id)
    await db.commit()

    from app.models.finance import ChartOfAccount, CostCenter

    cc = CostCenter(tenant_id=tenant.id, center_code=f"CC{slug[:6]}", name="Sewing", is_active=True)
    db.add(cc)
    await db.flush()
    ar = (
        await db.execute(
            select(ChartOfAccount).where(
                ChartOfAccount.tenant_id == tenant.id,
                ChartOfAccount.system_code == "ACCOUNTS_RECEIVABLE_TRADE",
            )
        )
    ).scalar_one_or_none()
    # Fallback: any posting asset account
    if ar is None:
        ar = (
            await db.execute(select(ChartOfAccount).where(ChartOfAccount.tenant_id == tenant.id).limit(1))
        ).scalar_one()
    await db.commit()
    customer_id = int(customer.id)
    cc_id = int(cc.id)
    ar_id = int(ar.id)

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        headers = _headers(user, tenant)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            denied = await client.post(
                f"{API}/contracts",
                headers=headers,
                json={
                    "customer_id": customer_id,
                    "cm_rate": "10",
                    "do_sewing": True,
                    "cost_center_id": cc_id,
                    "deliverables": [{"qty_ordered": "1"}],
                },
            )
            assert denied.status_code == 403, denied.text

            created = await client.post(
                f"{API}/contracts",
                headers=headers,
                json={
                    "customer_id": customer_id,
                    "cm_rate": "10",
                    "do_sewing": True,
                    "deliverables": [{"qty_ordered": "1"}],
                },
            )
            assert created.status_code == 201, created.text
            cid = created.json()["id"]
            put_denied = await client.put(
                f"{API}/contracts/{cid}/accounting",
                headers=headers,
                json={"cost_center_id": cc_id, "ar_account_id": ar_id},
            )
            assert put_denied.status_code == 403
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_receive_batch_atomicity_and_duplicates(db_session_integration):
    db = db_session_integration
    tenant, user, customer, item = await _seed(db, flag_on=True)
    cat = (
        await db.execute(select(Item).where(Item.id == item.id))
    ).scalar_one()
    item2 = Item(
        tenant_id=tenant.id,
        item_code=f"{item.item_code}-2",
        name="JW fabric 2",
        category_id=cat.category_id,
        unit_id=cat.unit_id,
        default_cost=Decimal("0"),
        avg_cost=Decimal("0"),
    )
    db.add(item2)
    await db.commit()

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        headers = _headers(user, tenant)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            created = await client.post(
                f"{API}/contracts",
                headers=headers,
                json={
                    "customer_id": customer.id,
                    "cm_rate": "8",
                    "do_cutting": True,
                    "deliverables": [{"qty_ordered": "20"}],
                    "materials": [
                        {"item_id": item.id, "consumption_per_unit": "1", "qty_planned": "20"},
                        {"item_id": item2.id, "consumption_per_unit": "1", "qty_planned": "10"},
                    ],
                },
            )
            assert created.status_code == 201, created.text
            body = created.json()
            cid = body["id"]
            m1 = body["materials"][0]["id"]
            m2 = body["materials"][1]["id"]
            assert (await client.post(f"{API}/contracts/{cid}/confirm", headers=headers)).status_code == 200

            dup = await client.post(
                f"{API}/contracts/{cid}/materials/receive-batch",
                headers=headers,
                json={
                    "doc_no": "GP-1",
                    "lines": [
                        {"material_id": m1, "qty": "5"},
                        {"material_id": m1, "qty": "3"},
                    ],
                },
            )
            assert dup.status_code == 400

            bad = await client.post(
                f"{API}/contracts/{cid}/materials/receive-batch",
                headers=headers,
                json={
                    "doc_no": "GP-2",
                    "lines": [
                        {"material_id": m1, "qty": "5"},
                        {"material_id": 99999999, "qty": "1"},
                    ],
                },
            )
            assert bad.status_code == 404
            detail = (await client.get(f"{API}/contracts/{cid}", headers=headers)).json()
            assert Decimal(detail["materials"][0]["qty_received"]) == Decimal("0")
            assert Decimal(detail["materials"][1]["qty_received"]) == Decimal("0")

            ok = await client.post(
                f"{API}/contracts/{cid}/materials/receive-batch",
                headers=headers,
                json={
                    "doc_no": "GP-3",
                    "note": "Gate receive",
                    "lines": [
                        {"material_id": m1, "qty": "20"},
                        {"material_id": m2, "qty": "10"},
                    ],
                },
            )
            assert ok.status_code == 200, ok.text
            mats = {m["id"]: m for m in ok.json()["materials"]}
            assert mats[m1]["qty_received"] == "20.0000"
            assert mats[m2]["qty_received"] == "10.0000"

            ledger = await client.get(f"{API}/contracts/{cid}/materials/ledger?limit=10&offset=0", headers=headers)
            assert ledger.status_code == 200
            assert ledger.headers.get("X-Total-Count") == "2"
            assert all(row["doc_no"] == "GP-3" for row in ledger.json())
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_transfer_to_cmt_order_idempotent_and_bom_blocked(db_session_integration):
    db = db_session_integration
    tenant, user, customer, item = await _seed(db, flag_on=True)
    # Admin role already has * and production; ensure merch.access for enforce mode.
    role = (
        await db.execute(select(Role).where(Role.tenant_id == tenant.id, Role.id == user.role_id))
    ).scalar_one()
    perms = dict(role.permissions or {})
    perms["merch.access"] = True
    role.permissions = perms
    await db.commit()

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        headers = _headers(user, tenant)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            created = await client.post(
                f"{API}/contracts",
                headers=headers,
                json={
                    "customer_id": customer.id,
                    "cm_rate": "15",
                    "do_sewing": True,
                    "deliverables": [{"style_ref": "CMT-STY", "qty_ordered": "80"}],
                    "materials": [{"item_id": item.id, "consumption_per_unit": "1", "qty_planned": "80"}],
                },
            )
            assert created.status_code == 201, created.text
            cid = created.json()["id"]

            draft_xfer = await client.post(f"{API}/contracts/{cid}/transfer-to-order", headers=headers)
            assert draft_xfer.status_code == 409

            assert (await client.post(f"{API}/contracts/{cid}/confirm", headers=headers)).status_code == 200
            x1 = await client.post(f"{API}/contracts/{cid}/transfer-to-order", headers=headers)
            assert x1.status_code == 200, x1.text
            body = x1.json()
            assert body["already_transferred"] is False
            assert body["order_code"].startswith("CMT-")
            assert body["followup_actions_created"] == 8
            assert body["style_id"] is not None

            x2 = await client.post(f"{API}/contracts/{cid}/transfer-to-order", headers=headers)
            assert x2.status_code == 200
            assert x2.json()["already_transferred"] is True
            assert x2.json()["order_id"] == body["order_id"]

            detail = (await client.get(f"{API}/contracts/{cid}", headers=headers)).json()
            assert detail["linked_order_id"] == body["order_id"]
            assert detail["linked_order_code"] == body["order_code"]

            order_res = await client.get(f"/api/v1/orders/{body['order_id']}", headers=headers)
            assert order_res.status_code == 200, order_res.text
            order = order_res.json()
            assert order["order_type"] == "cmt"
            assert order["job_work_contract_id"] == cid
            assert order["job_work_contract_no"] == detail["contract_no"]

            bom = await client.post(
                "/api/v1/merch/order-boms/from-order",
                headers=headers,
                json={"order_id": body["order_id"]},
            )
            assert bom.status_code == 409, bom.text
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_transfer_requires_merch_access_when_rbac_enforced(db_session_integration):
    db = db_session_integration
    slug = uuid.uuid4().hex[:10]
    tenant = Tenant(
        name=f"JWMerch {slug}",
        tenant_type=TenantType.both,
        is_active=True,
        company_code=f"JM{slug}"[:18].upper(),
        feature_flags={"inbound_job_work_v1": True, "rbac_enforcement": "enforce"},
        base_currency="BDT",
    )
    db.add(tenant)
    await db.flush()
    role = Role(
        tenant_id=tenant.id,
        name="production",
        display_name="Production",
        permissions={
            "production.access": True,
            "job_work.view": True,
            "job_work.manage": True,
        },
    )
    db.add(role)
    await db.flush()
    user = User(
        tenant_id=tenant.id,
        role_id=role.id,
        email=f"jm_{slug}@example.com",
        username=f"jm_{slug}",
        password_hash=await hash_password("StrongPass123!"),
        is_active=True,
    )
    db.add(user)
    customer = Customer(
        tenant_id=tenant.id,
        customer_code=f"C{slug[:8]}",
        name="Principal",
        status="active",
    )
    db.add(customer)
    await db.commit()

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        headers = _headers(user, tenant)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            created = await client.post(
                f"{API}/contracts",
                headers=headers,
                json={
                    "customer_id": customer.id,
                    "cm_rate": "10",
                    "do_sewing": True,
                    "deliverables": [{"qty_ordered": "5"}],
                },
            )
            assert created.status_code == 201, created.text
            cid = created.json()["id"]
            assert (await client.post(f"{API}/contracts/{cid}/confirm", headers=headers)).status_code == 200
            xfer = await client.post(f"{API}/contracts/{cid}/transfer-to-order", headers=headers)
            assert xfer.status_code == 403
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_materials_replace_blocked_after_confirm(db_session_integration):
    db = db_session_integration
    tenant, user, customer, item = await _seed(db, flag_on=True)

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        headers = _headers(user, tenant)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            created = await client.post(
                f"{API}/contracts",
                headers=headers,
                json={
                    "customer_id": customer.id,
                    "cm_rate": "8",
                    "do_sewing": True,
                    "deliverables": [{"qty_ordered": "12"}],
                    "materials": [{"item_id": item.id, "consumption_per_unit": "1", "qty_planned": "12"}],
                },
            )
            assert created.status_code == 201, created.text
            cid = created.json()["id"]
            assert (await client.post(f"{API}/contracts/{cid}/confirm", headers=headers)).status_code == 200
            blocked = await client.put(
                f"{API}/contracts/{cid}",
                headers=headers,
                json={
                    "materials": [{"item_id": item.id, "consumption_per_unit": "1", "qty_planned": "20"}],
                },
            )
            assert blocked.status_code == 409
            assert "DRAFT" in (blocked.json().get("detail") or "")
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_delivery_print_and_partial_bill_then_receipt(db_session_integration):
    db = db_session_integration
    tenant, user, customer, item = await _seed(db, flag_on=True)
    tenant_id = int(tenant.id)
    customer_id = int(customer.id)
    customer_name = customer.name
    item_id = int(item.id)
    cash_id = int(
        (
            await db.execute(
                select(ChartOfAccount.id).where(
                    ChartOfAccount.tenant_id == tenant_id,
                    ChartOfAccount.system_code == "CASH_IN_HAND",
                )
            )
        ).scalar_one()
    )
    other_tenant, _ou, _oc, _oi = await _seed(db, flag_on=True)
    other_cash_id = int(
        (
            await db.execute(
                select(ChartOfAccount.id).where(
                    ChartOfAccount.tenant_id == other_tenant.id,
                    ChartOfAccount.system_code == "CASH_IN_HAND",
                )
            )
        ).scalar_one()
    )

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        headers = _headers(user, tenant)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            created = await client.post(
                f"{API}/contracts",
                headers=headers,
                json={
                    "customer_id": customer_id,
                    "cm_rate": "10",
                    "do_sewing": True,
                    "deliverables": [{"style_ref": "DLV", "qty_ordered": "10"}],
                    "materials": [{"item_id": item_id, "consumption_per_unit": "0", "qty_planned": "0"}],
                },
            )
            assert created.status_code == 201, created.text
            detail = created.json()
            cid = detail["id"]
            did = detail["deliverables"][0]["id"]
            assert (await client.post(f"{API}/contracts/{cid}/confirm", headers=headers)).status_code == 200

            deliv = await client.post(
                f"{API}/contracts/{cid}/deliveries",
                headers=headers,
                json={
                    "delivery_date": "2026-03-01",
                    "reference_doc": "DN-REF-1",
                    "notes": "Partial ship",
                    "lines": [{"deliverable_id": did, "qty_delivered": "10", "qty_rejected": "0"}],
                },
            )
            assert deliv.status_code == 201, deliv.text
            delivery_id = deliv.json()["id"]
            assert deliv.json()["reference_doc"] == "DN-REF-1"

            printed = await client.get(
                f"{API}/contracts/{cid}/deliveries/{delivery_id}/print",
                headers=headers,
            )
            assert printed.status_code == 200, printed.text
            payload = printed.json()
            assert payload["document_type"] == "JOB_WORK_DELIVERY_NOTE"
            assert payload["contract_no"] == detail["contract_no"]
            assert payload["delivery"]["id"] == delivery_id
            assert payload["principal_company"]["name"] == customer_name

            bill1 = await client.post(
                f"{API}/contracts/{cid}/bills",
                headers=headers,
                json={"request_id": "partial-bill-1", "qty_billed": "4"},
            )
            assert bill1.status_code == 201, bill1.text
            assert bill1.json()["qty_billed"] == "4.0000"
            assert bill1.json()["gross_amount"] == "40.00"
            bill_id = bill1.json()["id"]

            bill2 = await client.post(
                f"{API}/contracts/{cid}/bills",
                headers=headers,
                json={"request_id": "partial-bill-2", "qty_billed": "6"},
            )
            assert bill2.status_code == 201, bill2.text
            assert bill2.json()["qty_billed"] == "6.0000"
            assert bill2.json()["id"] != bill_id

            over = await client.post(
                f"{API}/contracts/{cid}/bills",
                headers=headers,
                json={"request_id": "partial-bill-3", "qty_billed": "1"},
            )
            assert over.status_code == 400

            rcpt = await client.post(
                f"{API}/contracts/{cid}/receipts",
                headers=headers,
                json={
                    "bill_id": bill_id,
                    "amount": "40.00",
                    "cash_or_bank_account_id": cash_id,
                    "request_id": "rcpt-1",
                },
            )
            assert rcpt.status_code == 201, rcpt.text
            assert rcpt.json()["cash_or_bank_account_id"] == cash_id
            assert rcpt.json()["voucher_id"] is not None

            denied = await client.post(
                f"{API}/contracts/{cid}/receipts",
                headers=headers,
                json={
                    "bill_id": bill2.json()["id"],
                    "amount": "10.00",
                    "cash_or_bank_account_id": other_cash_id,
                    "request_id": "rcpt-xtenant",
                },
            )
            assert denied.status_code in (400, 404)

        vouchers = (
            await db.execute(
                select(Voucher).where(Voucher.tenant_id == tenant_id, Voucher.source_module == "JOB_WORK")
            )
        ).scalars().all()
        assert len(vouchers) >= 3  # 2 bills + 1 receipt
        for v in vouchers:
            lines = (
                await db.execute(select(VoucherLine).where(VoucherLine.voucher_id == v.id))
            ).scalars().all()
            debits = sum(
                (Decimal(str(ln.amount)) for ln in lines if (ln.entry_type or "").upper() == "DEBIT"),
                Decimal("0"),
            )
            credits = sum(
                (Decimal(str(ln.amount)) for ln in lines if (ln.entry_type or "").upper() == "CREDIT"),
                Decimal("0"),
            )
            assert debits == credits
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_cmt_single_line_po_blocked(db_session_integration):
    """Defense-in-depth: even a hand-linked APPROVED BOM cannot create PO for CMT orders."""
    db = db_session_integration
    tenant, user, customer, item = await _seed(db, flag_on=True)
    role = (
        await db.execute(select(Role).where(Role.tenant_id == tenant.id, Role.id == user.role_id))
    ).scalar_one()
    perms = dict(role.permissions or {})
    perms["merch.access"] = True
    role.permissions = perms
    await db.commit()

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        headers = _headers(user, tenant)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            created = await client.post(
                f"{API}/contracts",
                headers=headers,
                json={
                    "customer_id": customer.id,
                    "cm_rate": "12",
                    "do_sewing": True,
                    "deliverables": [{"style_ref": "PO-BLOCK", "qty_ordered": "20"}],
                    "materials": [{"item_id": item.id, "consumption_per_unit": "1", "qty_planned": "20"}],
                },
            )
            assert created.status_code == 201, created.text
            cid = created.json()["id"]
            assert (await client.post(f"{API}/contracts/{cid}/confirm", headers=headers)).status_code == 200
            xfer = await client.post(f"{API}/contracts/{cid}/transfer-to-order", headers=headers)
            assert xfer.status_code == 200, xfer.text
            order_id = xfer.json()["order_id"]
            style_id = xfer.json()["style_id"]

            bom = Bom(
                tenant_id=tenant.id,
                style_id=style_id,
                order_id=order_id,
                status="APPROVED",
                is_active=True,
                version_no=1,
                order_qty_snapshot=20,
            )
            db.add(bom)
            await db.flush()
            line = BomItem(
                tenant_id=tenant.id,
                bom_id=bom.id,
                item_id=item.id,
                category="FABRIC",
                base_consumption=Decimal("1"),
                bom_net_consumption_per_unit=1.0,
            )
            db.add(line)
            await db.commit()
            await db.refresh(line)

            po = await client.post(
                f"/api/v1/merch/order-boms/lines/{line.id}/purchase-order",
                headers=headers,
                json={"quantity": 5, "unit_price": "1"},
            )
            assert po.status_code == 409, po.text
            assert "CMT" in (po.json().get("detail") or "")

            bulk = await client.post(
                f"/api/v1/merch/order-boms/{bom.id}/generate-purchase-orders-bulk",
                headers=headers,
                json={},
            )
            assert bulk.status_code == 409, bulk.text
    finally:
        app.dependency_overrides.pop(get_db, None)

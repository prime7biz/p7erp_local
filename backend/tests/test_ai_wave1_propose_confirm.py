"""Wave 1: bank recon propose-matches (read-only) + party allocate propose (no write)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient

from app.common.auth import create_access_token
from app.database import get_db
from app.main import app
from app.models.finance import (
    BankAccount,
    BankReconciliation,
    BankStatementLine,
    PaymentRun,
)
from app.modules.finance.bank_recon_propose_service import propose_statement_matches
from app.modules.finance.party_ledger_bill_service import propose_auto_allocate
from tests.go_live_fixtures import create_admin_tenant_with_user


def _headers(user, tenant) -> dict[str, str]:
    token = create_access_token(
        user.id, tenant_id=tenant.id, session_version=user.auth_session_version
    )
    return {"Authorization": f"Bearer {token}", "X-Tenant-Id": str(tenant.id)}


@pytest.mark.asyncio
async def test_propose_statement_matches_read_only(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)

    bank = BankAccount(
        tenant_id=tenant.id,
        account_name="Wave1 Bank",
        account_number="W1-001",
        bank_name="Demo",
        currency="BDT",
        is_active=True,
    )
    db.add(bank)
    await db.flush()

    recon = BankReconciliation(
        tenant_id=tenant.id,
        bank_account_id=bank.id,
        statement_date=date.today(),
        statement_balance=Decimal("1000.00"),
        status="OPEN",
        is_finalized=False,
    )
    db.add(recon)
    await db.flush()

    run = PaymentRun(
        tenant_id=tenant.id,
        run_code=f"W1-{tenant.id}-1",
        bank_account_id=bank.id,
        run_date=date.today(),
        status="EXECUTED",
        total_amount=Decimal("250.00"),
        base_currency="BDT",
    )
    db.add(run)
    await db.flush()

    line = BankStatementLine(
        tenant_id=tenant.id,
        reconciliation_id=recon.id,
        transaction_date=date.today(),
        description="Vendor payout",
        debit_amount=Decimal("250.00"),
        credit_amount=Decimal("0"),
        matched_status="UNMATCHED",
    )
    db.add(line)
    await db.commit()

    result = await propose_statement_matches(
        db, tenant_id=tenant.id, recon_id=recon.id, tolerance=Decimal("1")
    )
    assert result["found"] is True
    assert len(result["proposals"]) == 1
    assert result["proposals"][0]["payment_run_id"] == run.id

    # Still unmatched after propose
    await db.refresh(line)
    assert (line.matched_status or "").upper() != "MATCHED"

    other, outsider, _ = await create_admin_tenant_with_user(db)
    cross = await propose_statement_matches(
        db, tenant_id=other.id, recon_id=recon.id, tolerance=Decimal("1")
    )
    assert cross["found"] is False

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            ok = await client.get(
                f"/api/v1/finance/banking/reconciliation/{recon.id}/propose-matches",
                headers=_headers(user, tenant),
            )
            denied = await client.get(
                f"/api/v1/finance/banking/reconciliation/{recon.id}/propose-matches",
                headers=_headers(outsider, other),
            )
            confirm = await client.post(
                f"/api/v1/finance/banking/reconciliation/{recon.id}/confirm-matches",
                headers=_headers(user, tenant),
                json={
                    "items": [
                        {
                            "statement_line_id": line.id,
                            "payment_run_id": run.id,
                        }
                    ],
                    "note": "Wave1 confirm",
                },
            )
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert ok.status_code == 200, ok.text
    assert denied.status_code == 404, denied.text
    assert confirm.status_code == 200, confirm.text
    assert confirm.json()["matched_count"] == 1
    await db.refresh(line)
    assert line.matched_status == "MATCHED"


@pytest.mark.asyncio
async def test_confirm_matches_rejects_empty_items(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    bank = BankAccount(
        tenant_id=tenant.id,
        account_name="Wave1 Bank Empty",
        account_number="W1-EMPTY",
        bank_name="Demo",
        currency="BDT",
        is_active=True,
    )
    db.add(bank)
    await db.flush()
    recon = BankReconciliation(
        tenant_id=tenant.id,
        bank_account_id=bank.id,
        statement_date=date.today(),
        statement_balance=Decimal("10.00"),
        status="OPEN",
        is_finalized=False,
    )
    db.add(recon)
    await db.flush()

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            res = await client.post(
                f"/api/v1/finance/banking/reconciliation/{recon.id}/confirm-matches",
                headers=_headers(user, tenant),
                json={"items": []},
            )
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert res.status_code == 400, res.text


@pytest.mark.asyncio
async def test_propose_auto_allocate_does_not_write(db_session_integration):
    """Propose with a posted voucher and no open bills returns empty and creates no allocations."""
    from sqlalchemy import func, select

    from app.models.finance import Voucher
    from app.models.party_ledger import PartyLedgerBillAllocation

    db = db_session_integration
    tenant, _, _ = await create_admin_tenant_with_user(db)
    voucher = Voucher(
        tenant_id=tenant.id,
        voucher_number="W1-PV-1",
        voucher_type="PAYMENT",
        voucher_date=date.today(),
        status="POSTED",
        currency="BDT",
        exchange_rate=Decimal("1"),
        base_currency="BDT",
    )
    db.add(voucher)
    await db.flush()

    before = (
        await db.execute(
            select(func.count()).select_from(PartyLedgerBillAllocation).where(
                PartyLedgerBillAllocation.tenant_id == tenant.id
            )
        )
    ).scalar_one()

    preview = await propose_auto_allocate(
        db,
        tenant.id,
        party_ledger_id=999999,
        payment_voucher=voucher,
        payment_amount=Decimal("100.00"),
        allocation_method="FIFO",
    )
    assert preview["proposals"] == []

    after = (
        await db.execute(
            select(func.count()).select_from(PartyLedgerBillAllocation).where(
                PartyLedgerBillAllocation.tenant_id == tenant.id
            )
        )
    ).scalar_one()
    assert after == before


@pytest.mark.asyncio
async def test_propose_auto_allocate_rejects_unposted_voucher(db_session_integration):
    from fastapi import HTTPException

    from app.models.finance import Voucher

    db = db_session_integration
    tenant, _, _ = await create_admin_tenant_with_user(db)
    voucher = Voucher(
        tenant_id=tenant.id,
        voucher_number="W1-PV-DRAFT",
        voucher_type="PAYMENT",
        voucher_date=date.today(),
        status="DRAFT",
        currency="BDT",
        exchange_rate=Decimal("1"),
        base_currency="BDT",
    )
    db.add(voucher)
    await db.flush()

    with pytest.raises(HTTPException) as exc:
        await propose_auto_allocate(
            db,
            tenant.id,
            party_ledger_id=1,
            payment_voucher=voucher,
            payment_amount=Decimal("50.00"),
        )
    assert exc.value.status_code == 400

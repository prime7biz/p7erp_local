"""P2-5: buyer AR overdue scorecard (flag OFF, read-only)."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from httpx import ASGITransport, AsyncClient

from app.common.auth import create_access_token
from app.database import get_db
from app.main import app
from app.models.customer import Customer
from app.models.finance import OutstandingBill
from app.modules.finance.buyer_ar_scorecard_service import build_buyer_ar_scorecard, score_band
from tests.go_live_fixtures import create_admin_tenant_with_user


def test_score_band_rules():
    assert score_band(overdue_pct=None, avg_days_outstanding=None) == "NO_OPEN_AR"
    assert score_band(overdue_pct=2, avg_days_outstanding=30) == "STRONG"
    assert score_band(overdue_pct=15, avg_days_outstanding=60) == "OK"
    assert score_band(overdue_pct=35, avg_days_outstanding=90) == "AT_RISK"
    assert score_band(overdue_pct=55, avg_days_outstanding=120) == "OVERDUE_HEAVY"


@pytest.mark.asyncio
async def test_buyer_ar_scorecard_overdue_math_and_excludes_name_only(db_session_integration):
    db = db_session_integration
    tenant, _, _ = await create_admin_tenant_with_user(db)
    slug = uuid.uuid4().hex[:6]
    today = date.today()
    buyer = Customer(
        tenant_id=tenant.id,
        customer_code=f"B{slug}"[:16],
        name=f"Buyer {slug}",
        credit_limit=Decimal("1000.0000"),
        payment_terms="Net 30",
    )
    db.add(buyer)
    await db.flush()

    # Linked open + overdue
    db.add(
        OutstandingBill(
            tenant_id=tenant.id,
            bill_no=f"AR-OV-{slug}",
            party_name=buyer.name,
            customer_id=buyer.id,
            bill_type="RECEIVABLE",
            bill_date=today - timedelta(days=40),
            due_date=today - timedelta(days=10),
            amount=Decimal("200.0000"),
            paid_amount=Decimal("50.0000"),
            currency="BDT",
            status="OPEN",
        )
    )
    # Linked current (not overdue)
    db.add(
        OutstandingBill(
            tenant_id=tenant.id,
            bill_no=f"AR-OK-{slug}",
            party_name=buyer.name,
            customer_id=buyer.id,
            bill_type="RECEIVABLE",
            bill_date=today - timedelta(days=5),
            due_date=today + timedelta(days=25),
            amount=Decimal("100.0000"),
            paid_amount=Decimal("0"),
            currency="BDT",
            status="OPEN",
        )
    )
    # Name-only (must be excluded)
    db.add(
        OutstandingBill(
            tenant_id=tenant.id,
            bill_no=f"AR-NM-{slug}",
            party_name=buyer.name,
            customer_id=None,
            bill_type="RECEIVABLE",
            bill_date=today - timedelta(days=20),
            due_date=today - timedelta(days=1),
            amount=Decimal("999.0000"),
            paid_amount=Decimal("0"),
            currency="BDT",
            status="OPEN",
        )
    )
    # Paid (closed) excluded
    db.add(
        OutstandingBill(
            tenant_id=tenant.id,
            bill_no=f"AR-PD-{slug}",
            party_name=buyer.name,
            customer_id=buyer.id,
            bill_type="RECEIVABLE",
            bill_date=today - timedelta(days=60),
            due_date=today - timedelta(days=30),
            amount=Decimal("50.0000"),
            paid_amount=Decimal("50.0000"),
            currency="BDT",
            status="PAID",
        )
    )
    await db.commit()

    payload = await build_buyer_ar_scorecard(db, tenant, as_of=today)
    assert payload["classic_dso"] is False
    assert payload["metric_kind"] == "ar_overdue_scorecard"
    rows = payload["rows"]
    assert len(rows) == 1
    row = rows[0]
    assert row["customer_id"] == buyer.id
    assert row["open_ar"] == "250.0000"  # 150 + 100
    assert row["overdue_ar"] == "150.0000"
    assert row["open_bill_count"] == 2
    assert row["overdue_bill_count"] == 1
    assert row["overdue_pct"] == 60.0
    assert row["credit_utilisation_pct"] == 25.0
    assert row["score_band"] == "OVERDUE_HEAVY"
    assert row["payment_terms"] == "Net 30"


@pytest.mark.asyncio
async def test_buyer_ar_scorecard_cross_tenant_empty(db_session_integration):
    db = db_session_integration
    tenant_a, _, _ = await create_admin_tenant_with_user(db)
    tenant_b, _, _ = await create_admin_tenant_with_user(db)
    slug = uuid.uuid4().hex[:6]
    today = date.today()
    buyer = Customer(
        tenant_id=tenant_a.id,
        customer_code=f"X{slug}"[:16],
        name=f"XBuyer {slug}",
    )
    db.add(buyer)
    await db.flush()
    db.add(
        OutstandingBill(
            tenant_id=tenant_a.id,
            bill_no=f"AR-X-{slug}",
            party_name=buyer.name,
            customer_id=buyer.id,
            bill_type="RECEIVABLE",
            bill_date=today - timedelta(days=10),
            due_date=today - timedelta(days=1),
            amount=Decimal("80.0000"),
            paid_amount=Decimal("0"),
            currency="BDT",
            status="OPEN",
        )
    )
    await db.commit()

    other = await build_buyer_ar_scorecard(db, tenant_b, as_of=today)
    assert other["rows"] == []


def test_buyer_ar_scorecard_flag_strict_and_not_default_on():
    from app.common import tenant_feature_keys as fk

    for flags in (None, {}, {fk.BUYER_AR_SCORECARD_V1: "true"}, {fk.BUYER_AR_SCORECARD_V1: 1}):
        assert fk.is_buyer_ar_scorecard_v1_enabled(flags) is False
    assert fk.is_buyer_ar_scorecard_v1_enabled({fk.BUYER_AR_SCORECARD_V1: True}) is True
    assert fk.BUYER_AR_SCORECARD_V1 not in fk.DEFAULT_ON_FEATURE_FLAGS


@pytest.mark.asyncio
async def test_buyer_ar_scorecard_mis_report_explicit_false_403(db_session_integration):
    """Admin role soft-bypasses; use a non-admin role with explicit mis_report.view=false."""
    from tests.merch_fixtures import _create_role_for_tenant

    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {**(tenant.feature_flags or {}), "buyer_ar_scorecard_v1": True}
    analyst = await _create_role_for_tenant(
        db,
        tenant_id=tenant.id,
        name="analyst",
        display_name="Analyst",
        permissions={"finance.access": True, "finance.mis_report.view": False},
    )
    user.role_id = analyst.id
    await db.flush()
    token = create_access_token(
        user.id, tenant_id=tenant.id, session_version=user.auth_session_version
    )

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            res = await client.get(
                "/api/v1/finance/buyer-ar-scorecard",
                headers={
                    "Authorization": f"Bearer {token}",
                    "X-Tenant-Id": str(tenant.id),
                },
            )
        assert res.status_code == 403
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_buyer_ar_scorecard_http_flag_off_404(db_session_integration):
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
                "/api/v1/finance/buyer-ar-scorecard",
                headers={
                    "Authorization": f"Bearer {token}",
                    "X-Tenant-Id": str(tenant.id),
                },
            )
        assert res.status_code == 404
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.asyncio
async def test_buyer_ar_scorecard_http_flag_on(db_session_integration):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {**(tenant.feature_flags or {}), "buyer_ar_scorecard_v1": True}
    await db.flush()
    slug = uuid.uuid4().hex[:6]
    today = date.today()
    buyer = Customer(
        tenant_id=tenant.id,
        customer_code=f"H{slug}"[:16],
        name=f"HttpBuyer {slug}",
    )
    db.add(buyer)
    await db.flush()
    db.add(
        OutstandingBill(
            tenant_id=tenant.id,
            bill_no=f"AR-H-{slug}",
            party_name=buyer.name,
            customer_id=buyer.id,
            bill_type="RECEIVABLE",
            bill_date=today - timedelta(days=8),
            due_date=today + timedelta(days=5),
            amount=Decimal("40.0000"),
            paid_amount=Decimal("0"),
            currency="BDT",
            status="OPEN",
        )
    )
    await db.commit()

    token = create_access_token(
        user.id, tenant_id=tenant.id, session_version=user.auth_session_version
    )

    async def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            res = await client.get(
                "/api/v1/finance/buyer-ar-scorecard",
                headers={
                    "Authorization": f"Bearer {token}",
                    "X-Tenant-Id": str(tenant.id),
                },
            )
        assert res.status_code == 200
        body = res.json()
        assert body["classic_dso"] is False
        assert any(r["customer_id"] == buyer.id for r in body["rows"])
    finally:
        app.dependency_overrides.pop(get_db, None)

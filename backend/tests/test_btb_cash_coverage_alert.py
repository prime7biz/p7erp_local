"""P1-2: BTB maturity vs cash coverage alert (reuses the MFG cash-requirement forecast, flag OFF by default)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.common import tenant_feature_keys as fk
from app.common.business_date import today_local
from app.models.commercial import BtbLc
from app.modules.merch.alert_rules import (
    DEFAULT_DEFINITIONS,
    RULE_REGISTRY,
    rule_btb_maturity_cash_shortfall,
)
from tests.go_live_fixtures import create_admin_tenant_with_user

ALL_ON = {
    "btb_cash_coverage_v1": True,
    "manufacturing_intelligence_v1": True,
    "mfg_financial_readiness_v1": True,
}


def test_btb_cash_coverage_flag_strict_and_registered():
    assert fk.BTB_CASH_COVERAGE_V1 not in fk.DEFAULT_ON_FEATURE_FLAGS
    for flags in (None, {}, {fk.BTB_CASH_COVERAGE_V1: False}, {fk.BTB_CASH_COVERAGE_V1: "true"}):
        assert fk.is_btb_cash_coverage_v1_enabled(flags) is False
    assert fk.is_btb_cash_coverage_v1_enabled({fk.BTB_CASH_COVERAGE_V1: True}) is True
    assert "btb_maturity_cash_shortfall" in RULE_REGISTRY
    assert "btb_maturity_cash_shortfall" in {d["rule_key"] for d in DEFAULT_DEFINITIONS}


def _fake_payload(*, below_zero: bool, rows: list[dict], forecast_complete: bool = True) -> dict:
    return {
        "weeks": [{"week_index": 0, "below_zero": below_zero}, {"week_index": 1, "below_zero": False}],
        "rows": rows,
        "forecast_complete": forecast_complete,
    }


def _btb_row(**over) -> dict:
    base = {
        "direction": "OUT",
        "category": "BTB_MATURITY",
        "source_type": "btb_lc",
        "source_id": 11,
        "reference": "BTB-11",
        "due_date": None,
        "confidence": "CONTRACTUAL",
        "amount": "1000.0000",
        "week_index": 0,
    }
    base.update(over)
    return base


@pytest.mark.asyncio
async def test_btb_cash_coverage_flags_off_returns_nothing(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, _, _ = await create_admin_tenant_with_user(db)
    called = []

    async def _fake(*a, **k):
        called.append(1)
        return _fake_payload(below_zero=True, rows=[_btb_row()])

    monkeypatch.setattr("app.modules.mfg_intelligence.cash_requirement_service.build_cash_requirement", _fake)
    for flags in (
        {},
        {"btb_cash_coverage_v1": True},
        {"btb_cash_coverage_v1": True, "manufacturing_intelligence_v1": True},
        {**ALL_ON, "btb_cash_coverage_v1": "true"},
        {"manufacturing_intelligence_v1": True, "mfg_financial_readiness_v1": True},
    ):
        tenant.feature_flags = {**(tenant.feature_flags or {}), **flags}
        for key in ("btb_cash_coverage_v1", "manufacturing_intelligence_v1", "mfg_financial_readiness_v1"):
            if key not in flags:
                tenant.feature_flags.pop(key, None)
        await db.flush()
        assert await rule_btb_maturity_cash_shortfall(db, tenant.id, None) == []
    assert called == []


@pytest.mark.asyncio
async def test_btb_cash_coverage_shortfall_alert_no_cash_amounts(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, _, _ = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {**(tenant.feature_flags or {}), **ALL_ON}
    db.add(BtbLc(tenant_id=tenant.id, reference="BTB-FAKE-GATE", status="OPEN", currency="BDT", amount=1.0))
    await db.flush()

    rows = [
        _btb_row(),
        _btb_row(source_id=12, reference="BTB-12 T1", source_type="btb_maturity_tranche", confidence="ESTIMATED"),
        _btb_row(source_id=13, week_index=1),  # week not below zero
        _btb_row(source_id=14, amount=None),  # FX unknown
        _btb_row(source_id=15, week_index=None),  # undated
        _btb_row(source_id=16, category="AP_BILL"),  # not BTB
        _btb_row(source_id=17, direction="IN"),  # inflow
    ]

    async def _fake(db_, tenant_, **k):
        assert tenant_.id == tenant.id
        return _fake_payload(below_zero=True, rows=rows)

    monkeypatch.setattr("app.modules.mfg_intelligence.cash_requirement_service.build_cash_requirement", _fake)
    hits = await rule_btb_maturity_cash_shortfall(db, tenant.id, None)
    keys = {h["natural_key"] for h in hits}
    assert keys == {
        "btb_maturity_cash_shortfall:btb_lc:11",
        "btb_maturity_cash_shortfall:btb_maturity_tranche:12",
    }
    by_key = {h["natural_key"]: h for h in hits}
    assert by_key["btb_maturity_cash_shortfall:btb_lc:11"]["severity"] == "high"
    assert by_key["btb_maturity_cash_shortfall:btb_maturity_tranche:12"]["severity"] == "medium"
    assert by_key["btb_maturity_cash_shortfall:btb_lc:11"]["entity_id"] == 11
    for h in hits:
        facts = h["evidence_json"]["facts"]
        assert "amount" not in facts and "closing" not in facts and "opening" not in facts
        assert "1000" not in h["description"] and "1000" not in h["reason_text"]


@pytest.mark.asyncio
async def test_btb_cash_coverage_requires_mfg_intelligence_flag(db_session_integration, monkeypatch):
    """QA gap: financial readiness on but Manufacturing Intelligence off must stay closed."""
    db = db_session_integration
    tenant, _, _ = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {
        **(tenant.feature_flags or {}),
        "btb_cash_coverage_v1": True,
        "mfg_financial_readiness_v1": True,
        "manufacturing_intelligence_v1": False,
    }
    db.add(BtbLc(tenant_id=tenant.id, reference="BTB-MI-OFF", status="OPEN", currency="BDT", amount=1.0))
    await db.flush()
    called = []

    async def _fake(*a, **k):
        called.append(1)
        return _fake_payload(below_zero=True, rows=[_btb_row()])

    monkeypatch.setattr("app.modules.mfg_intelligence.cash_requirement_service.build_cash_requirement", _fake)
    assert await rule_btb_maturity_cash_shortfall(db, tenant.id, None) == []
    assert called == []


@pytest.mark.asyncio
async def test_btb_cash_coverage_no_alert_when_cash_covers(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, _, _ = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {**(tenant.feature_flags or {}), **ALL_ON}
    await db.flush()

    async def _fake(*a, **k):
        return _fake_payload(below_zero=False, rows=[_btb_row()])

    monkeypatch.setattr("app.modules.mfg_intelligence.cash_requirement_service.build_cash_requirement", _fake)
    assert await rule_btb_maturity_cash_shortfall(db, tenant.id, None) == []


@pytest.mark.asyncio
async def test_btb_cash_coverage_cross_tenant_and_failure_closed(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant_a, _, _ = await create_admin_tenant_with_user(db)
    tenant_b, _, _ = await create_admin_tenant_with_user(db)
    tenant_a.feature_flags = {**(tenant_a.feature_flags or {}), **ALL_ON}
    db.add(BtbLc(tenant_id=tenant_a.id, reference="BTB-A-GATE", status="OPEN", currency="BDT", amount=1.0))
    await db.flush()

    async def _fake(db_, tenant_, **k):
        if tenant_.id != tenant_a.id:
            raise AssertionError("tenant B must not be forecast")
        return _fake_payload(below_zero=True, rows=[_btb_row()])

    monkeypatch.setattr("app.modules.mfg_intelligence.cash_requirement_service.build_cash_requirement", _fake)
    assert len(await rule_btb_maturity_cash_shortfall(db, tenant_a.id, None)) == 1
    assert await rule_btb_maturity_cash_shortfall(db, tenant_b.id, None) == []

    async def _boom(*a, **k):
        raise RuntimeError("forecast failed")

    monkeypatch.setattr("app.modules.mfg_intelligence.cash_requirement_service.build_cash_requirement", _boom)
    assert await rule_btb_maturity_cash_shortfall(db, tenant_a.id, None) == []


@pytest.mark.asyncio
async def test_btb_cash_coverage_skips_forecast_without_candidate_btb(db_session_integration, monkeypatch):
    """Security MEDIUM fix: no open BTB LC -> the full forecast must not run."""
    db = db_session_integration
    tenant, _, _ = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {**(tenant.feature_flags or {}), **ALL_ON}
    db.add(BtbLc(tenant_id=tenant.id, reference="BTB-DRAFT-ONLY", status="DRAFT", currency="BDT", amount=1.0))
    await db.flush()
    called = []

    async def _fake(*a, **k):
        called.append(1)
        return _fake_payload(below_zero=True, rows=[_btb_row()])

    monkeypatch.setattr("app.modules.mfg_intelligence.cash_requirement_service.build_cash_requirement", _fake)
    assert await rule_btb_maturity_cash_shortfall(db, tenant.id, None) == []
    assert called == []


@pytest.mark.asyncio
async def test_btb_cash_coverage_bad_horizon_config_does_not_crash(db_session_integration, monkeypatch):
    """Security LOW fix: non-integer / bool horizon_days falls back to the default instead of raising."""
    db = db_session_integration
    tenant, _, _ = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {**(tenant.feature_flags or {}), **ALL_ON}
    db.add(BtbLc(tenant_id=tenant.id, reference="BTB-HZ", status="OPEN", currency="BDT", amount=1.0))
    await db.flush()
    seen = []

    async def _fake(db_, tenant_, *, horizon_days, **k):
        seen.append(horizon_days)
        return _fake_payload(below_zero=False, rows=[])

    monkeypatch.setattr("app.modules.mfg_intelligence.cash_requirement_service.build_cash_requirement", _fake)
    for bad in ("abc", True, None, [1]):
        assert await rule_btb_maturity_cash_shortfall(db, tenant.id, {"horizon_days": bad}) == []
    assert seen == [60, 60, 60, 60]


@pytest.mark.asyncio
async def test_btb_cash_coverage_failure_keeps_outer_scan_work(db_session_integration, monkeypatch):
    """QA defect fix: a failed forecast must roll back only its savepoint, not the alert scan's outer work."""
    from sqlalchemy import select

    db = db_session_integration
    tenant, _, _ = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {**(tenant.feature_flags or {}), **ALL_ON}
    await db.flush()
    outer = BtbLc(tenant_id=tenant.id, reference="BTB-OUTER-KEEP", status="OPEN", currency="BDT", amount=1.0)
    db.add(outer)
    await db.flush()

    async def _boom(*a, **k):
        raise RuntimeError("forecast failed")

    monkeypatch.setattr("app.modules.mfg_intelligence.cash_requirement_service.build_cash_requirement", _boom)
    assert await rule_btb_maturity_cash_shortfall(db, tenant.id, None) == []

    still = (
        await db.execute(select(BtbLc.id).where(BtbLc.tenant_id == tenant.id, BtbLc.reference == "BTB-OUTER-KEEP"))
    ).scalar_one_or_none()
    assert still == outer.id


@pytest.mark.asyncio
async def test_btb_cash_coverage_real_forecast_and_other_tenant_isolated(db_session_integration):
    """Real cash-requirement run: a BTB LC due soon with no cash on hand is flagged; another tenant is not."""
    db = db_session_integration
    tenant_a, _, _ = await create_admin_tenant_with_user(db)
    tenant_b, _, _ = await create_admin_tenant_with_user(db)
    tenant_a.feature_flags = {**(tenant_a.feature_flags or {}), **ALL_ON}
    tenant_b.feature_flags = {**(tenant_b.feature_flags or {}), **ALL_ON}
    today = today_local(tenant_a)
    lc = BtbLc(
        tenant_id=tenant_a.id,
        reference="BTB-COVER-A",
        status="OPEN",
        lc_date=today - timedelta(days=20),
        maturity_date=today + timedelta(days=10),
        amount=5000.0,
        maturity_amount=5000.0,
        currency="BDT",
    )
    db.add(lc)
    await db.commit()

    hits = await rule_btb_maturity_cash_shortfall(db, tenant_a.id, {"horizon_days": 60})
    assert [h["natural_key"] for h in hits] == [f"btb_maturity_cash_shortfall:btb_lc:{lc.id}"]
    # Re-scan keeps the same natural key (engine upserts, no second shape).
    again = await rule_btb_maturity_cash_shortfall(db, tenant_a.id, {"horizon_days": 60})
    assert [h["natural_key"] for h in again] == [h["natural_key"] for h in hits]
    # Tenant B has no BTB LC: other tenant's maturity never appears.
    assert await rule_btb_maturity_cash_shortfall(db, tenant_b.id, {"horizon_days": 60}) == []

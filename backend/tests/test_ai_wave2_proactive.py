"""Wave 2: MSC/PI alert rules + governed AI scan digest (confirm-first)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models.commercial import MasterContract, ProformaInvoice
from app.models.ai_agents import AiAgentDecision
from app.modules.merch.alert_rules import (
    DEFAULT_DEFINITIONS,
    RULE_REGISTRY,
    TRADE_RULE_KEYS,
    rule_master_contract_expiry_soon,
    rule_proforma_invoice_pending_too_long,
)
from app.modules.governed_ai.scan_service import scan_tenant
from tests.go_live_fixtures import create_admin_tenant_with_user


def test_wave2_rules_registered():
    assert "master_contract_expiry_soon" in RULE_REGISTRY
    assert "proforma_invoice_pending_too_long" in RULE_REGISTRY
    assert "master_contract_expiry_soon" in TRADE_RULE_KEYS
    keys = {d["rule_key"] for d in DEFAULT_DEFINITIONS}
    assert "master_contract_expiry_soon" in keys
    assert "proforma_invoice_pending_too_long" in keys


@pytest.mark.asyncio
async def test_master_contract_expiry_and_pi_pending_rules(db_session_integration):
    db = db_session_integration
    tenant, _, _ = await create_admin_tenant_with_user(db)
    today = date.today()

    msc = MasterContract(
        tenant_id=tenant.id,
        reference="MSC-W2-1",
        contract_type="EXPORT_LC",
        status="ACTIVE",
        amount=Decimal("1000"),
        currency="USD",
        expiry_date=today + timedelta(days=5),
    )
    db.add(msc)
    pi = ProformaInvoice(
        tenant_id=tenant.id,
        reference="PI-W2-1",
        status="DRAFT",
        direction="EXPORT",
        amount=Decimal("500"),
        currency="USD",
        invoice_date=today - timedelta(days=10),
    )
    db.add(pi)
    await db.commit()

    msc_hits = await rule_master_contract_expiry_soon(db, tenant.id, {"master_contract_expiry_days": 14})
    assert any(h["entity_id"] == msc.id for h in msc_hits)

    pi_hits = await rule_proforma_invoice_pending_too_long(db, tenant.id, {"pi_pending_days": 7})
    assert any(h["entity_id"] == pi.id for h in pi_hits)

    other, _, _ = await create_admin_tenant_with_user(db)
    assert await rule_master_contract_expiry_soon(db, other.id, {"master_contract_expiry_days": 14}) == []
    assert await rule_proforma_invoice_pending_too_long(db, other.id, {"pi_pending_days": 7}) == []


@pytest.mark.asyncio
async def test_governed_scan_skips_when_flag_off(db_session_integration):
    db = db_session_integration
    tenant, _, _ = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {**(tenant.feature_flags or {}), "ai_exception_agents_enabled": False}
    await db.flush()

    out = await scan_tenant(db, tenant)
    assert out["skipped"] is True
    assert out["reason"] == "flag_off"

    decisions = (
        await db.execute(select(AiAgentDecision).where(AiAgentDecision.tenant_id == tenant.id))
    ).scalars().all()
    assert decisions == []


@pytest.mark.asyncio
async def test_governed_scan_digest_idempotent(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    # Keep default-on agents flag; stub detectors so the scan always sees one finding.
    async def _fake_detectors(db, tenant_id):
        return [
            {
                "agent": "tna_delay",
                "agent_label": "TNA delay",
                "key": "tna_delay:test:1",
                "severity": "high",
                "title": "Test overdue TNA",
                "detail": "stub",
                "recommended_action": "Review",
                "href": "/app/merchandising/alerts",
                "order_id": None,
                "assignee_user_id": None,
            }
        ]

    monkeypatch.setattr(
        "app.modules.governed_ai.scan_service.run_detectors_for_scan",
        _fake_detectors,
    )

    first = await scan_tenant(db, tenant)
    await db.commit()
    assert first["skipped"] is False
    assert first["open_count"] == 1
    assert first["digest_sent"] is True

    second = await scan_tenant(db, tenant)
    await db.commit()
    assert second["digest_sent"] is False

    digests = (
        await db.execute(
            select(AiAgentDecision).where(
                AiAgentDecision.tenant_id == tenant.id,
                AiAgentDecision.exception_key.like("scan_digest:%"),
            )
        )
    ).scalars().all()
    assert len(digests) == 1

"""P2-3: nightly supplier/buyer scorecard digest (flag OFF, confirm-first notify)."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.common import tenant_feature_keys as fk
from app.common.celery_app import celery_app
from app.models.ai_agents import AiAgentDecision
from app.modules.ai_tool.scorecard_roll_service import (
    build_digest_body,
    roll_tenant,
    summarize_buyer_payload,
    summarize_vendor_rows,
)
from tests.go_live_fixtures import create_admin_tenant_with_user


def test_ai_scorecard_nightly_flag_strict_and_not_default_on():
    assert fk.AI_SCORECARD_NIGHTLY_V1 not in fk.DEFAULT_ON_FEATURE_FLAGS
    for flags in (None, {}, {fk.AI_SCORECARD_NIGHTLY_V1: False}, {fk.AI_SCORECARD_NIGHTLY_V1: "true"}):
        assert fk.is_ai_scorecard_nightly_v1_enabled(flags) is False
    assert fk.is_ai_scorecard_nightly_v1_enabled({fk.AI_SCORECARD_NIGHTLY_V1: True}) is True


def test_ai_scorecard_roll_task_registered():
    assert "ai.scorecard_roll_daily" in celery_app.tasks
    assert celery_app.conf.beat_schedule.get("ai-scorecard-roll-daily", {}).get("task") == "ai.scorecard_roll_daily"


def test_p19_scorecard_agent_tools_registered():
    from app.modules.ai_tool.agent import catalog

    assert "get_vendor_scorecard" in catalog.AGENT_TOOLS
    assert catalog.AGENT_TOOLS["get_vendor_scorecard"].gate == catalog.GATE_INVENTORY
    assert "get_buyer_ar_scorecard" in catalog.AGENT_TOOLS
    assert catalog.AGENT_TOOLS["get_buyer_ar_scorecard"].gate == catalog.GATE_FINANCE


def test_summarize_vendor_and_buyer_pure():
    vendor = summarize_vendor_rows(
        [
            {
                "vendor_id": 1,
                "vendor_name": "A",
                "score_band": "AT_RISK",
                "rejection_rate_pct": 12.0,
                "otd_rate_pct": 40.0,
                "otd_late_count": 3,
                "alert": True,
            },
            {
                "vendor_id": 2,
                "vendor_name": "B",
                "score_band": "OK",
                "rejection_rate_pct": 1.0,
                "otd_rate_pct": 95.0,
                "otd_late_count": 0,
                "alert": False,
            },
        ]
    )
    assert vendor["vendor_count"] == 2
    assert vendor["at_risk_count"] == 1
    assert vendor["qc_alert_count"] == 1
    assert vendor["otd_late_po_count"] == 3
    assert vendor["top_vendors"][0]["vendor_id"] == 1

    buyer_off = summarize_buyer_payload(None)
    assert buyer_off["enabled"] is False
    assert buyer_off["critical_count"] == 0

    buyer_on = summarize_buyer_payload(
        {
            "rows": [
                {"customer_id": 9, "customer_name": "X", "score_band": "CRITICAL", "overdue_pct": 80},
                {"customer_id": 8, "customer_name": "Y", "score_band": "WATCH", "overdue_pct": 20},
            ]
        }
    )
    assert buyer_on["enabled"] is True
    assert buyer_on["critical_count"] == 1
    assert buyer_on["watch_count"] == 1

    body = build_digest_body(vendor=vendor, buyer=buyer_on)
    assert "at risk" in body.lower()
    assert "critical" in body.lower()


@pytest.mark.asyncio
async def test_agent_scorecard_tools_handlers(db_session_integration, monkeypatch):
    from app.modules.ai_tool.agent.catalog import AGENT_TOOLS, AgentContext

    db = db_session_integration
    tenant, user, _ = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {**(tenant.feature_flags or {}), "buyer_ar_scorecard_v1": True}
    await db.flush()
    ctx = AgentContext(
        db=db,
        tenant=tenant,
        user=user,
        session_id=1,
        message_id=None,
        request_id="test-scorecard",
    )

    async def _fake_vendor(db, tenant_id, *, days=90):
        return [
            {
                "vendor_id": 1,
                "vendor_name": "Vendor A",
                "score_band": "AT_RISK",
                "rejection_rate_pct": 10.0,
                "otd_rate_pct": 55.0,
                "otd_late_count": 1,
                "alert": True,
            }
        ]

    async def _fake_buyer(db, tenant, *, as_of=None, limit=50):
        return {
            "rows": [
                {"customer_id": 1, "customer_name": "Buyer A", "score_band": "CRITICAL", "overdue_pct": 90},
            ]
        }

    monkeypatch.setattr("app.modules.inventory.grn_qc_service.vendor_scorecard", _fake_vendor)
    monkeypatch.setattr(
        "app.modules.finance.buyer_ar_scorecard_service.build_buyer_ar_scorecard",
        _fake_buyer,
    )

    vendor_out = await AGENT_TOOLS["get_vendor_scorecard"].handler(ctx, {"days": 90})
    assert "at risk" in vendor_out["summary"].lower()
    assert vendor_out["data"]["at_risk_count"] == 1

    buyer_out = await AGENT_TOOLS["get_buyer_ar_scorecard"].handler(ctx, {})
    assert "critical" in buyer_out["summary"].lower()
    assert buyer_out["data"]["critical_count"] == 1

    tenant.feature_flags = {**(tenant.feature_flags or {}), "buyer_ar_scorecard_v1": False}
    await db.flush()
    off = await AGENT_TOOLS["get_buyer_ar_scorecard"].handler(ctx, {})
    assert off["data"]["enabled"] is False


@pytest.mark.asyncio
async def test_scorecard_roll_skips_when_flag_off(db_session_integration):
    db = db_session_integration
    tenant, _, _ = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {**(tenant.feature_flags or {}), "ai_scorecard_nightly_v1": False}
    await db.flush()

    out = await roll_tenant(db, tenant)
    assert out["skipped"] is True
    assert out["reason"] == "flag_off"
    decisions = (
        await db.execute(select(AiAgentDecision).where(AiAgentDecision.tenant_id == tenant.id))
    ).scalars().all()
    assert decisions == []


@pytest.mark.asyncio
async def test_scorecard_roll_digest_idempotent(db_session_integration, monkeypatch):
    db = db_session_integration
    tenant, _, _ = await create_admin_tenant_with_user(db)
    tenant.feature_flags = {
        **(tenant.feature_flags or {}),
        "ai_scorecard_nightly_v1": True,
        "buyer_ar_scorecard_v1": False,
    }
    await db.flush()

    async def _fake_vendor(db, tenant_id, *, days=90):
        return [
            {
                "vendor_id": 1,
                "vendor_name": "Risky Co",
                "score_band": "AT_RISK",
                "rejection_rate_pct": 15.0,
                "otd_rate_pct": 50.0,
                "otd_late_count": 2,
                "alert": True,
            }
        ]

    monkeypatch.setattr(
        "app.modules.inventory.grn_qc_service.vendor_scorecard",
        _fake_vendor,
    )

    first = await roll_tenant(db, tenant)
    await db.commit()
    assert first["skipped"] is False
    assert first["digest_sent"] is True
    assert first["needs_attention"] >= 1
    assert first["buyer"]["enabled"] is False

    second = await roll_tenant(db, tenant)
    await db.commit()
    assert second["digest_sent"] is False

    digests = (
        await db.execute(
            select(AiAgentDecision).where(
                AiAgentDecision.tenant_id == tenant.id,
                AiAgentDecision.exception_key.like("scorecard_roll:%"),
            )
        )
    ).scalars().all()
    assert len(digests) == 1
    assert digests[0].agent == "score_roll"
    assert digests[0].recommendation_json is not None
    assert digests[0].recommendation_json.get("vendor", {}).get("at_risk_count") == 1
    assert digests[0].recommendation_json.get("buyer", {}).get("enabled") is False

"""P1-9 chat tool for P1-5 start readiness (material shortage vs line start).

Services are faked so no database is needed. Covered: flag off, planning-permission blocked,
flag on with at-risk summary, days clamp, and the inventory gate registration.
"""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.modules.ai_tool.agent import catalog
from app.modules.ai_tool.agent.catalog import AgentContext

FLAG = "start_readiness_alerts_enabled"


def _ctx(flags: dict) -> AgentContext:
    tenant = SimpleNamespace(id=1, feature_flags=flags)
    return AgentContext(
        db=None,  # type: ignore[arg-type]
        tenant=tenant,  # type: ignore[arg-type]
        user=SimpleNamespace(id=7),  # type: ignore[arg-type]
        session_id=0,
        message_id=None,
        request_id="test",
    )


def test_start_readiness_tool_is_registered_on_the_inventory_gate():
    assert catalog.AGENT_TOOLS["get_start_readiness"].gate is catalog.GATE_INVENTORY


@pytest.mark.asyncio
async def test_start_readiness_is_off_without_its_flag():
    out = await catalog._start_readiness(_ctx({}), {})
    assert out["data"] == {"enabled": False}
    assert "start_readiness_alerts_enabled" in out["summary"]


@pytest.mark.asyncio
async def test_start_readiness_is_blocked_without_production_planning_read(monkeypatch):
    from app.common import permissions
    from app.modules.inventory import start_readiness_service as svc

    async def denied(*args, **kwargs):
        raise HTTPException(status_code=403, detail="no")

    async def must_not_run(*args, **kwargs):
        raise AssertionError("assessment must not run without planning read")

    monkeypatch.setattr(permissions, "assert_soft_permission_allowed", denied)
    monkeypatch.setattr(svc, "assess_start_readiness", must_not_run)

    out = await catalog._start_readiness(_ctx({FLAG: True}), {})
    assert out["blocked"] is True
    assert out["data"] == {}


@pytest.mark.asyncio
async def test_start_readiness_lists_at_risk_lines_when_flag_on(monkeypatch):
    from app.common import permissions
    from app.common import business_date
    from app.modules.inventory import start_readiness_service as svc

    async def allowed(*args, **kwargs):
        return None

    async def today(db, tenant_id):
        return date(2027, 1, 10)

    async def fake_assess(db, tenant_id, *, window_days, today):
        assert tenant_id == 1 and window_days == 14 and today == date(2027, 1, 10)
        return [
            SimpleNamespace(
                config_id=1,
                line_code="L1",
                line_name="Line 1",
                order_id=9,
                order_code="ORD-9",
                start_date=date(2027, 1, 12),
                days_to_start=2,
                status="AT_RISK",
                reason=None,
                short_items=[
                    SimpleNamespace(
                        item_id=3,
                        item_code="FAB-1",
                        item_name="Fabric",
                        required="100",
                        available="40",
                        shortfall="60",
                        po_before_start=False,
                        po_refs_before_start=[],
                        earliest_po_after_start=date(2027, 1, 20),
                    )
                ],
            ),
            SimpleNamespace(
                config_id=2,
                line_code="L2",
                line_name="Line 2",
                order_id=10,
                order_code="ORD-10",
                start_date=date(2027, 1, 15),
                days_to_start=5,
                status="READY",
                reason=None,
                short_items=[],
            ),
        ]

    monkeypatch.setattr(permissions, "assert_soft_permission_allowed", allowed)
    monkeypatch.setattr(business_date, "tenant_today", today)
    monkeypatch.setattr(svc, "assess_start_readiness", fake_assess)

    out = await catalog._start_readiness(_ctx({FLAG: True}), {})
    assert out["data"]["enabled"] is True
    assert out["data"]["at_risk_count"] == 1
    assert out["data"]["ready_count"] == 1
    row = out["data"]["at_risk"][0]
    assert row["line_code"] == "L1"
    assert row["short_items"][0]["item_code"] == "FAB-1"
    assert row["short_items"][0]["shortfall"] == "60"
    assert "L1/ORD-9" in out["summary"]


@pytest.mark.asyncio
async def test_start_readiness_clamps_days(monkeypatch):
    from app.common import permissions
    from app.common import business_date
    from app.modules.inventory import start_readiness_service as svc

    seen: list[int] = []

    async def allowed(*args, **kwargs):
        return None

    async def today(db, tenant_id):
        return date(2027, 1, 10)

    async def fake_assess(db, tenant_id, *, window_days, today):
        seen.append(window_days)
        return []

    monkeypatch.setattr(permissions, "assert_soft_permission_allowed", allowed)
    monkeypatch.setattr(business_date, "tenant_today", today)
    monkeypatch.setattr(svc, "assess_start_readiness", fake_assess)

    await catalog._start_readiness(_ctx({FLAG: True}), {"days": 999})
    await catalog._start_readiness(_ctx({FLAG: True}), {"days": True})
    await catalog._start_readiness(_ctx({FLAG: True}), {"days": "abc"})
    assert seen == [60, 14, 14]

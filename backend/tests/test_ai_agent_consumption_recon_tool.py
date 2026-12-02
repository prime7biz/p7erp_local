"""P2-9 agent tool get_consumption_reconciliation (quote→BOM→issue, read-only)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.modules.ai_tool.agent import catalog
from app.modules.ai_tool.agent.catalog import AgentContext


def _ctx() -> AgentContext:
    return AgentContext(
        db=None,  # type: ignore[arg-type]
        tenant=SimpleNamespace(id=1, feature_flags={}),  # type: ignore[arg-type]
        user=SimpleNamespace(id=7),  # type: ignore[arg-type]
        session_id=0,
        message_id=None,
        request_id="test",
    )


def test_consumption_recon_tool_is_on_bom_gate():
    assert catalog.AGENT_TOOLS["get_consumption_reconciliation"].gate is catalog.GATE_BOM


@pytest.mark.asyncio
async def test_consumption_recon_rejects_bad_order_id():
    out = await catalog._consumption_reconciliation(_ctx(), {"order_id": "x"})
    assert "whole number" in out["summary"].lower()
    assert out["data"] == {}


@pytest.mark.asyncio
async def test_consumption_recon_not_found(monkeypatch):
    async def fake(*_a, **_k):
        return None

    monkeypatch.setattr(
        "app.modules.merch.routers.consumption_recon._get_consumption_recon_data",
        fake,
    )
    out = await catalog._consumption_reconciliation(_ctx(), {"order_id": 99})
    assert "not found" in out["summary"].lower()


@pytest.mark.asyncio
async def test_consumption_recon_summarises_exceeding_items(monkeypatch):
    async def fake(order_id, tolerance_pct, tenant, db):
        assert order_id == 5 and tolerance_pct == 5.0 and tenant.id == 1
        return SimpleNamespace(
            order=SimpleNamespace(order_code="ORD-5"),
            bom_status="APPROVED",
            summary=SimpleNamespace(
                total_planned=100.0,
                total_actual=120.0,
                overall_variance_pct=20.0,
                items_exceeding_tolerance=1,
            ),
            items=[
                SimpleNamespace(
                    item_code="FAB-1",
                    item_name="Navy knit",
                    planned_qty=100.0,
                    actual_qty=120.0,
                    variance_pct=20.0,
                    material_type="FABRIC",
                ),
                SimpleNamespace(
                    item_code="TRM-1",
                    item_name="Zip",
                    planned_qty=10.0,
                    actual_qty=10.0,
                    variance_pct=0.0,
                    material_type="TRIM",
                ),
            ],
        )

    monkeypatch.setattr(
        "app.modules.merch.routers.consumption_recon._get_consumption_recon_data",
        fake,
    )
    out = await catalog._consumption_reconciliation(_ctx(), {"order_id": 5})
    assert "ORD-5" in out["summary"]
    assert out["data"]["items_exceeding_tolerance"] == 1
    assert out["data"]["top_exceeding"][0]["item_code"] == "FAB-1"
    assert out["citations"]

"""P1-9 chat tool for P2-12 MSC discrepancy (amounts + packing qty/SKU).

Services are faked — no database. Covers: commercial module blocked, bad id, not found, alerts summary.
"""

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


def test_lc_discrepancy_tool_is_registered_on_commercial_gate():
    assert catalog.AGENT_TOOLS["get_lc_discrepancy"].gate is catalog.GATE_COMMERCIAL


@pytest.mark.asyncio
async def test_lc_discrepancy_blocked_without_commercial_module(monkeypatch):
    async def no_access(*_a, **_k):
        return False

    monkeypatch.setattr(catalog, "_commercial_module_allowed", no_access)
    out = await catalog._lc_discrepancy(_ctx(), {"master_contract_id": 1})
    assert out["blocked"] is True
    assert out["data"] == {}


@pytest.mark.asyncio
async def test_lc_discrepancy_rejects_bad_id(monkeypatch):
    async def yes(*_a, **_k):
        return True

    monkeypatch.setattr(catalog, "_commercial_module_allowed", yes)
    out = await catalog._lc_discrepancy(_ctx(), {"master_contract_id": "x"})
    assert "number" in out["summary"].lower()
    assert out["data"] == {}


@pytest.mark.asyncio
async def test_lc_discrepancy_summarises_packing_alerts(monkeypatch):
    async def yes(*_a, **_k):
        return True

    async def fake_build(db, *, tenant_id, master_contract_id):
        assert tenant_id == 1 and master_contract_id == 42
        return {
            "found": True,
            "facts": {"reference": "MSC-1", "packing_list_count": 1, "packing_pcs_total": "100"},
            "alerts": [
                {"severity": "warning", "code": "msc_packing_qty_mismatch", "message": "pcs gap"},
                {"severity": "warning", "code": "msc_packing_extra_sku", "message": "extra sku"},
            ],
        }

    monkeypatch.setattr(catalog, "_commercial_module_allowed", yes)
    monkeypatch.setattr(
        "app.modules.commercial.erp_lc_discrepancy_service.build_master_contract_discrepancy",
        fake_build,
    )
    out = await catalog._lc_discrepancy(_ctx(), {"master_contract_id": 42})
    assert out["data"]["alert_count"] == 2
    assert "msc_packing_qty_mismatch" in out["data"]["alert_codes"]
    assert "MSC-1" in out["summary"]
    assert "2 discrepancy" in out["summary"]


@pytest.mark.asyncio
async def test_lc_discrepancy_not_found(monkeypatch):
    async def yes(*_a, **_k):
        return True

    async def fake_build(db, *, tenant_id, master_contract_id):
        return {"found": False, "alerts": [], "facts": {}}

    monkeypatch.setattr(catalog, "_commercial_module_allowed", yes)
    monkeypatch.setattr(
        "app.modules.commercial.erp_lc_discrepancy_service.build_master_contract_discrepancy",
        fake_build,
    )
    out = await catalog._lc_discrepancy(_ctx(), {"master_contract_id": 99})
    assert "not found" in out["summary"].lower()
    assert out["data"] == {}

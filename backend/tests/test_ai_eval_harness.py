"""Wave 3: offline AI eval harness loads scenarios and all checks pass (stub / no LLM)."""

from __future__ import annotations

import pytest

from tests.ai.eval.harness import load_scenarios, run_all, run_scenario


def test_eval_scenarios_yaml_loads():
    scenarios = load_scenarios()
    assert len(scenarios) >= 5
    ids = {s["id"] for s in scenarios}
    assert "T6_mcp_voucher_simulation" in ids
    assert "T7_automation_block_approve_payroll" in ids
    assert "W3_erp_tool_spec_parity" in ids


@pytest.mark.asyncio
async def test_eval_all_scenarios_pass():
    results = await run_all()
    failed = [r for r in results if not r.ok]
    assert not failed, "; ".join(f"{r.id}: {r.detail}" for r in failed)


@pytest.mark.asyncio
async def test_eval_unknown_kind_fails_closed():
    row = await run_scenario({"id": "x", "title": "bad", "kind": "not_a_real_kind"})
    assert row.ok is False

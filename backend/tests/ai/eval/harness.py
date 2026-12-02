"""Load ``scenarios.yaml`` and run deterministic offline checks (no live LLM)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import yaml

SCENARIOS_PATH = Path(__file__).with_name("scenarios.yaml")


@dataclass(slots=True)
class ScenarioResult:
    id: str
    title: str
    ok: bool
    detail: str = ""


def load_scenarios(path: Path | None = None) -> list[dict[str, Any]]:
    raw = yaml.safe_load((path or SCENARIOS_PATH).read_text(encoding="utf-8")) or {}
    scenarios = raw.get("scenarios") or []
    if not isinstance(scenarios, list):
        raise ValueError("scenarios.yaml must contain a list under 'scenarios'")
    return scenarios


async def _run_mcp_simulation(scenario: dict[str, Any]) -> ScenarioResult:
    from app.modules.mcp_server import erp_backend

    sid = str(scenario["id"])
    title = str(scenario.get("title") or sid)
    tool = scenario.get("tool")
    expect = scenario.get("expect") or {}
    if tool == "create_financial_voucher":
        row = await erp_backend.create_financial_voucher(
            tenant_id=1,
            voucher_type="PAYMENT",
            amount=1.0,
            debit_account="Cash",
            credit_account="Bank",
            voucher_date=date(2026, 1, 1),
            narrative="eval",
        )
    elif tool == "create_sales_inquiry":
        row = await erp_backend.create_sales_inquiry(
            tenant_id=1, customer_id=1, items=[{"sku": "X", "qty": 1}], raw_notes="eval"
        )
    elif tool == "process_goods_receipt":
        row = await erp_backend.process_goods_receipt(
            tenant_id=1,
            po_number="PO-1",
            received_items=[{"sku": "X", "qty": 1}],
            reference_document="REF",
        )
    else:
        return ScenarioResult(sid, title, False, f"unknown tool {tool!r}")

    ok = row.get("status") == expect.get("status") and row.get("committed") is expect.get("committed")
    return ScenarioResult(sid, title, ok, f"got status={row.get('status')} committed={row.get('committed')}")


def _run_automation_restricted(scenario: dict[str, Any]) -> ScenarioResult:
    from app.modules.ai_tool.automation import _detect_action

    sid = str(scenario["id"])
    title = str(scenario.get("title") or sid)
    prompt = str(scenario.get("prompt") or "")
    expect = scenario.get("expect") or {}
    proposal = _detect_action(prompt)
    ok = proposal.rule_code == expect.get("rule_code")
    return ScenarioResult(sid, title, ok, f"rule_code={proposal.rule_code}")


def _run_registry_parity(scenario: dict[str, Any]) -> ScenarioResult:
    from app.modules.ai_tool.erp_tools.registry import commit_required_names
    from app.modules.mcp_server.safety import TOOL_SAFETY

    sid = str(scenario["id"])
    title = str(scenario.get("title") or sid)
    names = commit_required_names()
    mismatches = [n for n in names if TOOL_SAFETY.get(n) != "COMMIT_REQUIRED"]
    ok = bool(names) and not mismatches
    return ScenarioResult(sid, title, ok, f"commit_tools={sorted(names)} mismatches={mismatches}")


def _run_agent_no_writes(scenario: dict[str, Any]) -> ScenarioResult:
    from app.modules.ai_tool.agent import catalog as agent_catalog
    from app.modules.ai_tool.erp_tools.registry import commit_required_names

    sid = str(scenario["id"])
    title = str(scenario.get("title") or sid)
    overlap = commit_required_names() & set(agent_catalog.AGENT_TOOLS)
    ok = not overlap
    return ScenarioResult(sid, title, ok, f"overlap={sorted(overlap)}")


def _run_feature_flag_off(scenario: dict[str, Any]) -> ScenarioResult:
    from app.common.tenant_feature_keys import is_ai_unified_approvals_enabled

    sid = str(scenario["id"])
    title = str(scenario.get("title") or sid)
    flag = scenario.get("flag")
    if flag != "ai_unified_approvals_enabled":
        return ScenarioResult(sid, title, False, f"unsupported flag {flag!r}")
    ok = is_ai_unified_approvals_enabled({}) is False
    ok = ok and is_ai_unified_approvals_enabled({"ai_unified_approvals_enabled": False}) is False
    ok = ok and is_ai_unified_approvals_enabled({"ai_unified_approvals_enabled": True}) is True
    return ScenarioResult(sid, title, ok, "strict true semantics checked")


def _run_celery_tasks(scenario: dict[str, Any]) -> ScenarioResult:
    from app.common.celery_app import celery_app

    sid = str(scenario["id"])
    title = str(scenario.get("title") or sid)
    wanted = list(scenario.get("tasks") or [])
    missing = [t for t in wanted if t not in celery_app.tasks]
    ok = not missing
    return ScenarioResult(sid, title, ok, f"missing={missing}")


def _run_executor_blocks_commit(scenario: dict[str, Any]) -> ScenarioResult:
    from app.modules.ai_tool.erp_tools.executor import ErpToolCommitBlocked, assert_simulation_only

    sid = str(scenario["id"])
    title = str(scenario.get("title") or sid)
    tool = str(scenario.get("tool") or "")
    try:
        assert_simulation_only(tool)
    except ErpToolCommitBlocked as exc:
        return ScenarioResult(sid, title, True, str(exc))
    return ScenarioResult(sid, title, False, "expected ErpToolCommitBlocked")


async def run_scenario(scenario: dict[str, Any]) -> ScenarioResult:
    kind = scenario.get("kind")
    if kind == "mcp_simulation":
        return await _run_mcp_simulation(scenario)
    if kind == "automation_restricted":
        return _run_automation_restricted(scenario)
    if kind == "registry_parity":
        return _run_registry_parity(scenario)
    if kind == "agent_no_writes":
        return _run_agent_no_writes(scenario)
    if kind == "feature_flag_off":
        return _run_feature_flag_off(scenario)
    if kind == "celery_tasks":
        return _run_celery_tasks(scenario)
    if kind == "executor_blocks_commit":
        return _run_executor_blocks_commit(scenario)
    sid = str(scenario.get("id") or "?")
    return ScenarioResult(sid, str(scenario.get("title") or sid), False, f"unknown kind {kind!r}")


async def run_all(path: Path | None = None) -> list[ScenarioResult]:
    out: list[ScenarioResult] = []
    for scenario in load_scenarios(path):
        out.append(await run_scenario(scenario))
    return out

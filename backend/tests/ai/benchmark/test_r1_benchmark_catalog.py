"""Enterprise AI R1-7: benchmark scaffold (no live LLM, no database).

Run:
docker compose exec backend pytest -q tests/ai/benchmark/test_r1_benchmark_catalog.py

Each case in ``fixtures/r1_prompt_cases.json`` is one prompt with the metric (instant answer) or tool the
catalog is expected to offer. See ``README.md`` for how to grow this to 300+ cases.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.config import Settings
from app.modules.ai_tool.agent.catalog import AGENT_TOOLS
from app.modules.ai_tool.agent.tool_selection import CORE_TOOL_NAMES, DOMAIN_PACKS, normalize_domain
from app.modules.ai_tool.semantic.metric_registry import METRIC_REGISTRY, match_metric

CASES_FILE = Path(__file__).parent / "fixtures" / "r1_prompt_cases.json"
CASES = json.loads(CASES_FILE.read_text(encoding="utf-8"))


def test_expand_domain_tools_exists_and_is_core():
    assert "expand_domain_tools" in AGENT_TOOLS
    assert "expand_domain_tools" in CORE_TOOL_NAMES


def test_primary_model_default_is_gemini_flash():
    assert Settings.model_fields["openrouter_model"].default == "google/gemini-3.8-flash"


def test_domain_packs_are_non_empty_and_reference_real_tools():
    assert DOMAIN_PACKS
    for name, tools in DOMAIN_PACKS.items():
        assert tools, name
        missing = sorted(t for t in tools if t not in AGENT_TOOLS)
        assert not missing, f"{name} lists unknown tools: {missing}"
    assert normalize_domain("finance") == "finance"


def test_metric_registry_has_at_least_five_metrics_with_real_tools():
    assert len(METRIC_REGISTRY) >= 5
    ids = [m.metric_id for m in METRIC_REGISTRY]
    assert len(ids) == len(set(ids)), "metric ids must be unique"
    for metric in METRIC_REGISTRY:
        assert metric.aliases, metric.metric_id
        # Metrics that are also agent tools must use the same name (gate cache + audit).
        if metric.tool_name in AGENT_TOOLS:
            assert AGENT_TOOLS[metric.tool_name].gate == metric.gate, metric.metric_id


def test_fixture_file_has_at_least_300_unique_cases():
    assert len(CASES) >= 300
    assert len({c["id"] for c in CASES}) == len(CASES)
    for c in CASES:
        assert c["kind"] in ("metric", "tool")
        assert c["prompt"].strip() and c["expected"].strip()


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_prompt_maps_to_expected_metric_or_tool(case):
    if case["kind"] == "metric":
        metric = match_metric(case["prompt"])
        assert metric is not None, f"no metric matched: {case['prompt']!r}"
        assert metric.metric_id == case["expected"]
    else:
        # The expected tool exists, is offered through a domain pack (or core), and no instant metric steals it.
        assert case["expected"] in AGENT_TOOLS
        in_pack = any(case["expected"] in tools for tools in DOMAIN_PACKS.values())
        assert in_pack or case["expected"] in CORE_TOOL_NAMES
        assert match_metric(case["prompt"]) is None


def test_new_r1_tools_are_in_the_right_domain_packs():
    assert {"get_budget_vs_actual", "get_cash_runway", "get_finance_health_score"} <= DOMAIN_PACKS["finance"]
    assert "get_stock_availability" in DOMAIN_PACKS["inventory"]
    assert "get_order_tna_heatmap" in DOMAIN_PACKS["merch"]

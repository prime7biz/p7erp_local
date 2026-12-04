"""Enterprise AI Phases 2-6 foundation: pure-logic tests (no live LLM, no real Redis).

Run: docker compose exec backend pytest tests/test_ai_enterprise_phase2_6.py -q
"""

from __future__ import annotations

import importlib
from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.common import tenant_feature_keys as k
from app.config import get_settings
from app.modules.ai_tool.agent.catalog import AGENT_TOOLS, openai_tool_specs
from app.modules.ai_tool.agent.enterprise_tools import ENTERPRISE_TOOL_FLAGS, enterprise_tool_enabled
from app.modules.ai_tool.billing.token_invoice import build_invoice, invoice_to_csv, month_bounds
from app.modules.ai_tool.decision import lifecycle
from app.modules.ai_tool.decision.ortools_optimizer import run_bounded_optimize, validate_problem
from app.modules.ai_tool.decision.sec08 import (
    MakerCheckerError,
    TenantBindError,
    assert_maker_checker,
    assert_tenant_bound,
)
from app.modules.ai_tool.decision.whatif_simulator import PROVENANCE, WhatIfError, run_whatif
from app.modules.ai_tool.ops import circuit_breaker as cb
from app.modules.ai_tool.ops.offline import offline_ai_ready
from app.modules.ai_tool.predictive.cash_ladder import build_cash_ladder, classify_category
from app.modules.ai_tool.predictive.statsforecast_worker import forecast_series
from app.modules.ai_tool.proactive.briefing import build_briefing
from app.modules.ai_tool.proactive.monitors import dedupe_monitors, monitors_from_signals
from app.modules.ai_tool.semantic import spec_cache
from app.modules.ai_tool.semantic.analytical_query_spec import (
    AnalyticalQuerySpec,
    bind_tenant,
    resolve_relative_dates,
    spec_cache_key,
)
from app.modules.ai_tool.semantic.diagnostic_advisor import build_diagnostic_blocks

NEW_FLAGS = (
    "ai_spec_cache_v1",
    "ai_analytical_query_v1",
    "ai_diagnostic_advisor_v1",
    "ai_predictive_forecast_v1",
    "ai_whatif_v1",
    "ai_ortools_v1",
    "ai_proactive_monitors_v1",
    "ai_exec_briefing_v1",
    "ai_decision_lifecycle_v1",
    "ai_token_invoice_v1",
)


class FakeRedis:
    def __init__(self):
        self.store: dict[str, str] = {}
        self.ttls: dict[str, int] = {}

    async def get(self, key):
        return self.store.get(key)

    async def set(self, key, value, ex=None):
        self.store[key] = value
        if ex:
            self.ttls[key] = ex

    async def incr(self, key):
        self.store[key] = str(int(self.store.get(key, "0")) + 1)
        return int(self.store[key])

    async def expire(self, key, seconds):
        self.ttls[key] = seconds

    async def delete(self, key):
        self.store.pop(key, None)


# ---------------------------------------------------------------- flags
@pytest.mark.parametrize("flag", NEW_FLAGS)
def test_flags_are_strict_true_and_not_default_on(flag):
    fn = getattr(k, f"is_{flag}_enabled")
    assert fn(None) is False
    assert fn({}) is False
    assert fn({flag: "true"}) is False  # strict: only boolean True
    assert fn({flag: 1}) is False
    assert fn({flag: True}) is True
    assert flag not in k.DEFAULT_ON_FEATURE_FLAGS


# ---------------------------------------------------------------- Phase 2
def _spec(**kw):
    base = {"metric_id": "open_orders"}
    base.update(kw)
    return bind_tenant(AnalyticalQuerySpec.model_validate(base), 7, "fp")


def test_spec_hash_is_stable_and_order_insensitive():
    a = _spec(entity_ids=[3, 1, 2], filters={"b": 1, "a": 2}, aggregations=["sum", "avg"])
    b = _spec(entity_ids=[1, 2, 3], filters={"a": 2, "b": 1}, aggregations=["avg", "sum"])
    assert spec_cache_key(a) == spec_cache_key(b)
    assert len(spec_cache_key(a)) == 64


def test_spec_hash_changes_with_tenant_metric_and_fingerprint():
    base = _spec()
    assert spec_cache_key(base) != spec_cache_key(bind_tenant(base, 8, "fp"))
    assert spec_cache_key(base) != spec_cache_key(bind_tenant(base, 7, "other"))
    assert spec_cache_key(base) != spec_cache_key(_spec(metric_id="cash_runway"))


def test_spec_hash_needs_server_tenant():
    with pytest.raises(ValueError):
        spec_cache_key(AnalyticalQuerySpec(metric_id="open_orders"))


def test_spec_validation_rejects_sql_like_and_unknown_fields():
    with pytest.raises(ValidationError):
        AnalyticalQuerySpec(metric_id="open_orders; drop table x")
    with pytest.raises(ValidationError):
        AnalyticalQuerySpec(metric_id="open_orders", group_by=["customer; --"])
    with pytest.raises(ValidationError):
        AnalyticalQuerySpec.model_validate({"metric_id": "open_orders", "sql": "select 1"})
    with pytest.raises(ValidationError):
        AnalyticalQuerySpec(metric_id="open_orders", filters={"x": {"nested": 1}})


def test_model_supplied_tenant_is_overwritten_by_server():
    s = AnalyticalQuerySpec(metric_id="open_orders", tenant_id=999)
    assert bind_tenant(s, 7).tenant_id == 7


@pytest.mark.parametrize(
    "period,start,end",
    [
        ("today", date(2026, 12, 4), date(2026, 12, 4)),
        ("yesterday", date(2026, 12, 3), date(2026, 12, 3)),
        ("last_7_days", date(2026, 11, 28), date(2026, 12, 4)),
        ("this_month", date(2026, 12, 1), date(2026, 12, 4)),
        ("last_month", date(2026, 11, 1), date(2026, 11, 30)),
        ("ytd", date(2026, 1, 1), date(2026, 12, 4)),
        ("this_week", date(2026, 11, 30), date(2026, 12, 4)),
    ],
)
def test_resolve_relative_dates(period, start, end):
    out = resolve_relative_dates(AnalyticalQuerySpec(metric_id="open_orders", period=period), date(2026, 12, 4))
    assert (out.date_from, out.date_to) == (start, end)


def test_resolve_relative_dates_explicit_dates_win_and_january_last_month():
    explicit = AnalyticalQuerySpec(
        metric_id="open_orders", period="today", date_from=date(2026, 1, 1), date_to=date(2026, 1, 31)
    )
    assert resolve_relative_dates(explicit, date(2026, 12, 4)).date_to == date(2026, 1, 31)
    jan = resolve_relative_dates(AnalyticalQuerySpec(metric_id="x1", period="last_month"), date(2027, 1, 15))
    assert (jan.date_from, jan.date_to) == (date(2026, 12, 1), date(2026, 12, 31))


async def test_spec_cache_miss_then_hit_and_exact_key_only():
    redis = FakeRedis()
    spec = _spec()
    calls = {"n": 0}

    async def compute(_s):
        calls["n"] += 1
        return {"summary": "ok", "data": {"v": calls["n"]}}

    allowed = frozenset({"open_orders"})
    r1, hit1 = await spec_cache.get_or_compute(spec, compute, allowed_metric_ids=allowed, client=redis)
    r2, hit2 = await spec_cache.get_or_compute(spec, compute, allowed_metric_ids=allowed, client=redis)
    assert (hit1, hit2) == (False, True) and calls["n"] == 1 and r1 == r2
    assert redis.ttls[spec_cache.redis_key(spec)] == spec_cache.DEFAULT_TTL_SECONDS

    # A different tenant (or fingerprint) never sees this entry.
    other = bind_tenant(spec, 8, "fp")
    assert await spec_cache.get_cached(other, client=redis) is None
    # A different module version never matches.
    assert await spec_cache.get_cached(spec, module_version=1, client=redis) is None
    # A tampered entry whose stored key differs is not a hit.
    key = spec_cache.redis_key(spec)
    redis.store[key] = redis.store[key].replace(key, "p7:ai:spec:other")
    assert await spec_cache.get_cached(spec, client=redis) is None


async def test_spec_cache_rejects_metric_outside_allowlist_and_skips_blocked():
    redis = FakeRedis()

    async def compute(_s):
        return {"summary": "blocked", "data": {}, "blocked": True}

    with pytest.raises(ValueError):
        await spec_cache.get_or_compute(_spec(), compute, allowed_metric_ids=frozenset({"cash_runway"}), client=redis)
    await spec_cache.get_or_compute(_spec(), compute, allowed_metric_ids=frozenset({"open_orders"}), client=redis)
    assert redis.store == {}


async def test_spec_cache_without_redis_is_a_miss(monkeypatch):
    monkeypatch.setattr(spec_cache, "_client", lambda: None)
    assert await spec_cache.get_cached(_spec()) is None
    assert await spec_cache.set_cached(_spec(), {"a": 1}) is False


def test_diagnostic_advisor_structure_and_no_invented_numbers():
    out = build_diagnostic_blocks(
        [
            {"metric_id": "ar_ap_due", "label": "AR due", "value": "120", "previous": "100", "unit": "BDT"},
            {"metric_id": "cash_runway", "label": "Runway", "value": "2", "previous": "4"},
            {"metric_id": "open_orders", "label": "Open orders", "value": "5", "previous": "5"},
            {"metric_id": "bad", "label": "No previous", "value": "1"},
        ]
    )
    assert set(out) == {"verified_causes", "correlations", "hypotheses"}
    assert all(isinstance(x, str) for blocks in out.values() for x in blocks)
    assert len(out["verified_causes"]) == 2  # flat + missing-previous skipped
    assert "100" in out["verified_causes"][0] and "120" in out["verified_causes"][0]
    assert out["correlations"] and "not proof of cause" in out["correlations"][0]
    assert all(h.startswith("Hypothesis (unverified)") for h in out["hypotheses"])
    assert build_diagnostic_blocks([]) == {"verified_causes": [], "correlations": [], "hypotheses": []}


def test_models_import():
    mod = importlib.import_module("app.models.ai_enterprise")
    assert {"ai_cache_version_outbox", "ai_cache_module_versions", "ai_decision_cases"} == {
        mod.AiCacheVersionOutbox.__tablename__,
        mod.AiCacheModuleVersion.__tablename__,
        mod.AiDecisionCase.__tablename__,
    }


@pytest.mark.parametrize("filename", ["347_ai_cache_version_outbox.py", "348_ai_decision_cases.py"])
def test_migrations_load_and_chain(filename):
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "alembic" / "versions" / filename
    spec = importlib.util.spec_from_file_location("mig_" + filename[:3], path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert callable(mod.upgrade) and callable(mod.downgrade)
    assert mod.down_revision == str(int(mod.revision) - 1)

# ---------------------------------------------------------------- tools wiring
def test_enterprise_tools_registered_but_hidden_without_flag():
    for name in ENTERPRISE_TOOL_FLAGS:
        assert name in AGENT_TOOLS
    off = SimpleNamespace(feature_flags={})
    hidden = {t["function"]["name"] for t in openai_tool_specs(off)}
    assert not (hidden & set(ENTERPRISE_TOOL_FLAGS))
    assert not ({t["function"]["name"] for t in openai_tool_specs(None)} & set(ENTERPRISE_TOOL_FLAGS))
    on = SimpleNamespace(feature_flags={"ai_whatif_v1": True})
    shown = {t["function"]["name"] for t in openai_tool_specs(on)}
    assert "run_whatif_scenario" in shown and "run_bounded_optimize" not in shown
    assert enterprise_tool_enabled("run_whatif_scenario", on)


async def test_tool_handlers_refuse_when_flag_off():
    ctx = SimpleNamespace(tenant=SimpleNamespace(feature_flags={}))
    for name in ENTERPRISE_TOOL_FLAGS:
        out = await AGENT_TOOLS[name].handler(ctx, {})
        assert out["blocked"] is True and out["data"] == {"enabled": False}


async def test_analytical_query_rejects_bad_spec_before_any_db_work():
    ctx = SimpleNamespace(tenant=SimpleNamespace(feature_flags={"ai_analytical_query_v1": True}))
    out = await AGENT_TOOLS["run_analytical_query"].handler(ctx, {"metric_id": "x; drop table y"})
    assert out["blocked"] is True and "Invalid query" in out["summary"]


async def test_whatif_tool_returns_hypothetical_and_ui_blocks():
    ctx = SimpleNamespace(tenant=SimpleNamespace(feature_flags={"ai_whatif_v1": True}))
    out = await AGENT_TOOLS["run_whatif_scenario"].handler(
        ctx,
        {"baseline": {"revenue": "1000", "salary_cost": "200", "fabric_cost": "400", "other_cost": "100"},
         "scenario": {"salary_pct": 10}},
    )
    assert PROVENANCE in out["summary"] and out["data"]["ui_blocks"] and "llm_summary" in out["data"]


# ---------------------------------------------------------------- Phase 3
def test_cash_ladder_labels_and_amounts_are_strings():
    weeks = [
        {"week_index": 0, "week_start": date(2026, 12, 4), "week_end": date(2026, 12, 10), "closing": "50.0000",
         "below_zero": False, "by_category": {"BTB_LC_MATURITY": "100.0000", "PAYROLL": "40.5000", "AP_BILLS": "10"}},
        {"week_index": 1, "week_start": date(2026, 12, 11), "week_end": date(2026, 12, 17), "closing": "-5",
         "below_zero": True, "by_category": {}},
    ]
    ladder = build_cash_ladder(weeks, {1: "12.3"})
    assert ladder[0]["committed"] == "110.0000" and ladder[0]["scheduled"] == "40.5000"
    assert ladder[0]["statistical"] == "0.0000"
    assert ladder[1]["statistical"] == "12.3000" and ladder[1]["below_zero"] is True
    assert classify_category("PAYROLL") == "scheduled" and classify_category("UNKNOWN_X") == "scheduled"
    assert build_cash_ladder([]) == []


def test_statsforecast_skips_short_series_and_fails_closed_when_missing(monkeypatch):
    assert forecast_series([1.0] * 5) is None
    import builtins

    real_import = builtins.__import__

    def fake(name, *a, **kw):
        if name.startswith("statsforecast"):
            raise ImportError("missing")
        return real_import(name, *a, **kw)

    monkeypatch.setattr(builtins, "__import__", fake)
    assert forecast_series([1.0] * 30) is None


async def test_statsforecast_worker_writes_only_for_flagged_tenants(monkeypatch):
    from app.modules.ai_tool.predictive import statsforecast_worker as w

    written = []

    async def fake_record(db, **kw):
        written.append(kw)
        return SimpleNamespace(id=1)

    monkeypatch.setattr("app.modules.ai_tool.prediction_log.record_prediction", fake_record)
    monkeypatch.setattr(w, "forecast_series", lambda values, horizon=7: [1.0, 2.0, 3.0])

    async def loader(db, tenant_id, today):
        return [1.0] * 30

    out = await w.run_tenant(None, 5, {"ai_predictive_forecast_v1": True}, today=date(2026, 12, 4), series_loader=loader)
    assert out == {"tenant_id": 5, "written": True}
    assert written[0]["capability"] == w.CAPABILITY and written[0]["prediction"]["stat_total_value"] == 6.0

    monkeypatch.setattr(w, "forecast_series", lambda values, horizon=7: None)
    skipped = await w.run_tenant(None, 5, {}, today=date(2026, 12, 4), series_loader=loader)
    assert skipped["skipped"] is True


def test_prediction_log_allows_statistical_scalars():
    from app.modules.ai_tool.prediction_log import sanitize_prediction_json

    out = sanitize_prediction_json({"stat_method": "AutoETS", "stat_total_value": 6.0, "evil": "x"})
    assert out == {"stat_method": "AutoETS", "stat_total_value": 6.0}


# ---------------------------------------------------------------- Phase 4
def test_whatif_math_and_provenance():
    out = run_whatif(
        {"revenue": "1000", "salary_cost": "200", "fabric_cost": "400", "other_cost": "100", "efficiency_pct": "50"},
        {"salary_pct": 10, "fabric_cost_pct": -10, "efficiency_pct": 0, "delay_days": 3},
    )
    assert out["provenance"] == PROVENANCE and out["writes_erp_data"] is False
    assert out["baseline"]["total_cost"] == "700.0000" and out["baseline"]["margin"] == "300.0000"
    assert out["scenario"]["total_cost"] == "680.0000"  # 220 + 360 + 100
    assert out["delta"] == {"total_cost": "-20.0000", "margin": "20.0000", "delivery_delay_days": 3}


def test_whatif_efficiency_drop_raises_labour_cost_and_validates():
    out = run_whatif({"revenue": "1000", "salary_cost": "200", "efficiency_pct": "50"}, {"efficiency_pct": -50})
    assert out["scenario"]["total_cost"] == "400.0000"
    for bad in ({"salary_pct": 1000}, {"salary_pct": "abc"}, {"delay_days": -1}):
        with pytest.raises(WhatIfError):
            run_whatif({"revenue": "1"}, bad)
    with pytest.raises(WhatIfError):
        run_whatif({"revenue": "1", "efficiency_pct": 0}, {})


def test_ortools_unavailable_or_recommendation(monkeypatch):
    assert validate_problem([], 5) is not None and validate_problem([{"capacity": 1, "value_per_unit": 1}], -1) is not None
    assert run_bounded_optimize([], 10)["kind"] == "Invalid"
    out = run_bounded_optimize([{"name": "L1", "capacity": 60, "value_per_unit": 2}, {"name": "L2", "capacity": 60, "value_per_unit": 1}], 100)
    assert out["writes_erp_data"] is False
    if out["kind"] == "Recommendation":
        assert out["plan"][0] == {"line": "L1", "quantity": 60.0} and out["method_note"]
    else:
        assert out["kind"] == "Unavailable"


def test_sec08_maker_checker_and_tenant_bind():
    assert_maker_checker(1, 2)
    for a, b in ((1, 1), (None, 2), (1, None)):
        with pytest.raises(MakerCheckerError):
            assert_maker_checker(a, b)
    assert_tenant_bound(5, None)
    assert_tenant_bound(5, 5)
    with pytest.raises(TenantBindError):
        assert_tenant_bound(5, 6)
    with pytest.raises(TenantBindError):
        assert_tenant_bound(None, 5)


# ---------------------------------------------------------------- Phase 5
def test_monitors_dedupe_and_impact_text():
    signals = {
        "mfg_anomalies": {"anomalies": 6, "days": 7},
        "cash_runway": {"runway_months": "0.5", "runway_label": "0.5 months", "net_monthly": "-100.0000", "currency": "BDT"},
        "overdue_amounts": {"parties_overdue": 2, "total_overdue": "900.0000", "currency": "BDT"},
    }
    items = monitors_from_signals(signals)
    assert [i["key"] for i in items][:2] == ["cash_runway", "mfg_anomalies"] and items[0]["severity"] == "high"
    assert "900.0000" in items[2]["impact"]
    assert monitors_from_signals({"mfg_anomalies": {"anomalies": 0}, "overdue_amounts": {"parties_overdue": 0}}) == []
    dup = dedupe_monitors([{"key": "a", "severity": "low"}, {"key": "a", "severity": "high"}, {"key": ""}])
    assert dup == [{"key": "a", "severity": "high"}]


def test_briefing_is_role_aware_and_capped():
    kpis = [
        {"metric_id": "salary_cost", "label": "Salary", "value": "1", "unit": "BDT"},
        {"metric_id": "ar_ap_due", "label": "AR due", "value": "2", "unit": "BDT"},
        {"metric_id": "mfg_capacity_7d", "label": "Capacity", "value": "3", "unit": "pcs"},
    ]
    fin = build_briefing("Finance", kpis, [], date(2026, 12, 4))
    prod = build_briefing("production", kpis, [{"key": "x"}] * 9, date(2026, 12, 4))
    assert fin["kpis"][0]["metric_id"] == "ar_ap_due" and fin["headline"] == "No proactive alerts today."
    assert prod["kpis"][0]["metric_id"] == "mfg_capacity_7d" and len(prod["monitors"]) == 5
    assert build_briefing(None, [], [], date(2026, 12, 4))["role"] == "user"


def test_lifecycle_has_ten_steps_and_valid_transitions():
    assert len(lifecycle.STEPS) == 10
    assert lifecycle.can_transition("DETECTED", "DIAGNOSED")
    assert not lifecycle.can_transition("DETECTED", "APPROVED")
    assert lifecycle.can_transition("RECOMMENDED", "PROPOSED")  # SIMULATED optional
    assert lifecycle.allowed_next("CLOSED") == [] and lifecycle.allowed_next("REJECTED") == []
    assert "CANCELLED" in lifecycle.allowed_next("PROPOSED")


def test_lifecycle_maker_checker_on_approve():
    now = datetime(2026, 12, 4, tzinfo=timezone.utc)
    status, hist = "RECOMMENDED", []
    status, hist = lifecycle.next_state(status, hist, "PROPOSED", 1, "p", now)
    with pytest.raises(MakerCheckerError):
        lifecycle.next_state(status, hist, "APPROVED", 1)
    status, hist = lifecycle.next_state(status, hist, "APPROVED", 2)
    assert status == "APPROVED" and [h["to"] for h in hist] == ["PROPOSED", "APPROVED"]
    with pytest.raises(lifecycle.LifecycleError):
        lifecycle.next_state("CLOSED", hist, "DETECTED", 1)
    with pytest.raises(lifecycle.LifecycleError):
        lifecycle.next_state("DETECTED", [], "BOGUS", 1)


# ---------------------------------------------------------------- Phase 6
def test_token_invoice_groups_and_reconciles():
    rows = [
        {"feature": "agent", "calls": 2, "prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15, "cost": "0.002"},
        {"feature": "non_billable:agent", "calls": 1, "prompt_tokens": 4, "completion_tokens": 0, "total_tokens": 4, "cost": "0"},
        {"feature": "=cmd", "calls": 1, "prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2, "cost": "0.001"},
    ]
    inv = build_invoice(2026, 11, rows)
    assert inv["period"] == "2026-11" and inv["reconciled"] is True
    assert inv["totals"]["billable"] == {"calls": 3, "total_tokens": 17, "cost_usd": "0.003000"}
    assert inv["totals"]["non_billable"]["calls"] == 1
    csv_text = invoice_to_csv(inv)
    assert "'=cmd" in csv_text and csv_text.splitlines()[0].startswith("period,feature")
    bad = build_invoice(2026, 11, [{"feature": "non_billable:x", "calls": 1, "total_tokens": 1, "cost": "0.5"}])
    assert bad["reconciled"] is False
    assert month_bounds(2026, 2)[1].day == 28
    with pytest.raises(ValueError):
        month_bounds(2026, 13)


async def test_circuit_breaker_opens_after_n_failures_and_resets(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "ai_circuit_breaker_enabled", True)
    monkeypatch.setattr(s, "ai_circuit_breaker_failures", 3)
    monkeypatch.setattr(s, "ai_circuit_breaker_open_seconds", 60)
    r = FakeRedis()
    assert cb.breaker_key(9) == "p7:ai:cb:9"
    assert [await cb.record_failure(9, r) for _ in range(3)] == [False, False, True]
    assert await cb.breaker_is_open(9, r) is True
    assert await cb.breaker_is_open(10, r) is False
    r2 = FakeRedis()
    await cb.record_failure(9, r2)
    await cb.record_success(9, r2)
    assert await cb.record_failure(9, r2) is False  # counter restarted


async def test_circuit_breaker_off_or_no_redis_never_blocks(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "ai_circuit_breaker_enabled", False)
    r = FakeRedis()
    assert await cb.record_failure(1, r) is False and r.store == {}
    assert await cb.breaker_is_open(1, r) is False
    monkeypatch.setattr(s, "ai_circuit_breaker_enabled", True)
    monkeypatch.setattr(cb, "_client", lambda client=None: client)
    assert await cb.breaker_is_open(1, None) is False
    assert cb.tenant_id_from_log_context({"tenant_id": "4"}) == 4 and cb.tenant_id_from_log_context(None) is None


async def test_openrouter_fails_closed_when_breaker_open(monkeypatch):
    from app.modules.ai_tool.llm_provider import openrouter_client as oc

    s = get_settings()
    monkeypatch.setattr(s, "openrouter_api_key", "k")
    monkeypatch.setattr(s, "openrouter_model", "google/gemini-3.8-flash")

    async def open_(tenant_id, client=None):
        return True

    monkeypatch.setattr(cb, "breaker_is_open", open_)
    res = await oc.openrouter_chat_completion(messages=[{"role": "user", "content": "hi"}], log_context={"tenant_id": 3})
    assert res.text is None and res.error.startswith("circuit_open")


def test_offline_ready_reports_zero_llm():
    out = offline_ai_ready()
    assert out["zero_llm_ready"] is True and out["ready"] is True and "ollama_configured" in out

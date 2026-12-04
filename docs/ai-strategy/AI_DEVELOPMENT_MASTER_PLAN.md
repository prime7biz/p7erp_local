# Prime7 ERP - AI Development Master Plan

**Date:** 2026-11-04 (Enterprise AI Phase Zero revised 2026-12-04; model pin updated after OpenRouter smoke)  
**Status:** Release 1 implementation in progress.  
**Approved primary model (docs):** `google/gemini-3.8-flash` via OpenRouter (`google/gemini-2.5-flash-lite` optional secondary). **Retired:** `google/gemini-2.5-flash` (OpenRouter 404 since 2026-12-01).  
**Detailed documents:** [`docs/ai-strategy/`](./)

---

## 1. Purpose

This master plan summarises a full investigation of Prime7's AI features and proposes how to make the ERP proactive and intelligent for garment manufacturers and buying houses, without adding cost or complexity it does not need. Every claim about the current system is backed by repository paths in the detailed documents. Items that need a running system to confirm are marked "Runtime-verify" there.

### 2026-12 Enterprise Virtual Intelligence — Revised Phase Zero Package (Current Baseline)

| Document | What it answers |
|---|---|
| [11 Enterprise AI audit + Hetzner capacity (2026-12)](./11-enterprise-ai-audit-2026-12.md) | Code audit, root causes, reuse-vs-build, live 4-vCPU/7.6 GiB capacity snapshot, baseline metrics to capture |
| [12 Enterprise AI architecture (revised)](./12-enterprise-ai-architecture.md) | Universal assistant vision, Gemini 3.8 Flash primary, 100% ERP figure parity, spec-validated cache + durable invalidation, AnalyticalQuerySpec, domain discovery, decision lifecycle, 7-class provenance, OpenRouter privacy |
| [13 Roadmap, Release 1 & benchmark (revised)](./13-enterprise-ai-roadmap.md) | Focused 13-item Release 1, billing vs technical safeguards, honest p50/p95/p99 targets, expanded 300+ benchmark, rollback |

### Earlier 2026-11 Strategy Reference Set

| Document | What it answers |
|---|---|
| [01 Existing AI architecture](./01-existing-ai-architecture.md) | How the AI layer is built today |
| [02 AI functionality audit](./02-ai-functionality-audit.md) | Which AI features exist in each of 15 ERP modules |
| [03 Module-wise opportunities](./03-module-wise-ai-opportunities.md) | Where intelligence adds value, and whether the data exists |
| [04 Agentic ERP architecture](./04-agentic-erp-architecture.md) | Safe path from read-only AI to approved actions |
| [05 AI / ML feasibility](./05-ai-ml-feasibility.md) | Rules vs statistics vs ML vs LLM per capability |
| [06 Infrastructure and cost](./06-infrastructure-and-cost.md) | What is deployed, model routing, cost controls |
| [07 Security and testing](./07-security-and-testing.md) | Risks, gaps and the AI test framework |
| [08 Prioritised roadmap](./08-prioritized-development-roadmap.md) | Scored P0-P3 backlog and sequence |
| [09 Top 10 blueprints](./09-top-10-feature-blueprints.md) | Implementation-ready specifications |
| [10 Executive summary](./10-executive-summary.md) | Answers to the five key questions |

---

## 2. Key findings

### 2.1 What exists (verified)

- A working AI layer in `backend/app/modules/ai_tool/` with 22 dedicated tables in `backend/app/models/ai_tool.py`, including pgvector embeddings.
- Model routing across OpenRouter (default, free model), local Ollama (`gemma2:2b`), optional vLLM (not deployed) and a paid tier used only after user approval (`ai_tool/llm_provider/__init__.py`).
- AI features across CRM, merchandising, costing, inventory, production planning, finance, HR, dashboards and the global assistant, mostly rules and heuristics with optional model-written text.
- Document extraction for LC, shipping, customer, quotation and HR documents, processed in memory only (`backend/app/modules/ai_extract/`).
- An existing alert engine (`backend/app/modules/merch/alert_engine.py`, `alert_rules.py`) with about 15 rules, including BTB maturity dates.
- Infrastructure: PostgreSQL with pgvector, Redis, Celery worker and beat, Ollama, all in both compose files. No GPU.

### 2.2 What is weak or missing

| Finding | Evidence | Priority |
|---|---|---|
| Rate limits and circuit breaker are per process; production runs 2 workers | `ai_tool/guardrails.py`, `docker-compose.prod.yml` | P0 |
| Finance and other sensitive AI tools default to allowed for any AI user | `ai_tool/authz.py:has_tool_permission` | P0 |
| Latent tenant default and weak MCP check without context | `paid_provider.py:PaidLlmProvider.generate`, `mcp_server/tenant_guard.py` | P0 |
| Guard functions almost untested | `backend/tests` | P0 |
| AI cost never recorded | `cost_estimate_usd` unused | P0 |
| AI "write" tools are simulations but the UI implies action | `mcp_server/erp_backend.py` | P0 |
| No accuracy measurement for any prediction | No prediction-outcome storage | P1 |
| Background AI jobs are placeholders | `backend/app/workers/forecast_worker.py`, `task_worker.py` | P2 |
| Two tool registries and three approval mechanisms | `tool_registry.py`, `mcp_server/tools.py`, artifacts, automation, governance | P2 |
| Prophet and statsmodels installed but unused | `backend/requirements.txt` | P2 |
| No BTB/import AI, no cutting-room AI, no trained ML | Code search | Roadmap |

---

## 3. Guiding principles

1. **Numbers from code, words from models.** Deterministic ERP figures must match authoritative services at **100%** (within rounding/currency). Forecasts are evaluated separately with error metrics — never invent balances, payroll, or valuation.
2. **Universal assistant, not a report catalog.** Instant Answer is a fast path; Gemini 3.8 Flash + tools + AnalyticalQuerySpec handle open-ended company questions.
3. **Extend, do not rebuild.** Reuse alert engine, statements, valuation, salary cost, MFG intelligence, `AiSystemTask`, approvals, and `AiUsageLog`.
4. **Cheapest adequate method without sacrificing intelligence.** Prefer architecture (cache, pruning, CPU analytics) over downgrading the primary reasoning model; `:free` models are forbidden for tenant ERP data.
5. **Humans approve what matters.** No autonomous sensitive financial or operational decisions; track AI recommendations through to measured outcomes.
6. **Measure everything.** Baseline p50/p95/p99 by request category; meter actual vs estimated vs billable usage; never auto-invoice failed tasks without policy.
7. **Safe rollout.** Release 1 first (no DuckDB/OCR/forecast libs until capacity gates pass); feature flags OFF by default; reversible migrations; Docker-based verification.

---

## 4. Target architecture

```mermaid
flowchart TD
    subgraph entry [Entry points]
        chatUi["Chat assistant"]
        modulePanels["Module AI panels"]
        mcpClients["MCP clients"]
        schedules["Scheduled jobs"]
    end
    entry --> gateway["AI Gateway: auth, tenant, Redis limits, quota, prompt screening"]
    gateway --> routerNode["Router: deterministic classification first"]
    routerNode --> registry["Unified ErpToolSpec registry (permission + safety class + autonomy level)"]
    routerNode --> engines["Engines: forecast, analysis, anomaly, alert rules"]
    routerNode --> retrieval["Retrieval: pgvector + keyword fusion"]
    routerNode --> extraction["Document extraction"]
    routerNode --> providerGw["Provider gateway: Ollama / free cloud / vision / paid on approval"]
    registry --> readServices["Read services (tenant-scoped)"]
    registry --> drafts["Draft artifacts"]
    drafts --> inbox["Unified approval inbox"]
    inbox --> adapters["Validated ERP service adapters (later phase)"]
    engines --> alertEngine["Existing alert engine + notifications"]
    engines --> predLog["Prediction-outcome log"]
    gateway --> telemetry["Audit, cost and accuracy telemetry"]
```

Autonomy levels (doc 04): L1 read and explain, L2 analyse and recommend (both exist today), L3 prepare drafts (partial), L4 execute approved actions through validated services (future, after consolidation), L5 narrow pre-authorised automation (notifications and background scans only).

---

## 5. Development priorities

### Wave 1 - Safety baseline (about 3-4 weeks)

| ID | Task |
|---|---|
| P0-1 | Redis-backed AI rate limits and circuit breaker keyed by authenticated user and tenant |
| P0-2 | Fail-closed permission keys for sensitive AI tools |
| P0-3 | Remove tenant defaults; refuse MCP calls without tenant context |
| P0-4 | AI guard test pack |
| P0-5 | AI cost and usage telemetry |
| P0-6 | Show AI write results as previews; mark old AI status docs superseded |

### Wave 2 - Measurable proactive monitors (about 8-10 weeks)

**Shipped slice (2026-12-01, no migration):** MSC/PI merch alert rules; Celery `governed_ai.exception_scan_daily` (01:00 UTC) runs confirm-first detectors and a once-per-day manager inbox digest (`AiAgentDecision` key `scan_digest:YYYY-MM-DD`); `ai.embedding_reindex_stale` (03:40 UTC). Full owner-brief precompute remains deferred. Tests: `tests/test_ai_wave2_proactive.py`.

**P1-3 Order risk score + TNA heatmap, first slice (2026-12-01, no migration):** `merch/order_risk_service.py` (pure `score_order` + DB loaders), routes in `merch/routers/order_risk.py` under `merch.access`. Signals: overdue TNA milestones (mandatory counts double, up to 2x for lateness) and time to delivery; the production delivery forecast (latest Phase 4 snapshot, at most 2 days old, read only when the Phase 4 gate is on; labelled not yet calibrated); the score is a weighted average over assessed signals only (`heuristic_v2`, weights 0.4 / 0.2 / 0.4). Material is listed as not assessed. Flag `order_risk_score_enabled` (strict OFF) gates all three GETs (disabled response, no data). Panel `frontend/src/components/merch/OrderRiskPanel.tsx` on the merch control tower. Tests: `tests/test_order_risk_score.py`. Rollback: flag off. Known limits: the list scans at most 500 open orders with a delivery date, oldest delivery first, so a tenant with more open orders may not see its newest ones in the list (accuracy limit, not a leak); the score is rounded once and the band is taken from that rounded score; the heatmap counts open milestones on open orders only. Next: prediction-log writes and precision@10 need a daily job and a ship-date source.

**P1-2 BTB cash coverage alert (2026-12-01, no migration):** `merch/alert_rules.py` `rule_btb_maturity_cash_shortfall` calls the existing `build_cash_requirement` (no second ladder) and alerts per BTB LC / tranche due in a week where projected net cash is below zero. Needs `btb_cash_coverage_v1` + `manufacturing_intelligence_v1` + `mfg_financial_readiness_v1` (strict `true`, OFF). Alert evidence omits cash amounts (merch users see alerts). FX-unknown and undated rows are skipped; estimated dates are medium severity. Tests: `tests/test_btb_cash_coverage_alert.py`. Rollback: flag off.

**P1-1 prediction log (2026-12-01, migration 340):** table `ai_prediction_log` + RLS; flag `ai_prediction_log_v1` (strict OFF); mirror from `mfg_planning.predictive_writer.upsert_snapshots` only (Phase 4 GETs stay read-only); `GET /api/v1/ai-tool/accuracy` returns empty when flag off. **MAE follow-up (2026-12-02):** `accuracy_summary` scores MFG delivery rows as mean |actual − p50| days (target if p50 missing) + on-time %; Predictions **Calibration** card shows the strip when the flag is on. Retention purge deferred (noted in `docs/AI_RETENTION_RUNBOOK.md`). Tests: `tests/test_ai_prediction_log.py`. Rollback: flag off, then `alembic downgrade 339`.

**P1-5 material start readiness (first slice, 2026-12-01, no migration, strict OFF flag `start_readiness_alerts_enabled`):** read-only `GET /api/v1/inventory/start-readiness` (needs `inventory.access` and `production.planning.read`) and alert rule `material_short_before_line_start` (`merch/alert_rules.py`, evidence without quantities). Model `start_readiness_v1` (`inventory/start_readiness_service.py`): each order's hard holds (backed by on-hand stock) and its own hard PO pegs are dedicated to that order; the free pool is the rest; line plans are processed earliest start first; overdue and unknown-ETA POs are not cover. Known limits are listed in the service docstring (no warehouse or QC split of on-hand, gross BOM without issue netting, no day-by-day simulation). Deferred: prediction-log writes for shortages, a readiness badge on Production Planning, an MRP "Start readiness" tab and tutorial text. Tests `tests/test_start_readiness.py`. Rollback: flag off.

**P1-6 daily executive briefing (first slice, 2026-12-01, no migration, strict OFF flags `daily_executive_brief_v1` and, for optional AI wording, `daily_brief_llm_v1`):** read-only `GET /api/v1/dashboard/ai/daily-brief?rewrite=` (tenant match; flag off returns `{"enabled": false}` and writes no audit row). Facts are five counts from the existing KPI snapshot (orders on record, orders past delivery, approvals waiting, open machine downtime, open trade cases); no finance figures. Template bullets each link to their screen. With `rewrite=true` and `daily_brief_llm_v1` on, `daily_brief` text from `generate_text_for_tenant` is shown only if it is at most 1200 characters and 5 lines, and `ai_tool/narrative_guard.py` `check_numbers` finds every number in it among the counts (the date is not a count, so dates in model text are rejected; overlong narratives fail, never truncated). Otherwise the template is shown and `llm_rejected` is true. If the model call raises, the template is shown, `llm_error` is true, and the session is rolled back. Passing LLM text is cached for 1 hour; rejected text is never cached. Each request writes one `DAILY_EXECUTIVE_BRIEF` AI audit row. Also fixed: the KPI snapshot read a non-existent `ManufacturingDowntimeEvent.status` column; open downtime now means `ended_at IS NULL`. Not yet: dashboard card, daily Celery persistence, permission-aware facts. Tests `tests/test_daily_executive_brief.py`. Rollback: flags off.

**P1-7 dead-stock action list (first slice, 2026-12-01, no migration, strict OFF flag `dead_stock_actions_v1`):** read-only `GET /api/v1/inventory/reports/dead-stock-actions?aging_days=&idle_days=` (30-365, default 90 each; needs `inventory.stock_aging.view`; flag off returns `{"enabled": false}`). Service `inventory/dead_stock_action_service.py` reuses `get_stock_aging`, the last OUT movement per item, and hard holds from `load_effective_holds` (tentative holds are not demand). A batch is listed when it is old enough, its item has had no outflow for the idle window (or never), and open hard demand does not already cover the item's on-hand. Action: 180+ days → `REVIEW_WRITE_DOWN_OR_RETURN` (high); otherwise `PLAN_USE_OR_TRANSFER` (medium). Suggestions only: nothing is written or posted. Known limits: demand is compared with item total on-hand, not matched to batches; ADJUST-out and scrap do not reset the idle clock; 500-row cap. UI card on `/app/inventory/stock-aging` when enabled. Tests `tests/test_dead_stock_actions.py`. Rollback: flag off.

**P1-10 structural defences for tool results (first slice, 2026-12-01, no migration, strict OFF flag `ai_untrusted_tool_data_v1`):** pure module `backend/app/modules/ai_tool/agent/untrusted_data.py`, used only by `_tool_message_content` in `agent/loop.py` when the flag is on (flag off = payload byte-identical to before). It masks, at any depth, keys that name bank account details, identity (NID, passport, TIN), credentials, salary, gross/basic/net pay, wage, bonus, payslip, PIN or date-of-birth values, fail closed whatever the caller's permissions. Keys match on whole words (`unidentified` is not `nid`; `gross_margin` stays visible); a bare `bank` key is masked only when its value is not a plain number, so cash balances stay visible. A masked block keeps only a boolean `allowed`. It NFKC-normalises text, removes zero-width characters, removes chat control tokens (`<|...|>`, `</s>`, `[INST]`, `<start_of_turn>`) and turns role labels at line start (`system:`, `assistant:`) into plain text. It caps strings (600 chars), lists (200 items), keys (200) and depth (8). Unknown Python objects are never stringified: they go through `model_dump` or become `[unsupported value]`. The tool message gains `data_is_untrusted: true`. The existing PII redaction still runs after it. Tool allowlisting and per-tool permission gates are unchanged; the prompt screen (`guardrails.screen_prompt`) is unchanged. Known limits: key-name masking can miss a sensitive value under a neutral key; the stored `AiToolInvocation.data` audit column is not masked (deferred); the raw user prompt still reaches the agent (the screen is a regex gate only). Settings → Configuration "More" lists the switch. Tests `tests/test_ai_untrusted_tool_data.py`. Rollback: flag off. The record-screen line in the system prompt is neutralised too when the flag is on.

**P1-9 chat tools for order risk and BTB coverage (2026-12-01, no migration, no new flag):** two read-only agent tools in `backend/app/modules/ai_tool/agent/catalog.py`. `get_order_risk` (merch gate `ai.tools.orders.read` + `merch.access`) lists the top open orders from `build_order_risk_list`, using the same Phase 4 forecast rule as the order-risk router (`_use_forecast`); it is off unless `order_risk_score_enabled` is on. `get_btb_cash_coverage` (finance gate, `mis_report.view` soft check) reuses the alert rule `rule_btb_maturity_cash_shortfall`; it returns counts, due dates and references only, with no cash amounts, and is off unless `btb_cash_coverage_v1`, `manufacturing_intelligence_v1` and `mfg_financial_readiness_v1` are all on. An empty BTB result can also mean the forecast failed, and the reply says so. Tests `tests/test_ai_agent_p19_monitor_tools.py`. Rollback: flags off, or revert the commit.

**P0-5 AI cost telemetry (first slice, 2026-12-01, no migration, no flag):** pure pricing in `backend/app/common/ai_pricing.py`. `AI_MODEL_PRICES_JSON` (default empty; `config.py`) sets USD per 1M input and output tokens per model. Unpriced or invalid config keeps the legacy flat estimate (0.075 per 1M), so budget enforcement is unchanged. `record_gemini_usage` (`common/gemini_tenant_budget.py`) uses the table. The agent run (`ai_tool/service.py`) writes its `RESPONSE_SENT` audit row with `cost_estimate_usd` and one `ai_usage_log` row (feature `ai_agent`, provider `openrouter`) through `record_agent_usage_log`, so `GET /admin` usage reports include agent calls. Bounds: prices above 100000 per 1M are ignored, token counts are clamped to 32-bit scale, and costs are capped at 9999.999999 (the column limit). The agent usage write runs in a savepoint and logs a warning on failure, so it never aborts the answer. It does NOT add to the tenant's monthly token or cost counters. Decision needed: charge agent spend to the budget cap (changes enforcement). Tests `tests/test_ai_cost_telemetry.py`. Rollback: unset `AI_MODEL_PRICES_JSON`; revert the commit to remove the agent usage rows.

**Follow-up slice (2026-12-01, flag `ai_agent_budget_charge_v1`, strict default OFF):** budget charging is built behind a switch (Settings → Configuration → More). ON: `record_agent_usage_log(charge_budget=True)` adds tokens and cost to `TenantAiBudget` with one atomic SQL update, and `allow_agent_run_for_tenant` refuses a new agent run when the platform kill switch is on or the monthly token or cost cap is reached. The refused request falls back to the deterministic answer; the paid LLM and the tier-1 triage are skipped too (review finding SEC-01). OFF: unchanged. **Known gap before turning ON:** a failed agent run (timeout, step limit, error) returns no answer and writes no usage row, so its tokens are not charged. Needs the loop to report partial usage on failure. Also, the first budget row for a new tenant can race (`get_or_create_tenant_budget`), and the cap check is per run, not per step. Tests `tests/test_ai_agent_budget_charge.py` (includes a wiring test that spies on the gate and asserts no paid call when capped). Rollback: flag off.

**P1-4 completion forecast, first slice (2026-12-01, flag `completion_forecast_v1` strict default OFF, no migration, read-only):** pure math `backend/app/modules/production/completion_forecast_math.py` (EWMA alpha 0.3 oldest-first; rate needs 3 production days; confidence LOW below 5 days, HIGH from 14). Service `production/completion_forecast_service.py`: one grouped query over `hourly_production_entries` for all plan rows (last 14 completed days, today excluded), end date = n-th working day from tomorrow or the row's start date (`CALENDAR_HORIZON_DAYS` 400, bounded loop, no `add_working_days` walk), closed rows (`reservation_status` COMPLETED or `actual_end_date`) get `CLOSED` and are never forecast, order `delay_days` against delivery minus a 3-day buffer (`buffer_days` 0..60). Router `production/completion_forecast_router.py` (`/production/forecast/line-plans?status=in_progress|planned`, `/production/forecast/orders/{id}`; `production.planning.read`; 404 when off; 404 "Order not found" for missing or other-tenant orders). Agent tool `get_completion_forecast` (`GATE_MFG_PRED`). Deliberately NOT built: an SMV or 480-minute fallback date (project rule: UNKNOWN instead), any money. Overlap: Phase 4 `mfg_intelligence/delivery_forecast_service.py` already gives P50/P80/P90 order dates; this slice is the actual-output EWMA view and should be reconciled with Phase 4 before both are shown on one screen. **Prediction-log mirror (2026-12-02):** Celery `ai.completion_forecast_mirror_daily` + `mirror_completion_order_forecasts` writes capability `completion_forecast` when `ai_prediction_log_v1` is also on (end→p50, shipment target→target for MAE). Still open: planning-page column. Tests `tests/test_completion_forecast_math.py`, `tests/test_completion_forecast_integration.py`, `tests/test_ai_prediction_log.py`. Rollback: flags off.

**BTB chat tool parity (2026-12-01):** `get_btb_cash_coverage` now uses the same strict money gate as the cash-requirement page (`mfg_intelligence/finance_gate.may_view_mfg_finance`: admin or manager, or explicit `finance.access` and `finance.mis_report.view`). It used to use the soft `mis_report.view` check. Tests updated in `tests/test_ai_agent_p19_monitor_tools.py`.

**P1-5 start readiness (already in repo; documented 2026-12-02):** backend first slice was already present: flag `start_readiness_alerts_enabled`, `inventory/start_readiness_service.py`, `GET /inventory/start-readiness`, alert `material_short_before_line_start`. **P1-9 follow-up (2026-12-02):** agent tool `get_start_readiness` (`GATE_INVENTORY` + soft `production.planning.read`, same dual gate as the GET). Tests `tests/test_ai_agent_start_readiness_tool.py`. Still open: Planning badge / MRP tab UI; prediction-log accuracy. Rollback: flag off.

**P0-6 honesty UI (2026-12-02):** `AiResponseCard` shows **Preview — not saved** when the tool payload is a simulation (`simulation`, `committed=false`, `status=SIMULATION`, `execution_mode=simulation`). Artifacts panel no longer says drafts will “post to ERP”; the approve action is **Record preview commit** because `mcp_server/erp_backend.py` still returns SIMULATION only. Vitest `AiResponseCard.test.tsx`.

**P0-4 guard pack first slice (2026-12-02):** `backend/tests/ai/test_guard_tenant.py` + coverage map `backend/tests/ai/README.md`. Does not replace the existing flat permission / commit / rate-limit / MCP simulation tests; adds the missing tenant-bind unit coverage from doc 07.

**P2-6 Style/LC profitability:** treat as largely shipped via Finance Control Tower GL profitability (`finance_control_tower_v2`). Remaining work is voucher tagging discipline, not a new AI calculator.

**P2-12 LC vs shipment docs (2026-12-02):** `build_master_contract_discrepancy` also sums ExportCase amounts and issued CommercialInvoice totals for orders linked to the MSC (via PI links or `orders.master_contract_id`). New alert codes `msc_export_case_amount_mismatch`, `msc_invoice_amount_mismatch`, `msc_invoice_currency_mismatch`. Tests in `tests/test_ai_wave0_screen_and_pi.py`. Still open: packing-list line match.

| ID | Task |
|---|---|
| P1-1 | Prediction-outcome log |
| P1-2 | BTB maturity vs cash coverage alert |
| P1-8 | Cost-variance alerts |
| P1-4 | Production completion and shipment delay forecast |
| P1-3 | Unified order-risk score and TNA heatmap |
| P1-5 | Material shortage vs production start alert |
| P1-6 | Daily executive briefing with numeric consistency check |
| P1-7, P1-9, P1-10 | Dead-stock actions, chat tools for new monitors, prompt-injection and HR data masking |

### Wave 3 - Platform consolidation (about 10-14 weeks)

**Shipped slice (2026-12-01):** Doc-drift honesty banner on `docs/AI_TOOL_IMPLEMENTATION_STATUS.md`; platform guard tests `tests/test_ai_wave3_platform_guards.py`; P2-1 shim `backend/app/modules/ai_tool/erp_tools/`; P2-2 unified approvals behind strict-OFF flag `ai_unified_approvals_enabled`; offline eval stub `backend/tests/ai/eval/`; P2-4 supplier OTD+QC fields on existing vendor scorecard (`inventory/supplier_otd_qc_service.py`, `/inventory/quality/vendor-scorecard`, tests `tests/test_supplier_otd_qc_scorecard.py`); P2-5 buyer AR overdue scorecard (`buyer_ar_scorecard_v1`, not classic DSO); P2-7 crew gap + advisory OT hours (`crew_gap_ot_v1`, hours only); P2-10 first slice — Automation defaults to Approvals when unified flag is on, Governance labeled legacy + banner (`automationTabLogic.ts`); P2-3 first slice — Celery `ai.scorecard_roll_daily` + `ai_scorecard_nightly_v1` (supplier OTD/QC + optional buyer AR digest, no money writes); P1-9 partial — agent tools `get_vendor_scorecard` / `get_buyer_ar_scorecard`; P1-8 first slice — `order_material_cost_overrun` merch alert. P2-9 largely already in `consumption_recon` quote→BOM→issue. Draft-action confirms stay token-based on Drafts. Full chat/MCP/agent registry merge, live-provider eval, classical forecast Celery jobs, and copilot→chat merge remain later. P2-8 (`prophet`/`statsmodels`) already absent from requirements.

**P2-11 first slice (2026-12-02):** flags `ai_chat_response_cache_v1` + `ai_chat_streaming_v1` (strict OFF). Legacy chat LLM rewrite cache (`ai_tool/response_cache.py`, Redis or in-process, TTL from `ai_chat_response_cache_ttl_seconds`). SSE `POST /ai-tool/sessions/{id}/messages/stream` chunks the finished answer; frontend `aiSendMessageStream` + drawer when streaming flag on. **Agent-answer cache (2026-12-02):** same cache flag; caches only **zero-tool** agent finals (empty history, tenant+user+model+prompt keyed); multi-tool answers never cached. **Provider stream helper (2026-12-02):** `openrouter_chat_completion_stream` + `parse_openrouter_stream_delta` (not yet wired through `process_prompt`). Still later: live token SSE, multi-tool agent cache.

**P2-13 first slice (2026-12-02):** flag `ai_tenant_knowledge_upload_v1` (strict OFF). Tenant paste upload + soft deactivate on `/ai-tool/knowledge/documents`; sync keyword ingest via existing `SimpleTextChunkingAdapter`; AI Tools upload panel when flag on. **Text + PDF follow-up (2026-12-02):** `POST /ai-tool/knowledge/documents/upload-file` accepts UTF-8 `.txt`/`.md` and text-extractable `.pdf` (stdlib literal extract; optional `pypdf` when installed; scanned PDFs rejected). Still later: Celery embedding background job, virus scan.

**P2-1 next slice (2026-12-02):** flag `ai_unified_tool_registry_v1` (strict OFF). When ON, MCP `check_commit_allowed` / artifact tool set prefer `ERP_TOOL_SPECS`; static COMMIT tools missing from the shared registry are blocked. **Permission overlay (2026-12-02):** agent `check_gate` and legacy keyword chat use `resolve_tool_auth` so overlapping names in `ERP_TOOL_SPECS` (e.g. `analyze_structured_metrics` → `ai.tools.analytics.read`) win when the flag is ON. **Allowlist guard (2026-12-02):** COMMIT specs must declare `domain_permission_key` + `.write` AI key. Handler allowlists (agent catalog + keyword REGISTRY) still separate.

**P2-2 polish (2026-12-02):** reuse `ai_unified_approvals_enabled`. Deep links (`approval_deep_link`), count chips, Pending/History UI. **Draft confirm-from-inbox (2026-12-02):** owner can Confirm (one-time `confirmation_token` required) or Cancel PROPOSED action runs from the unified Approvals list; peers see the row but cannot decide it. **Single-artifact merge (2026-12-02):** unified inbox Approve on an artifact also calls `commit_artifact` (simulation by default → `committed`).

**P3-1 L4 draft inquiry (2026-12-02):** flag `ai_l4_draft_inquiry_v1` (strict OFF). When ON, `commit_artifact` for `create_sales_inquiry` calls `adapters/merch_adapter.py` → `inquiry_draft_service.create_inquiry_draft` (real DRAFT row; needs `style_id` + `customer_id`; domain + write keys; idempotent replay). Voucher and goods-receipt tools stay SIMULATION. Tests `tests/test_ai_l4_draft_inquiry.py`. Rollback: flag off.

**P2-1 surfaces + P2-11 live stream + P2-13 scan/embed (2026-12-02):** `ErpToolSpec.surfaces`; OpenRouter live deltas via `on_llm_delta` on stream route; shared `clamav_scan.py` on knowledge file upload; Celery `ai.knowledge_embed_document` after upload; SOP fetch joins knowledge chunks.

**P2-5 Buyer AR scorecard (first slice shipped 2026-12-01, CRITICAL, no migration) — plan-auditor REVISE applied:**

| Item | Decision |
|---|---|
| Naming | **Buyer AR overdue scorecard** (not classic sales-turnover DSO). Response sets `classic_dso: false`, `metric_kind: ar_overdue_scorecard`. |
| Scope | Read-only from `outstanding_bills` RECEIVABLE with `customer_id`. Open math pinned to `ar_ap_due_service.OUTSTANDING_CLOSED_STATUSES` + amount−paid + base currency. No writes / L4. |
| `score_band` | STRONG (≤5% overdue & ≤45 avg days) / OK (≤20%) / AT_RISK (≤40%) / OVERDUE_HEAVY / NO_OPEN_AR. |
| Known gaps | Name-only bills and party_ledger / bill_references AR are undercounted (stated on API `note`). |
| Auth | Soft `finance.mis_report.view` + `finance.access`. Flag `buyer_ar_scorecard_v1` strict OFF. |
| API / UI | `GET /api/v1/finance/buyer-ar-scorecard`; `/app/accounts/reports/buyer-ar-scorecard`; Settings → Configuration toggle. |
| Tests | `tests/test_buyer_ar_scorecard.py`. |
| Deferred | `payment_terms_days`; classic DSO; party_ledger join; claims; nightly roll-up. |
| Rollback | Flag OFF / `git revert`; no schema. |

Unified tool registry and approval inbox, real Celery AI jobs, supplier scorecard, buyer DSO with structured payment terms, cost-centre profitability, crew and overtime optimiser, fabric consumption loop, consolidation of experimental screens, streaming and caching.

### Wave 4 - Advanced (ongoing, gated)

Validated L4 actions for low-risk drafts, procurement recommender, approval recommender, ML models only after six months of outcome data, operator productivity after bundle-scan capture.

Durations are planning estimates for one experienced developer, not commitments.

---

## 6. Operational impact and rollback

| Topic | Impact |
|---|---|
| Environment variables | Wave 1 adds optional settings with safe defaults (for example an AI model price table). No new required secrets. |
| Migrations | Wave 2 adds one new table (`ai_prediction_log`), fully reversible with `alembic downgrade -1`. Later additive columns are optional. |
| Permissions | Wave 1 makes sensitive AI tool keys explicit. Some roles may lose implicit finance/HR access through AI; run a role report and brief admins first. |
| Downtime | None expected; all changes are additive or behind flags. |
| Rollback | `git revert` for code; tenant feature flags OFF for new monitors; `ai_max_safety_class = READ_ONLY` as a global AI safety switch. |
| Verification | Backend checks run in Docker: `docker compose exec backend pytest -q`; frontend `npm run lint` and `npm run build`. Changes to auth, tenancy or migrations must be verified locally with `docker compose up` before pushing to `main`. |
| Tutorials | Any user-visible screen change must update Help & Tutorials in the same PR. |

---

## 7. Decisions requested

1. Approve the wave order and the P0 list.
2. Confirm which roles keep finance and HR data access through AI.
3. Confirm default assumptions for BTB cash coverage (collection days, safety buffer).
4. Decide whether to capture structured payment terms and shipment actual dates.
5. Set AI usage limits per plan once cost telemetry is live.

---

## 8. Investigation record

- Six specialist investigation passes were run in parallel: architecture, functional capability, business process, agentic workflow, ML feasibility with infrastructure and cost, and security with testing. The delegated security pass was blocked by a model-provider content filter, so security files were reviewed directly instead.
- Read-only inspection only. No database, secret, deployment configuration or live service was modified.
- Not performed: running the test suite, querying production data volumes, confirming which model provider answers in production, confirming Ollama model presence. These are listed as runtime checks in doc 06 section 6.

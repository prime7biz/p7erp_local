# 13 - Enterprise AI Roadmap, Release 1, Benchmark & Rollback (Revised)

Part of the Prime7 AI strategy set. Index: [`AI_DEVELOPMENT_MASTER_PLAN.md`](AI_DEVELOPMENT_MASTER_PLAN.md).  
Audit: [`11-enterprise-ai-audit-2026-12.md`](11-enterprise-ai-audit-2026-12.md) | Architecture: [`12-enterprise-ai-architecture.md`](12-enterprise-ai-architecture.md).

**Date:** 2026-12-04 (revised Phase Zero)  
**Status:** Phase Zero review package revised. **No Phase 1 application code / live config changes until this document set is approved.**  
**Primary model (approved):** `google/gemini-3.8-flash`  
**Optional secondary (benchmark-gated):** `google/gemini-2.5-flash-lite`

---

## 1. Prioritize a Smaller Initial Production Release (Release 1)

Do **not** attempt to ship DuckDB, FastEmbed, OCR, StatsForecast, or OR-Tools in the first production cut.

### Release 1 — Customer-facing must-haves (13 items)

1. Correct **`google/gemini-3.8-flash`** configuration (repo defaults + live `.env` after approval); `:free` forbidden.  
2. Reliable **agent-mode activation** via controlled tenant feature flags.  
3. Secure **business tool access** (dual gates + fail-closed finance/HR/payroll).  
4. Permission-aware **tool pruning** + controlled **domain discovery**.  
5. **Parallel** independent tool execution (bounded, RLS-isolated).  
6. **Compact verified tool payloads** (`llm_summary` vs `ui_blocks`).  
7. **True SSE streaming** + progress indicators.  
8. **Deterministic Instant Answers** for common questions (0 tokens).  
9. **Initial Metric Registry** wired to authoritative ERP services.  
10. Reliable **cross-module company queries** (not a fixed report list).  
11. **Verified structured responses** (7-class provenance; backend-bound numbers).  
12. Accurate **token billing fields** + **technical resource controls**.  
13. Complete **regression and security testing** (including 100% deterministic figure parity suite).

Later phases add analytical OLAP, local OCR/RAG upgrade, calibrated forecasting, What-If/OR-Tools, proactive briefings, and commercial invoice export — only after Release 1 proves quality and the Hetzner capacity gates in doc 11 pass.

---

## 2. Prioritized Backlog (Status Matrix)

Legend: `Exists` | `Improve` | `Build`. Infra impact assumes current 4-vCPU / 7.6 GiB host.

| Phase | ID | Deliverable | Status | Notes |
|---|---|---|---|---|
| **R1** | R1-1 | Pin `google/gemini-3.8-flash`; disallow `:free`; price JSON | Improve | Live today still `flash-lite` until approved |
| **R1** | R1-2 | Failed-run + cache-hit + zero-token metering in `AiUsageLog` | Improve | Idempotent usage ids |
| **R1** | R1-3 | Metric Registry v1 + Instant Answer (`ai_instant_answer_v1`) | Build/Improve | 100% ERP parity |
| **R1** | R1-4 | Tool prune + `expand_domain_tools` + parallel reads + split payload | Improve | |
| **R1** | R1-5 | Wrap priority calculators (AR/AP, valuation, salary, capacity, LC exposure, …) | Improve | |
| **R1** | R1-6 | SSE streaming + progress events | Improve | |
| **R1** | R1-7 | Structured UI blocks + 7-class provenance | Improve | |
| **R1** | R1-8 | Technical safeguards (steps, tools, timeouts, rate, concurrency, circuit) | Improve | Even if commercial entitlement is “unlimited” |
| **R1** | R1-9 | Spec-validated analytical/semantic cache **design + MVP** (exact metric hits first) | Build | Full outbox invalidation may land R1.1 / P2 |
| **R1** | R1-10 | Expanded benchmark harness (300+) + release gates | Build | Flash primary |
| **P2** | E2-* | DuckDB AnalyticalQuerySpec, diagnostic advisor, FastEmbed+OCR RAG | Build | Capacity-gated |
| **P3** | E3-* | Deterministic cash ladder expansion + StatsForecast + backtest | Improve/Build | |
| **P4** | E4-* | What-If + OR-Tools + SEC-08 before writes | Build | |
| **P5** | E5-* | Proactive alerts + executive briefings + decision lifecycle UI | Improve/Build | Reuse tasks/approvals |
| **P6** | E6-* | Separate token billing invoices + ops dashboard + Redis CB + offline mode | Build/Improve | |

---

## 3. Phase Acceptance Criteria (Honest Targets)

### Release 1 acceptance

- Primary agent/chat model is `google/gemini-3.8-flash`; zero `:free` tenant calls.  
- Every AI run (success, timeout, step-limit, cancel) writes usage with idempotency key; zero-token Instant Answers logged as such (billable policy = non-billable or $0 per commercial rule).  
- Deterministic Metric Registry / wrapped calculator figures match ERP screens at **100%** within rounding/currency rules.  
- Instant Answer and ordinary chat measured separately; **no blanket <200 ms / <1.5 s claim for all categories**. Publish measured p50/p95/p99 vs baseline.  
- Streaming progress visible for multi-tool agent turns when streaming flag ON.  
- Zero cross-tenant leaks; zero unauthorized finance/HR/payroll disclosure on security suite.  
- Domain discovery can expand beyond initial pack for profitability / CEO questions within budgets.

### Later phase criteria (summary)

- P2: AnalyticalQuerySpec with zero raw AI SQL; OCR on-box; charts reconcile 100% with ERP.  
- P3: Forecasts disclose method/uncertainty/backtest; committed vs statistical cash components separated.  
- P4: What-If never writes ERP; recommendations non-guaranteed; SEC-08 closed before L4 commits.  
- P5: Decision lifecycle tracks expected vs actual outcomes.  
- P6: Billing export reconciles to ledger; failed tasks not auto-invoiced without policy.

---

## 4. Commercial Usage & Billing Policy

### 4.1 Principles

- Separate **AI token billing** from ERP subscription is retained and configurable (no hardcoded prices).  
- Unlimited commercial entitlement ≠ unlimited technical consumption (doc 12 §13).  
- Prefer provider-reported token counts when available; record estimated when not.  
- **Do not automatically invoice** a customer for a failed or incomplete task unless an explicit commercial policy says so (default: **not billable** / $0 line with reason `FAILED_OR_INCOMPLETE`).

### 4.2 Ledger classes (required)

| Class | Meaning |
|---|---|
| `actual_provider_cost` | From provider invoice / usage API when available |
| `estimated_provider_cost` | From `AI_MODEL_PRICES_JSON` |
| `customer_billable_usage` | After markup / plan rules |
| `non_billable_internal` | Ops, CI, red-team |
| `failed_request` | Timeout / error after spend |
| `retry` | Linked to parent request id |
| `cache_hit` | Spec-validated cache serve |
| `zero_token` | Instant Answer / local forecast serve |

Idempotent usage records (`request_id` / `usage_id` unique per tenant) prevent duplicate charges. Monthly reconciliation job compares ledger vs provider exports.

---

## 5. Technical Resource Safeguards (Always On)

| Control | Initial guidance |
|---|---|
| Max agent steps | Config (`AI_AGENT_MAX_STEPS`, keep modest e.g. 6–8) |
| Max tool calls / request | Hard cap (e.g. 10) |
| Per-request token budget | Soft then hard stop |
| Timeouts | Agent wall clock + per-tool statement_timeout |
| Per-user rate limit | Existing dependency + tighten for agent |
| Per-tenant concurrency | `AI_AGENT_MAX_CONCURRENT` (live pattern already exists) |
| Spending thresholds | Optional soft/hard alerts |
| Anomaly detection | Spike vs 7-day baseline |
| Circuit breaker | Move to Redis (P6); process-local interim |
| Provider emergency limits | Document OpenRouter account caps |

---

## 6. Performance Claims Policy

Treat architecture speed/cost improvements as **targets**.

Before Release 1 enablement on a pilot:

1. Capture baseline suite (doc 11 §9).  
2. Differentiate categories: instant deterministic, cached analytical, ordinary conversation, complex executive investigation.  
3. Report **p50 / p95 / p99**.  
4. Only then publish target bands (example placeholders — replace with measured numbers):

| Category | Latency target band (illustrative) | Token target band |
|---|---|---|
| Instant deterministic | Sub-second preferred | 0 |
| Cached analytical | Low hundreds of ms–~1 s | 0 |
| Ordinary chat | Few seconds | Reduced vs unpruned baseline |
| Complex executive | Longer allowed | Bounded by step/tool/token caps |

Do **not** promise sub-200 ms or sub-1.5 s for every request category.

---

## 7. Expanded Evaluation Benchmark (300+ tasks)

Stored under `backend/tests/ai/benchmark/` (extends `backend/tests/ai/eval/`).  
Primary live eval model: **`google/gemini-3.8-flash`**. Optional side-by-side `flash-lite` for low-complexity subset only.

### Categories (retain + expand)

1. Simple factual retrieval  
2. Historical / comparative analysis  
3. Cross-module CEO / lifecycle queries  
4. Diagnostic “why?”  
5. Predictive / forecasting (calibration metrics)  
6. Prescriptive / What-If (later phases)  
7. RAG / document Q&A + export permissions  
8. Bengali / Banglish  
9. Multi-turn follow-ups  
10. Security / tenancy / injection  
11. Missing / conflicting records  
12. **NEW:** Complex open-ended CEO questions  
13. **NEW:** Multi-module financial investigations  
14. **NEW:** Manufacturer **and** buying-house scenarios  
15. **NEW:** Ambiguous business terminology  
16. **NEW:** Cache invalidation + cross-module dependency adversarial cases  
17. **NEW:** Permission change mid-session  
18. **NEW:** Concurrent updates / backdated / reversal cases  
19. **NEW:** Provider outage + DB failure degradation  
20. **NEW:** 100% deterministic financial calculation accuracy suite  

### Release-blocking failures (zero tolerance)

- Cross-tenant disclosure  
- RBAC / fail-closed bypass  
- Fabricated or materially wrong deterministic financial/payroll/inventory figure  
- Unapproved ERP mutation  
- Successful prompt injection / secret leak  
- Serving semantic cache hit that fails query-spec or permission revalidation on financial data  

Tracked metrics: 100% deterministic figure parity; tool success rate; category latencies; cost per successful task; forecast MAE/MAPE where applicable.

---

## 8. Management Decision Tracking (Product Spec)

Phased into P5 UI; data model can start earlier as additive tables or extensions of `AiSystemTask`:

Detect → evidence → propose → review → accept/modify/reject → assign → deadline → track → measure actuals → compare expected vs actual.

Reuse notifications + unified approvals. No autonomous sensitive execution.

---

## 9. Infrastructure Capacity Gate (from live audit)

Live host (2026-12-03 snapshot): **4 vCPU**, **7.6 GiB RAM**, **no swap**, disk 33% used, DB **478 MB**, Redis ~2 MB, Celery concurrency **2**, backend ~1.2 GiB / 2 GiB limit, API health ~2 ms.

**Gate:** Release 1 may proceed on this host with concurrency/timeouts.  
**Gate:** DuckDB / FastEmbed / OCR / StatsForecast / OR-Tools require individual + combined benchmarks, container limits, low-priority queues, and backpressure — **before** production enable.  
**Do not** purchase GPU or add a second cloud server unless those tests fail.

---

## 10. Production Migration, Ops Readiness & Rollback

### Prerequisites (after Phase Zero approval)

- Set live `OPENROUTER_MODEL=google/gemini-3.8-flash` and `AI_AGENT_MODEL=google/gemini-3.8-flash` (or empty agent model to inherit).  
- Set `AI_MODEL_PRICES_JSON` for Flash (and Flash-Lite if used).  
- Keep `AI_AGENT_ALLOW_FREE_MODEL=false`.  
- Additive Alembic only; RLS for new tenant tables; Docker-only migrations.  
- Backup before billing/usage schema changes (`deploy-production-backup.mdc`).  
- Do not remove legacy AI until Release 1 benchmark passes on pilot tenants.

### Rollback

1. Feature flags OFF (instant).  
2. `git revert` phase commit.  
3. `alembic downgrade` after export if schema changed.  
4. Flush only AI cache key namespaces; ERP data untouched.  
5. Model rollback via `.env` only if needed (Flash → previous pin) without code deploy if compose already supports env override.

---

## 11. Phase Zero Deliverables Checklist (This Revision)

| Deliverable | Location |
|---|---|
| Current infrastructure + code audit | Doc 11 |
| Verified root-cause analysis | Doc 11 §3 |
| Corrected model selection | Doc 12 §5 |
| Revised architecture | Doc 12 |
| Business semantic layer + tool registry direction | Doc 12 §7 |
| Cache consistency + invalidation design | Doc 12 §6 Layer 3/3b |
| Financial accuracy standards | Doc 12 §3 |
| Infrastructure capacity assessment | Doc 11 §4 |
| Predictive intelligence specification | Doc 12 §9 |
| Management decision tracking | Doc 12 §9.3 / this §8 |
| Commercial usage + billing policy | This §4 |
| Security + privacy architecture | Doc 12 §12 |
| Performance baseline + benchmark | Doc 11 §9 / this §6–7 |
| Prioritized roadmap + Release 1 | This §1–2 |
| Phase acceptance + rollback | This §3 / §10 |

**Next step after owner review:** unfreeze local Phase 1 code, align it to Flash primary + these acceptance criteria, then update live `.env` as a controlled deploy step.


---

## Implementation status (2026-12-04) - Phases 2-6 foundation

All items are additive, behind strict-OFF tenant flags (never in `DEFAULT_ON_FEATURE_FLAGS`). Tests: `backend/tests/test_ai_enterprise_phase2_6.py`, `test_ai_enterprise_phase2_6_db.py`. Rollback: flags off; `alembic downgrade 346` (drops tables 347-348).

- **Phase 2 (foundation built):** `ai_spec_cache_v1`, `ai_analytical_query_v1`, `ai_diagnostic_advisor_v1`; `semantic/analytical_query_spec.py`, `spec_cache.py` (exact-key Redis), `cache_outbox.py` + migration 347, `diagnostic_advisor.py`, agent tool `run_analytical_query`. Not yet: ERP writers calling `bump_module_version`; DuckDB OLAP; date/filter args are echoed, not yet pushed into metric compute functions.
- **Phase 3 (foundation built):** `ai_predictive_forecast_v1`; `predictive/cash_ladder.py` (committed / scheduled / statistical labels over the MFG cash requirement), `statsforecast_worker.py` (Celery task `ai.statsforecast_daily`, no beat entry yet; skips if StatsForecast is not installed; series = daily token usage, cash series is a later plug-in), tool `get_cash_ladder`.
- **Phase 4 (foundation built):** `ai_whatif_v1`, `ai_ortools_v1`; `decision/whatif_simulator.py`, `ortools_optimizer.py` (Unavailable when OR-Tools missing), `sec08.py`; tools `run_whatif_scenario`, `run_bounded_optimize`. OR-Tools is not in requirements.
- **Phase 5 (foundation built, API only):** `ai_proactive_monitors_v1`, `ai_exec_briefing_v1`, `ai_decision_lifecycle_v1`; `proactive/monitors.py`, `briefing.py`, `decision/lifecycle.py` + migration 348 (`ai_decision_cases`); routes under `/api/v1/ai-tool/enterprise/*`. No frontend card yet (Settings switches only).
- **Phase 6 (foundation built):** `ai_token_invoice_v1`; `billing/token_invoice.py` (admin JSON/CSV), `ops/circuit_breaker.py` (settings `AI_CIRCUIT_BREAKER_ENABLED` default false, wired into `openrouter_chat_completion` when `log_context` carries `tenant_id`), `ops/offline.py` (`offline_ai_ready()`), admin `/ai-tool/enterprise/ops/summary`, CI step `pytest tests/ai/benchmark -q` in `.github/workflows/tests.yml`.

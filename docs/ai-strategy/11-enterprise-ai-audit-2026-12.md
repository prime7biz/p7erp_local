# 11 - Enterprise AI Audit, Capacity Assessment & Reuse Inventory (2026-12)

Part of the Prime7 AI strategy set. Index: [`AI_DEVELOPMENT_MASTER_PLAN.md`](AI_DEVELOPMENT_MASTER_PLAN.md).  
Companion documents: [`12-enterprise-ai-architecture.md`](12-enterprise-ai-architecture.md) | [`13-enterprise-ai-roadmap.md`](13-enterprise-ai-roadmap.md).

**Audit date:** 2026-12-04 (revised Phase Zero review package)  
**Live capacity snapshot:** 2026-12-03 ~22:54 UTC (read-only SSH; no live config or container changes)  
**Scope:** Repository AI stack, reusable ERP services, security/tenancy, and measured Hetzner Docker capacity.  
**Status:** Phase Zero documentation only. Application code and live `.env` are **frozen** until this package is reviewed and approved.

---

## 0. Operational Status Note (Transparent Freeze)

| Item | State as of audit |
|---|---|
| Primary model (approved target) | `google/gemini-3.8-flash` via OpenRouter |
| Live `.env` today | `OPENROUTER_MODEL=google/gemini-2.5-flash-lite`, `AI_AGENT_MODEL=google/gemini-2.5-flash-lite`, `AI_AGENT_ALLOW_FREE_MODEL=false` — **not changed in this Phase Zero step** |
| Local uncommitted Phase 1 work | Exists in the working tree (tool pruning, parallel reads, Instant Answer Box, KPI tools, UI blocks). **Paused / not expanded** until Phase Zero sign-off |
| This document revision | Docs-only. No application code or production config edits |

---

## 1. Executive Summary

Prime7 ERP already has a substantial AI stack: multi-provider LLM gateway, OpenRouter agent tool loop (~45+ read-only tools), hybrid `pgvector` + keyword RAG, governed exception agents, MFG Intelligence (Phases 1–5), document extraction, and a global frontend AI drawer.

It is **not** yet a universal company-aware virtual assistant. The gaps are mainly **architecture, configuration, tool coverage, cache correctness, financial accuracy gates, and UX** — not a missing model.

Verified weaknesses:

1. Agent mode is **OFF by default** (`ai_agent_mode_enabled`).
2. Historically the default OpenRouter model was a `:free` slug; agent mode refuses `:free` unless explicitly allowed. Live is currently pinned to `flash-lite` pending approval to switch to `gemini-2.5-flash`.
3. When agent mode runs, the loop historically sent **all tool schemas**, ran tools **sequentially**, and dumped large JSON into the prompt (efficiency upgrades are designed in doc 12 / Release 1).
4. Many authoritative ERP calculators (valuation, AR/AP, salary cost, capacity, LC exposure, MIS) were not wrapped as agent tools.
5. No central Metric Registry / AnalyticalQuerySpec; no durable cache invalidation; no management decision outcome loop.
6. Chat UX is mostly Markdown; structured provenance and charts are incomplete.

---

## 2. Current AI Infrastructure Audit (Verified in Code)

### 2.1 Request flow (chat assistant)

`POST /api/v1/ai-tool/sessions/{id}/messages` → `service.py:process_prompt`:

1. Rate limit + optional daily quota.
2. Tenant verification + `require_ai_access`.
3. Optional screen context (`screen_context.py`).
4. Prompt screening (`guardrails.py`) + persist user message.
5. Keyword intent (`intents.py`).
6. If `ai_agent_mode_enabled` + ready agent model + budget OK → `agent/loop.py:run_agent`.
7. Else legacy keyword / triage / optional LLM rewrite path.

### 2.2 Providers & configuration

| Component | Location | Current state |
|---|---|---|
| OpenRouter client | `llm_provider/openrouter_client.py` | Primary chat + agent provider |
| Repo default model | `config.py` / compose defaults | Moving target in local work; **approved primary = `google/gemini-3.8-flash`** |
| Live model | Server `.env` | `google/gemini-2.5-flash-lite` (frozen until sign-off) |
| `:free` models | `AI_AGENT_ALLOW_FREE_MODEL` | `false` on live; must stay prohibited for tenant data |
| Ollama | `ollama_provider.py` | Local fallback (`gemma2:2b…`) present on live |
| Streaming | `ai_chat_streaming_v1` | Strict OFF |
| Response cache | `ai_chat_response_cache_v1` | Strict OFF; legacy rewrite / zero-tool only — **not** analytical semantic cache |
| Usage ledger | `AiUsageLog` | Agent success path meters; failed-run metering is a Release 1 hard requirement |

### 2.3 Memory, RAG, workers

- Conversation history: last ~10 messages; no rolling summary yet.
- RAG: `AiEmbeddingChunk` Vector(384); hybrid RRF; scanned PDFs rejected without OCR.
- Celery: governed AI scans, MFG predictive, embedding reindex, weekly reports, knowledge embed; forecast/task workers still thin/placeholder in places.

### 2.4 Feature flags (strict OFF unless noted)

Default ON examples: `ai_exception_agents_enabled`, `ai_dashboard_cards_enabled`, `voucher_entry_assist_enabled`.  
Strict OFF examples: `ai_agent_mode_enabled`, streaming, response cache, knowledge upload, unified approvals, most predictive / finance AI flags.

---

## 3. Root-Cause Analysis

| Symptom | Root cause | Class |
|---|---|---|
| Weak company answers | Agent OFF; free/wrong model historically | Config + architecture |
| High latency / token cost | Full tool dump, sequential tools, large payloads, no fast path | Architecture |
| Missing valuation / aging / payroll / capacity answers | Calculators not wrapped | Missing tools |
| Inconsistent numbers across screens | No Metric Registry / AnalyticalQuerySpec | Architecture |
| Stale-cache risk if Redis-only versioning | Post-commit `INCR` alone is not transactional | Cache design |
| Weak CEO cross-module reasoning | Over-aggressive domain pruning without discovery | Orchestration |
| Text-wall UX | Markdown-first chat; charts siloed | Frontend |
| No closed-loop “did AI help?” | Recommendations stop at notify | Product gap |

---

## 4. Hetzner Live Capacity Audit (Read-Only)

**Host:** `188.245.156.127` · Path: `/home/primeadmin/p7erp_local` · Compose: `docker-compose.prod.yml`  
**Image tag observed:** `prime7biz/p7erp-backend:v1.32.2` (backend/worker/beat healthy)

### 4.1 Host resources

| Metric | Measured value | Headroom note |
|---|---|---|
| CPU | 4 × AMD EPYC-Genoa (KVM), 1 thread/core | Small VPS; keep heavy analytics off the request path |
| Load average | 0.09 / 0.11 / 0.12 | Idle at snapshot |
| RAM | 7.6 GiB total; ~2.9 GiB used; ~4.7 GiB available | **No swap configured** |
| Disk `/` | 150G · 47G used · 98G free (33%) | Comfortable for Parquet snapshots if capped |

### 4.2 Container resource use (docker stats)

| Container | CPU % | Memory | Limit |
|---|---|---|---|
| backend | ~0.5% | ~1.21 GiB | 2 GiB / 2.0 CPU |
| worker | ~0.2% | ~241 MiB | 1 GiB / 1.0 CPU |
| beat | ~0% | ~141 MiB | 256 MiB / 0.5 CPU |
| postgres | ~0% | ~339 MiB | host (no hard mem_limit in compose snippet) |
| redis | ~5% burst | ~6 MiB | host |
| ollama | ~0% | ~131 MiB | host |
| frontend / admin | ~0% | ~5 MiB each | Nginx static |

Compose limits (repo): backend `cpus: 2.0` / `memory: 2048M`; worker `1.0` / `1024M`; beat `0.5` / `256M`. Worker concurrency live: **2** (`CELERY_CONCURRENCY` default), `max-tasks-per-child=200`, soft/hard time limits 3300/3600s.

### 4.3 PostgreSQL

| Metric | Value |
|---|---|
| `max_connections` | 100 |
| Active connections (snapshot) | 10 total (1 active, 4 idle, 5 other/null) |
| Database size | **478 MB** |
| `pg_stat_statements` | **enabled** |

### 4.4 Redis

| Metric | Value |
|---|---|
| used_memory | ~1.87 MB (peak ~2.08 MB) |
| maxmemory | **0 (unlimited)** |
| maxmemory_policy | `noeviction` |
| Role today | Celery broker + app cache; **not** yet analytical version bus |

### 4.5 API health

- `/health` → healthy (`api`, `database`, `redis`); latency ~**1.8–1.9 ms** on localhost.
- Version reported: `v1.32.2`.

### 4.6 Capacity verdict for AI expansion

| Workload class | Fit on this host? | Required controls before enable |
|---|---|---|
| Release 1 (Flash agent, Instant Answer, tool wrap, streaming, billing ledger) | **Yes** — within current CPU/RAM if concurrency capped | Keep `AI_AGENT_MAX_CONCURRENT`, step/tool/timeouts; no new heavy libs |
| DuckDB / Parquet nightly snapshots | **Conditional** | Dedicated low-priority Celery queue, disk quota, job concurrency 1, CPU/mem soft limits, never on OLTP request path |
| FastEmbed ONNX + OCR | **Conditional** | Benchmark peak RSS alone and with worker; prefer worker-only; kill switch |
| StatsForecast / OR-Tools | **Conditional** | Nightly / on-demand queue; hard wall-clock; degrade to deterministic ladder if busy |
| Extra cloud / GPU server | **Not justified** by current load | Revisit only if capacity tests fail under concurrent users |

**Hard rule:** AI analytics must not degrade ordinary ERP voucher/stock/payroll latency. Prefer graceful degradation (skip / delay analytics jobs) over buying GPU or a second cloud host.

---

## 5. ERP Module & Reusable Service Inventory

### 5.1 Already wrapped (`AGENT_TOOLS` — samples)

Search/records, dashboard, inventory snapshot/shortages, production summary/issues, floor board, finance statement summary, financial summary, scorecards, MFG cost/cash/predictive tools, quotations, commercial search, HR employee ops summary, notes/help/tutorials, etc.

### 5.2 High-value services to wrap / register (priority)

| Domain | Authoritative service | Metric / output | Gate |
|---|---|---|---|
| Finance | `statements/ar_ap_due_service.py` | Debtors/creditors due | finance AI + access |
| Finance | `party_ledger_service.py` | Aging / overdue | finance |
| Finance | `exposure_service.py` | LC / BTB maturity | finance |
| Finance | `budget_vs_actual_service.py`, statements P&L/BS/TB | Official statements | finance |
| Inventory | `stock_report_queries.stock_valuation_totals` / valuation services | Stock value | inventory |
| Production | `mfg_intelligence/capacity_service.py` | Corrected capacity | production planning |
| HR | `hr/salary_cost_service.py` | Monthly salary bill | **payroll fail-closed** |
| Merch | `customers/customer_360_service.py` | Customer 360 | merch |
| Cash | `mfg_intelligence/cash_requirement_service.py` | Cash ladder | finance gate |

AI must **call** these services. It must never invent balances, payroll, valuation, or statement lines.

---

## 6. Reuse vs Build Justification

| Existing asset | Decision | Why / business value |
|---|---|---|
| `ai_tool/agent/loop.py` + `catalog.py` | **Improve** | Fastest path to company Q&A without a second agent platform |
| `erp_tools/registry.py` / `ErpToolSpec` | **Extend** | One allowlist for agent/MCP/keyword surfaces |
| `AiUsageLog` | **Extend** | Separate token billing + reconciliation |
| `AiSystemTask` + unified approvals + notifications | **Reuse** | Management decision lifecycle without new workflow engine |
| `AiPredictionLog` | **Reuse/extend** | Forecast backtest & recommendation outcome measurement |
| `governed_ai/` + merch alert engine | **Unify** | Proactive risks without alert storms |
| `mfg_intelligence/` Phases 1–5 | **Wrap, do not fork** | Capacity, cash, readiness, predictions already coded |
| Finance statements / valuation / salary cost | **Registry sources** | 100% numerical parity with ERP screens |
| `ai_extract/` | **Keep + OCR later** | Document autofill stays stateless |
| `response_cache.py` | **Replace/extend design** | Need spec-validated semantic cache + durable invalidation |
| DuckDB / FastEmbed / OCR / StatsForecast / OR-Tools | **Build later (Phase 2+)** | Only after capacity benchmarks; measurable value = cheaper aggregates, local OCR, calibrated forecasts, optimization |

**New components that are necessary (and why):**

| New component | Why necessary | Measurable value |
|---|---|---|
| Metric Registry + Instant Answer | 40–50% of questions are factual KPIs | 0 tokens, sub-second answers, identical to ERP |
| Spec-validated semantic cache + outbox invalidation | Prevent wrong/stale financial answers | Zero silent stale P&L; fewer LLM calls |
| AnalyticalQuerySpec engine | Open-ended analytics without N hardcoded tools | Flexible CEO questions without raw SQL |
| Domain discovery (`expand_domain_tools`) | Pruning must not blind cross-module investigations | Better executive answers without dumping 80 tools |
| Management decision lifecycle | Close the loop from advice → action → outcome | Prove AI recommendations improve the business |
| Technical resource safeguards + billing ledger fields | Unlimited commercial entitlement ≠ unlimited infra | Protect host; fair invoices; no double-charge |

---

## 7. Data Availability & Honesty Rules

| Need | Data readiness | Honesty rule |
|---|---|---|
| GL / statements / AR/AP | Strong | Numbers only from statement services |
| Order / merch chain | Strong; some commercial FKs nullable | Report unlinked MSC/BTB instead of inventing links |
| Production | Moderate–strong | Capacity `UNKNOWN` stays unknown — never fake SMV/shift |
| Cash forecast | Moderate–strong | Separate committed vs scheduled vs statistical; disclose assumptions |
| Inventory | Strong | Valuation from FIFO/standard services only |
| HR/payroll | Strong | Fail-closed; never send raw NID/bank/individual salary lines externally |
| SOP / scanned docs | Weak until OCR | Refuse “found in document” without retrieved chunk |

---

## 8. Security & Tenancy Assessment

**Strengths:** session-bound `tenant_id`, dual AI safety + module gates, fail-closed finance/HR/payroll keys, read-only agent surface, tenant RAG filters, audit logs.

**Must-fix before expansion:**

| Priority | Gap | Mitigation |
|---|---|---|
| P0 | Primary model must be `gemini-2.5-flash` for Release 1 | Update defaults + live `.env` **after** Phase Zero approval |
| P0 | `:free` models for tenant data | Keep disallow |
| P0 | Failed agent runs may skip metering | Persist every outcome to `AiUsageLog` |
| P0 | Fabricated financial figures | 100% ERP parity gate (doc 12 §3) |
| P1 | OpenRouter privacy / retention | `data_collection: deny` + field minimization (doc 12 §12) |
| P1 | Process-local circuit breaker | Move to Redis |
| P1 | Semantic cache without query-spec equality | Spec validation + permission re-check |
| P2 | SEC-08 maker-checker / MCP hard bind | Before any write autonomy |

---

## 9. Pre-Change Performance Baseline Spec (Measure Before Phase 1)

Capture on pilot tenant(s) before Release 1 enablement (p50 / p95 / p99):

| Metric | How |
|---|---|
| Cost per successful task (USD) | `AiUsageLog` + price JSON |
| Input / output / reasoning tokens | Provider usage |
| Model calls per task | Agent step count |
| Tool-call success rate | `AiToolInvocation` |
| Time to first visible response (TTFR) | Client instrumentation |
| Time to first answer token (TTFT) | SSE stream |
| Total completion latency | End-to-end |
| DB execution time in tools | Statement timeouts / spans |
| Host CPU / RAM during suite | `docker stats` + host `free` |
| Customer satisfaction (pilot) | Explicit thumbs / feedback |

Categories must be measured **separately**: instant deterministic, cached analytical, ordinary chat, complex executive investigation. Do **not** claim a single sub-200 ms or sub-1.5 s SLA for all categories.

---

## 10. References

- Architecture (revised): [`12-enterprise-ai-architecture.md`](12-enterprise-ai-architecture.md)
- Roadmap / Release 1 / benchmark: [`13-enterprise-ai-roadmap.md`](13-enterprise-ai-roadmap.md)
- Deploy / backup: `docs/DEPLOYMENT_PROCESS.md`, `docs/erp-modernization/BACKUP_RESTORE_RUNBOOK.md`

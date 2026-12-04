# 12 - Enterprise AI Architecture (Revised Phase Zero)

Part of the Prime7 AI strategy set. Index: [`AI_DEVELOPMENT_MASTER_PLAN.md`](AI_DEVELOPMENT_MASTER_PLAN.md).  
Audit: [`11-enterprise-ai-audit-2026-12.md`](11-enterprise-ai-audit-2026-12.md) | Roadmap: [`13-enterprise-ai-roadmap.md`](13-enterprise-ai-roadmap.md).

**Design date:** 2026-12-04 (revised after architecture review)  
**Primary LLM:** `google/gemini-3.8-flash` via OpenRouter (no `:free` models for tenant data)  
**Optional secondary:** `google/gemini-2.5-flash-lite` for low-complexity classification / formatting **only after** benchmark parity on those tasks  
**Hosting:** Existing Hetzner Docker stack. No GPU. No second cloud server unless capacity tests force it.

---

## 1. Architectural Philosophy

1. **Deterministic math in code; reasoning and communication in the LLM.** Gemini never invents balances, payroll, costing, stock values, or statement lines.
2. **Universal company-aware assistant.** Users may ask any legitimate question about data they are authorized to see — open-ended investigations, follow-ups, multi-module reasoning, predictions, recommendations, and decision support. Instant Answer is a **fast path**, not an intent ceiling.
3. **Google-style precomputation and smart caching** with **spec-validated** cache hits and **durable** invalidation — not embedding similarity alone.
4. **Standalone self-reliance** for analytics (DuckDB, FastEmbed, OCR, StatsForecast, OR-Tools) only after Hetzner capacity gates pass.
5. **Provider independence** via `llm_provider/`.
6. **Security & financial integrity first:** tenant isolation, fail-closed finance/HR/payroll, zero raw AI SQL, 100% ERP numerical parity for deterministic figures, seven-class provenance on every response.

---

## 2. Vision: Universal Virtual Assistant (Not a Report Catalog)

Authorized users must be able to ask questions such as:

- Tell me everything important happening in my company today.
- Why is profitability decreasing?
- Which department is performing poorly? Where are we losing money?
- Which buyers are profitable and which are not?
- Can we meet salary and banking obligations next month?
- Which orders are likely to miss shipment? What should management do immediately?
- Biggest risks / overlooked opportunities / how to improve profitability over six months?

The system must support:

- Open-ended investigation and multi-turn follow-up
- Cross-module evidence gathering
- Predictive results with uncertainty disclosure
- Recommendations with verified causes vs correlations vs hypotheses
- Interactive decision support (What-If later phases)
- Management decision tracking (propose → approve → assign → measure outcome)

**Hard-coded intents and Instant Answer KPIs accelerate common facts; they do not replace flexible natural-language intelligence powered by Gemini 2.5 Flash + tools + AnalyticalQuerySpec.**

---

## 3. Financial & Factual Accuracy Standard (100%)

### 3.1 Deterministic business figures

All of the following must match authoritative ERP calculations/records at **100% accuracy** within defined rounding and currency rules:

Bank and cash balances; ledger balances; trial balance; P&L; balance sheet; AR; AP; salary and payroll; inventory balances and valuation; LC exposure and maturity; order quantity; production quantity; financial and operational KPIs registered in the Metric Registry.

- The AI **retrieves** calculated values from verified services.
- The AI **must not** independently regenerate authoritative financial math.
- Any fabricated company figure or material discrepancy is a **release-blocking defect**.

### 3.2 Forecasts (separate evaluation)

Forecasts are **not** held to 100% point accuracy. They require:

- Statistical metrics (MAE / MAPE / coverage of intervals)
- Historical backtesting per tenant
- Explicit methodology, assumptions, horizon, data sufficiency, uncertainty, and `calculated_at`

---

## 4. Target System Architecture

```mermaid
flowchart TD
    uiEntry["Global Drawer, Screen Copilots, Ctrl+K, Mobile"] --> gateway["AI Gateway: Auth, Tenant, Rate Limits, Concurrency, Privacy Policy, Billing Ledger"]
    gateway --> layer1["Fast Path: Instant Answer + Spec-Validated Cache"]
    layer1 -->|"Exact Spec Hit"| respEnvelope["Typed Envelope: 7-Class Provenance + Backend-Bound Numbers + UI Blocks"]
    layer1 -->|"Miss / Open-Ended / Uncertain Financial"| orch["Orchestrator: Gemini 2.5 Flash + Tool Prune + Domain Discovery + Parallel Reads"]
    orch --> semantic["Metric Registry + AnalyticalQuerySpec"]
    orch --> toolReg["Unified Read-Only Tool Registry + Tenant RAG"]
    orch --> cpuEngines["Phase 2+ CPU Engines gated by capacity audit"]
    semantic --> verCache["Durable Version Bus: Outbox + Redis Mirror + TTL"]
    verCache --> erpSvc["Authoritative ERP Services"]
    toolReg --> erpSvc
    orch --> llmProv["Provider Gateway: OpenRouter Flash / optional Flash-Lite / Ollama / future vLLM"]
    orch --> respEnvelope
    respEnvelope --> decisionLoop["Management Decision Lifecycle"]
    erpWrites["Committed ERP Writes"] -->|"Outbox + Retry + Reconcile"| verCache
    gateway --> telemetry["Idempotent Usage Ledger"]
```

---

## 5. Model Selection

| Role | Model | Allowed uses |
|---|---|---|
| **Primary** | `google/gemini-3.8-flash` | NLU, multi-step tools, cross-module analysis, diagnostics, recommendations, executive intelligence, English / Bengali / Banglish |
| **Optional secondary** | `google/gemini-2.5-flash-lite` | Low-complexity classification, formatting, routine rewrites — **only if** benchmark quality holds |
| **Forbidden for tenant ERP data** | Any `:free` OpenRouter model | — |
| **Offline / outage** | Deterministic Zero-LLM core + optional Ollama | Metrics, caches, forecasts, alerts without OpenRouter |

Provider-independent architecture is retained (`llm_provider/`). Switching models is a config change after review — not a rewrite.

---

## 6. Four-Layer Speed & Cost Engine (Corrected)

Performance and cost percentages below are **targets**, not guarantees. Measure against the baseline in doc 11 §9.

### Layer 1 — Zero-Token Instant Answer Box

- Deterministic matcher (aliases EN/BN, entity extract) for high-frequency factual KPIs.
- Calls Metric Registry → authoritative service → structured KPI/table/sources.
- **0 LLM tokens.** Latency target category: instant deterministic (measure p50/p95/p99; do not promise <200 ms for all hosts/tenants).

### Layer 2 — Background ERP snapshots (Celery)

- Precompute cash ladders, risk scores, scorecards, briefing packets, anomaly lists.
- Snapshots expose: `source_cutoff`, `snapshot_at`, `freshness_status` (`FRESH` | `STALE` | `UNKNOWN`).
- Critical live balances: if freshness not guaranteed, **verify against authoritative live services** before answering.

### Layer 3 — Spec-validated semantic / analytical cache (not embedding-only)

A cache hit is valid **only if all** of the following match (or are explicitly compatible):

- Tenant id  
- User permission fingerprint (re-validated at serve time)  
- Business intent / metric identifier  
- Business entities  
- **Resolved** absolute date range (expand “today / yesterday / this month / last month” **before** lookup)  
- Accounting period, currency, units  
- Filters, grouping, business settings  
- Relevant **multi-module** data versions (not a single module counter when the answer spans modules)  
- Metric definition version + response schema version  

Embedding similarity may **propose** candidates; it may **never alone** authorize a hit.  
Uncertain matches for critical financial/accounting information → **authoritative recalculation**.  
Adversarial tests required: similar wording, different entities/periods/metrics/permissions.

### Layer 3b — Durable invalidation (transactional)

Do **not** claim zero stale data solely because Redis was incremented after a write.

Design:

1. On successful DB commit of relevant ERP writes, insert an **outbox / durable version event** (same transaction or transactional outbox pattern).
2. A publisher mirrors versions to Redis (`p7:ver:{tenant}:{module}`) with retry.
3. Reconciliation job repairs Redis vs durable store.
4. Bounded TTLs on all AI caches as a safety net.
5. Handle: failed Redis updates, concurrent writes, rollbacks, bulk imports, backdated transactions, voucher corrections/reversals, payroll recalculation, period reopen, permission changes, cross-module dependencies, background job failures.

### Layer 4 — When Gemini 2.5 Flash runs

1. **Permission tool pruning** (drop unauthorized tools).  
2. **Domain packs** for focus (8–15 tools typical) **plus** controlled **`expand_domain_tools`** discovery so CEO/profitability questions can pull finance + production + merch + commercial + inventory + HR.  
3. **Parallel independent reads** (bounded; separate RLS sessions).  
4. **Split payload:** `llm_summary` to the model; `ui_blocks` to the UI (no burning table rows as tokens).  
5. Prompt prefix caching friendly ordering.  
6. True SSE streaming + progress events.  
7. Rolling thread summary for long investigations.

---

## 7. Business Semantic Layer

### 7.1 Metric Registry

Canonical definitions shared by chat, dashboards, briefings:

- `metric_id`, EN/BN aliases, definition, authoritative Python callable  
- Dimensions/filters, currency/unit, period rules, permission keys  
- Cache dependency modules, definition version, freshness rule  

### 7.2 AnalyticalQuerySpec (universal analytical engine)

Flexible validated query language over approved datasets — **never** unrestricted model SQL:

- Dynamic filter, group, aggregate, rank, date ranges  
- Entity relationships, multi-period compare, drill-down  
- Financial dimensions, derived metrics, controlled analytical joins  

Execution constraints: dataset permissions, approved relationships only, read-only, row caps, `statement_timeout`, tenant injection. DuckDB/Parquet optional Phase 2+ for heavy OLAP.

### 7.3 Cross-module entity graph

Buyer → Inquiry → Quotation → Style/BOM → Order → PI → MSC/LC → BTB → PO → GRN → Production → Shipment → Realization → GL; HR feeds production and GL. Nullable commercial FKs are reported as gaps, not invented links.

---

## 8. Orchestration: Complex Cross-Module Reasoning

Dynamic pruning is approved **with** discovery:

| Mechanism | Behavior |
|---|---|
| Domain discovery | Model or planner may request additional domain packs with reason |
| Dependency-aware parallel execution | Independent reads concurrent; dependent reads sequenced |
| Structured task planning | Break CEO questions into evidence steps |
| Progressive evidence | Partial results allowed; missing essentials trigger clarification |
| Controlled follow-ups | Extra tool rounds within step/time/token budgets |
| Final evidence validation | Numbers in the answer must bind to tool/registry outputs |

Do not restrict executive questions to an artificially narrow tool set.

---

## 9. Predictive & Decision Intelligence

### 9.1 Cash / forward projections (deterministic first)

Before heavy statistical models, extend deterministic ladders:

Opening cash/bank; expected export proceeds; historical buyer payment behavior; scheduled LC maturities; supplier obligations; loan repayments; interest; salary/payroll; taxes; committed opex.

**Separate** committed transactions, scheduled obligations, and statistical assumptions to prevent double counting.

Every forecast discloses: underlying data, methodology, assumptions, horizon, data sufficiency, uncertainty, last calculation timestamp; tenant-specific backtesting.

### 9.2 Recommendations

Separate **Verified Causes** (with record links), **Observed Correlations**, and **Hypotheses**.  
When financial impact is estimated, show calculation method and uncertainty.  
Never present unsupported recommendations as guaranteed improvements.

### 9.3 Management decision tracking (10-step lifecycle)

Reuse `AiSystemTask`, unified approvals, notifications, and `AiPredictionLog`:

1. AI detects problem/opportunity  
2. Presents evidence  
3. Proposes corrective action(s)  
4. Authorized user reviews  
5. Accept / modify / reject  
6. Assign responsible person/department  
7. Set deadline  
8. Track progress  
9. Measure actual business outcomes  
10. Compare expected vs actual  

**Never** autonomously execute sensitive financial or operational decisions.

---

## 10. Standalone CPU Stack (Phase 2+, capacity-gated)

| Capability | Tech | Gate |
|---|---|---|
| OLAP / What-If | DuckDB + Parquet | Capacity benchmark + dedicated queue |
| Embeddings | FastEmbed ONNX + pgvector | Peak RSS test |
| OCR | PyMuPDF / RapidOCR / Tesseract eng+ben | Worker-only |
| Forecast | StatsForecast + sklearn | Nightly; backtest required |
| Optimize | OR-Tools | Bounded CPU; explain constraints |

All optional packages stay in `requirements-ai.txt` with lazy imports. No GPU purchase in plan.

---

## 11. Structured Response Envelope (7 provenance classes)

Every structured AI response must distinguish:

1. **Verified actual**  
2. **Deterministically calculated**  
3. **Estimated**  
4. **Forecast**  
5. **Hypothetical scenario**  
6. **Recommendation**  
7. **Unavailable**  

Rules:

- Critical numeric values are **bound to validated backend results** (ids / fact keys).  
- Gemini explains and interprets; it must not silently replace authoritative values.  
- Include record references, date ranges, currencies, units, data freshness.  
- Deep links are `/app/...` only and remain subject to the user's permissions.

UI blocks: `kpi_strip`, `data_table`, `chart`, `risk_cards`, `simulation_card`, `diagnostic_breakdown`, `sources` / citations — React-rendered, never raw AI HTML/JS.

---

## 12. External Provider Privacy

Using an OpenRouter API key alone does **not** guarantee enterprise privacy.

Required controls:

- Tenant-configurable AI data policies (including zero-egress / Ollama-only tenants)  
- Approved upstream provider routing  
- Prefer provider settings that deny training / retention where available (e.g. OpenRouter `data_collection: deny` or equivalent)  
- Sensitive-field minimization and allowlist projection before egress  
- PII redaction; secret filtering; payroll and document confidentiality  
- Prompt-injection protection (`ai_untrusted_tool_data_v1` and stronger)  
- Secure conversation logging and retention controls  

The primary model receives only the **minimum** business information needed for the authorized task.

---

## 13. Token Billing vs Technical Safeguards

Commercial policy may allow generous / unlimited **subscription entitlements**, but the platform must still enforce **technical** limits:

- Per-request token limits  
- Max orchestration steps / tool calls  
- Request timeouts  
- Per-user rate limits  
- Per-tenant concurrency limits  
- Configurable spending thresholds + admin alerts  
- Usage anomaly detection  
- Provider emergency spending limits  
- Distributed circuit breakers  

Ledger must distinguish: actual provider cost, estimated cost, customer-billable usage, non-billable internal ops, failed requests, retries, cache hits, zero-token operations — with idempotent records and reconciliation.  
**Do not** auto-invoice failed/incomplete tasks without an explicit commercial policy (see roadmap).

---

## 14. Ambient UX (summary)

Global drawer, expanded screen copilots, bilingual EN/BN, mobile quick-ask, progressive streaming, Excel/PDF export of verified tables (permission-gated). Details and sequencing live in Release 1 / later phases in doc 13.

---

## 15. Existing Functionality Reuse Plan

| Subsystem | Decision |
|---|---|
| Agent loop + catalog | Keep; Flash primary; prune + discover + parallel + split payload |
| ErpToolSpec registry | Single allowlist |
| AiUsageLog | Extend for billing classes + failed runs |
| AiSystemTask + approvals + notifications | Decision lifecycle |
| AiPredictionLog | Forecast + outcome measurement |
| governed_ai + alert engine | Proactive intelligence |
| mfg_intelligence / finance statements / valuation / salary cost | Authoritative sources |
| ai_extract | Keep; OCR later |
| ollama / vllm providers | Offline / future path |

# AI pilot rollout checklist (one manufacturer tenant)

Use this before turning AI Wave 0 / early Wave 1–2 flags on for a **single** pilot tenant (recommended: Lakhsma demo company code `LAKH806201`). Do not enable company-wide until the five success metrics below stay green for at least one week.

## Before flip

1. Confirm staging/local Docker is healthy (`docker compose up`, login, open AI Tools).
2. Confirm live/pilot `.env` already has model keys the tenant needs (`OPENROUTER_*` / `AI_AGENT_MODEL`, optional `GEMINI_*` for extract). Do **not** invent new secrets in code.
3. Confirm the pilot tenant admin can open **Settings → Configuration → More**.
4. Export a short baseline: open merch alerts count, AI audit log empty or noted, no open CAPA caused by AI (there should be none — AI never posts).

## Flag set for pilot (strict `true` only; leave everything else OFF)

Turn these on **only** for the pilot tenant (Settings or DB `tenants.feature_flags`). Keep `ai_agent_budget_charge_v1` **OFF** until failed agent runs are charged.

| Flag | Why |
|------|-----|
| `ai_agent_mode_enabled` | Ask AI drawer, Ctrl+K Ask AI, PO/BTB chips |
| `ai_untrusted_tool_data_v1` | Mask bank/identity/salary in tool payloads |
| `ai_chat_suggestions_v1` | Next-step chips after answers |
| `ai_chat_streaming_v1` | Faster-feeling chat (optional) |
| `ai_chat_response_cache_v1` | Optional rewrite cache |
| `ai_exception_agents_enabled` | Exception agents + owner brief (confirm-first) |
| `ai_dashboard_cards_enabled` | Ask-a-metric cards |
| `ai_unified_approvals_enabled` | Unified Approvals inbox (optional) |
| `voucher_entry_assist_enabled` | Voucher entry hints (if not already on for the tenant) |
| `daily_executive_brief_v1` | Daily counts brief (optional; keep `daily_brief_llm_v1` OFF at first) |

Extract permissions (`ai.pi_extract`, `ai.lc_extract`, `ai.shipping_extract`) are role keys, not feature flags — grant only to the pilot commercial/inventory users who will test review-then-apply.

## Smoke script (same day)

1. **Ask AI chip** — Purchase Orders → Actions → Ask AI about this PO; BTB LCs → Ask AI about this BTB LC. Confirm screen context label and no write.
2. **Ctrl+K Ask AI** — open a record page, Ask AI with “summarize this”.
3. **PI / BTB / GRN extract** — upload a sample PDF, review fields, apply one field, save only via the normal Save/Create button.
4. **Exception agent** — open Automation, run or view findings, Confirm/Dismiss only (no auto email).
5. **Voucher assist** — open voucher create/detail; hints only; post still requires normal finance flow.

## Five pilot success metrics (track weekly)

| # | Metric | Target |
|---|--------|--------|
| 1 | Extract applies (user applied ≥1 field) | ≥ 5 real docs / week without a wrong auto-save incident |
| 2 | Screen-context Ask AI sessions (PO/BTB/order) | ≥ 10 sessions / week; zero cross-tenant leaks |
| 3 | Governed confirm / dismiss count | Confirm and dismiss both used; no silent auto-apply |
| 4 | Posting incidents caused by AI | **Zero** (no voucher/GRN/payroll/LC auto-post) |
| 5 | Daily brief opens (if flag on) | Brief opens ≥ 3 days / week; numbers match ERP counts |

## Rollback

Set the pilot flags above back to absent/`false` on that tenant only. No migration required for this checklist. Extract UIs remain but refuse without permission / provider.

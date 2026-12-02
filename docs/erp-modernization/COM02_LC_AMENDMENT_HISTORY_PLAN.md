# COM-02 — Export LC / Master Contract amendment history (detailed plan)

**Status:** Plan only (not implemented in this pass).  
**Mode when building:** CRITICAL (commercial money fields, tenant isolation, audit).  
**Gap evidence:** `docs/erp-modernization/GAP_ANALYSIS.md` COM-02; `commercial/router.py` `update_master_contract` overwrites `amount`, `expiry_date`, `status`, etc. with no history rows.  
**Related:** BACKLOG E4.3; UPGRADE_ROADMAP Phase commercial amendments; MER-03 (order amendments) is a sibling, not in this plan’s first slice.

---

## 1. Problem

Today a PATCH on a master contract / export LC updates header fields in place. Banks and auditors lose the sequence of value and expiry changes. Exposure and LC Performance only see the latest header, with no way to explain “what changed when.”

## 2. Goal / non-goals

**Goal:** Every material change to amount, currency, expiry, status, LC number, advising bank, buyer, or bank name creates an immutable amendment row; header always shows the latest effective values; UI and API can list history.

**Non-goals (this slice):**

- Full export-bill realization (COM-04)  
- BTB allocation redesign (COM-03)  
- Rewriting order amendments (MER-03) — document follow-up only  
- Auto-posting GL on LC open (already correctly absent)

## 3. Proposed data model (additive)

New table `master_contract_amendments` (name exact TBD to match project style):

| Column | Type | Notes |
|--------|------|--------|
| id | PK | |
| tenant_id | FK tenants | NOT NULL, indexed; RLS policy in same migration |
| master_contract_id | FK | tenant-checked on every read/write |
| sequence_no | int | per-contract; start at 1; unique `(tenant_id, master_contract_id, sequence_no)` |
| effective_date | date | required; default today in tenant TZ |
| bank_reference | str nullable | amendment / bank advice ref |
| reason | text nullable | ≤ 2000 |
| changed_fields | JSON | `{ "amount": {"from": "...", "to": "..."}, ... }` decimal as strings |
| previous_snapshot | JSON | optional compact header snapshot before apply |
| created_by | user id | |
| created_at | timestamptz | |
| request_id | str nullable | idempotency for double-submit |

**Phased migrations (live-server safe):**

1. Add nullable table + RLS (no behavior change).  
2. On first write path: create amendment rows for future PATCHes; optional backfill sequence 0 = “as-of migration” snapshot (flagged `backfilled: true`).  
3. No DROP/rename of existing master_contract columns.

**Downgrade:** drop amendment table only after export; never drop MSC columns.

## 4. API / behavior

| Endpoint | Behavior |
|----------|----------|
| `PATCH /commercial/master-contracts/{id}` | Detect material field diffs; lock row `FOR UPDATE`; append amendment; apply header; `log_action`; commit. Idempotent if `request_id` replayed. |
| `GET /commercial/master-contracts/{id}/amendments` | Tenant-scoped list, newest first, paginated (`MAX_PAGE_SIZE`). |
| Optional `POST .../amendments` | Explicit amendment body (preferred for bank-driven changes) that applies header + history in one transaction. |

**Authorization:** reuse existing commercial edit permissions; never loosen. Cross-tenant id → 404.

**Money:** all amounts `Decimal` / decimal strings; never float.

## 5. Frontend

- Master contract detail: **Amendment history** panel (date, sequence, fields, bank ref, user).  
- Edit dialog: when amount/expiry/status change, require reason (+ optional bank ref).  
- LC Performance: link to contract; no score change required for COM-02 itself.  
- Tutorials: update commercial LC article per `tutorials-maintenance.mdc`.

## 6. Feature flag

`lc_amendment_history_v1` — strict `true`, default **OFF**, not in `DEFAULT_ON_FEATURE_FLAGS`.  
When OFF: keep current overwrite behavior **or** (safer) still write amendments silently — **decision needed before implement:** prefer write-always for audit integrity once table exists, UI gated by flag. Record owner choice in implementation PR.

## 7. Tests (required)

- Cross-tenant denial on GET/POST amendments  
- Permission denial  
- Validation (empty reason when material fields change, if required)  
- Idempotent re-submit with same `request_id`  
- Sequence uniqueness under concurrency (`FOR UPDATE` on contract)  
- Header equals latest amendment “to” values  
- RLS policy present (`test_rls_policies`)  
- Route inventory entry  

## 8. Acceptance criteria (from GAP_ANALYSIS)

1. Amendment records with sequence, field deltas, bank ref, effective date.  
2. Header reflects latest values.  
3. History report / API list available to authorized users.  
4. No silent overwrite without a row when flag/policy is on.

## 9. Rollback

1. Turn flag OFF (if UI gated).  
2. Export amendment rows.  
3. `alembic downgrade` to pre-amendment revision.  
4. `git revert` of feature commits.

## 10. Effort / sequencing

| Step | Estimate | Owner |
|------|----------|-------|
| Plan audit (plan-auditor) | short | Auto |
| Migration + model + service | 1–2 days | backend |
| Router + FE panel | 1 day | FE + BE |
| Tests + security review | 1 day | QA + security-auditor |

**Do not start coding until user confirms flag behavior (write-always vs flag-gated writes) and Premium review preference (default Auto).**

## 11. Evidence checklist for implementer

- [ ] Re-read `update_master_contract` current lines  
- [ ] Confirm MSC fields used by LC Performance / BTB cap  
- [ ] Confirm no unique constraint conflict with sequence  
- [ ] Add COM-02 regression to neighbouring commercial tests  

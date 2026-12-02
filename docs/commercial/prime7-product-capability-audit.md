# Prime7 product capability audit

**Audience:** Founder, sales, onboarding, and commercial packaging (including ChatGPT-assisted packaging).  
**Scope:** What Prime7 can do today for multi-tenant SaaS structure, buying houses, and factories — with readiness and verification levels.  
**Method:** Repository evidence (models, routers, frontend routes, tests, go-live docs). Local synthetic seeds (`LAKH*` demos, tutorial capture) are referenced where they exercise the same paths.  
**Date:** 2026-12-02  
**Status:** First full report at this path (no prior `docs/commercial/` file existed). Related engineering audits are linked rather than duplicated.

---

## How to read this report

| Label | Meaning |
|-------|---------|
| **READY** | Usable end-to-end in product today for the stated scope |
| **PARTIAL** | Works with workarounds, flags, or incomplete wiring |
| **GAP** | Not implemented as a first-class capability |
| **CODE** | Confirmed in application source |
| **TEST** | Covered by automated tests |
| **DOCS** | Confirmed in product/go-live docs or tutorials |
| **RUNTIME** | Needs a live walkthrough / UAT to advertise confidently |

**Commercial rules used here**

- Do **not** treat a company selector, factory label, or shared login as proof of group consolidation, intercompany, or cross-tenant collaboration.
- Distinguish **product capability** from **willingness to pay**. Do not finalize plan names, prices, or seat limits in this report.
- Public Starter / Growth / Enterprise copy lives in marketing (`frontend/src/data/marketing/pricingPlans.ts`); backend billing uses configurable `platform_plans`. Keep those layers separate.

**Related audits (do not replace)**

- Whole-product modernization: `docs/erp-modernization/` (`GAP_ANALYSIS.md`, `CURRENT_STATE.md`)
- Competitive matrix: `docs/erp-benchmark/P7_GAP_AND_ROADMAP.md`
- Tenant-type go-live: `docs/GO_LIVE_READINESS_BOTH_TENANT_TYPES.md`
- Merchandising: `MERCHANDISING_MODULE_AUDIT_REPORT.md`
- Manufacturing intelligence: `docs/manufacturing-intelligence/01-existing-system-audit.md`
- Order spine: `docs/ORDER_EXECUTION_SPINE.md`
- Trade SOP: `docs/TRADE_MODULE_SOP.md`

---

## 0. Product packaging snapshot (context)

Prime7 is a **multi-tenant SaaS ERP** for garment manufacturers and buying houses. Each customer company is one **tenant** with a unique **company code** used at login.

| Layer | What it controls | Evidence |
|-------|------------------|----------|
| Public marketing plans | Starter / Growth / Enterprise feature stories and user bands | `frontend/src/data/marketing/pricingPlans.ts`, `PricingPage.tsx` |
| Platform plans | Admin-configured `max_users`, storage/AI fields, Lemon Squeezy variants | `backend/app/models/platform_admin.py` (`PlatformPlan`, `TenantSubscription`) |
| Plan enforcement | User-cap block when `plan_enforcement_enabled=true` (default **off**) | `backend/app/common/plan_enforcer.py`, `backend/app/config.py` |
| Tenant feature flags | Modules and advanced packs on/off per company | `tenants.feature_flags`, `backend/app/common/tenant_feature_keys.py` |
| Settings presets | “Garment Manufacturer Starter”, “Buying House Merchandising”, etc. | `frontend/src/pages/settings/featurePresets.ts` |
| In-app pricing API | Stub returns `plan="trial"` / “Full access during trial” | `GET /settings/pricing` in `backend/app/modules/settings/router.py` |

**Implication for packaging:** Trial and “full modules” in Settings is **not** the same as public “core vs Growth” comparison tables. Treat public claims as **sales narrative** until platform plan rows and enforcement match them. **Verification:** CODE + DOCS. **Readiness for advertising seats/limits as product truth:** PARTIAL.

---

## 1. Multi-tenant SaaS and business structures

### 1.1 What each structure is in the application

| Concept | What it is today | Entity type | Belongs to |
|---------|------------------|-------------|------------|
| **Tenant** | One customer company / books / data boundary | Real table `tenants` | Platform |
| **Company code** | Unique login key (4 letters + 6 digits) | Field on `tenants` | Tenant |
| **Tenant type** | `manufacturer` \| `buying_house` \| `both` | Enum on `tenants` | Tenant |
| **Legal company** | **Same as the tenant** — no separate legal-entity table | N/A | — |
| **Branch** | String `branch_code` on vouchers (default `MAIN`) | Label / numbering dimension | Tenant books |
| **Buying office** | Not a site entity; expressed as `tenant_type=buying_house` or `both`, plus optional intermediary “buying house” parties for agents | Type + party master | Tenant |
| **Factory / site** | Optional free-text `factory_unit` on sewing lines (e.g. “Unit 2 — Gazipur”) | Label | Tenant |
| **Warehouse** | Real master (`warehouses`) with codes and bonded/quarantine flags | Real entity | Tenant |
| **Production line** | Real master (`sewing_lines`) | Real entity | Tenant |
| **Shift** | Real master (`production_shifts`) | Real entity | Tenant |
| **Cost centre** | Real master (`cost_centers`), optional `owner_user_id` | Real entity | Tenant |
| **Customer “legal entity name”** | Party field on buyers, not a second company in the tenant | Label on customer | Tenant |

**Evidence:** `backend/app/models/tenant.py`, `inventory.py` (`Warehouse`), `production.py` (`SewingLine.factory_unit`, `ProductionShift`), `finance.py` (`CostCenter`, voucher `branch_code`); `docs/erp-modernization/GAP_ANALYSIS.md` FIN-12 and central model table.

**Readiness:** Single-company SaaS model **READY**. Multi-legal-entity inside one login **GAP**. Multi-site as first-class plants **GAP** (labels + warehouses only).

### 1.2 Tenant lifecycle

| Capability | Behaviour today | Readiness | Verification |
|------------|-----------------|-----------|--------------|
| Public registration | `POST /tenants` when signup allowed (or bootstrap key / platform admin); creates tenant + company code + bootstrap token | READY / gated by env | CODE — `backend/app/modules/tenant/router.py` |
| First admin user | `POST /auth/register` with bootstrap token; sets admin + `is_tenant_super_admin` | READY | CODE — auth router |
| Platform provisioning | Platform admin create / bulk create, optional plan attach, full system role seeds | READY | CODE — `admin/tenant_provisioning.py`, `admin/tenant_router.py` |
| Company code login | Resolve by `company_code` (or tenant id) then username/email + password | READY | CODE — auth |
| Staff invitations | Admin invite → `StaffInvitation` + email | READY | CODE — `staff_invite` |
| User administration | Settings users; plan user-cap when enforcement on | READY / PARTIAL | CODE + TEST — plan enforcer tests |
| Suspend / reactivate | Platform admin sets `is_active`; soft-delete sets `deleted_at` | READY | CODE — `tenant_router` suspend/reactivate/delete |
| Platform approval of signup | When public signup disabled, invitation-only / bootstrap / admin path | READY | CODE |

**Note:** Public signup seeds admin+user roles; platform provisioning seeds the full `SYSTEM_ROLE_SEEDS` set (`admin`, `owner`, `manager`, …). Treat as a setup inconsistency (**PARTIAL**).

### 1.3 Roles and scope

| Role | Who | What they manage | Enforcement |
|------|-----|------------------|-------------|
| **Platform Super Admin** | `platform_admins` (separate login / admin UI) | Tenants, plans, suspend, impersonation, backups, announcements | Platform JWT; not a tenant user |
| **Tenant Owner** | System role `owner` (and often first admin as `is_tenant_super_admin`) | Company-wide admin flows; treated like admin in many approval sets | Role name + optional authority class |
| **Tenant Admin** | System role `admin` | Users, invitations, settings, most admin APIs | `ensure_user_is_tenant_admin` |
| **Normal users** | `manager`, `merchandiser`, `finance`, `planner`, `supervisor`, `operator`, `user`, … | Module work via role + optional JSON permissions + feature flags | Module gates / permission keys |

Optional **fixed-class authority** (`user_authority_classes_v1`) adds Super Admin / Class 1–4 with per-user module grants — default **OFF**.

**One person, many tenants?** A `User` row has a **required** `tenant_id`. Email is unique **per tenant**, not globally. There is **no** membership table and **no** in-app tenant switcher. The same human can exist as **separate user accounts** in separate tenants (duplicate login with different company codes). **Cross-tenant staff session: GAP.**

**Evidence:** `backend/app/models/user.py`, `common/system_roles.py`, `common/authz.py`, `common/tenant.py` (`require_tenant`).

### 1.4 Multiple companies, offices, factories, warehouses inside one tenant

| Question | Answer today |
|----------|--------------|
| Multiple legal companies in one tenant? | **No** (FIN-12). Use **several tenants**. |
| Multiple buying offices? | **No** site entity. Use departments/users, or separate tenants. |
| Multiple factory sites? | **Label** `factory_unit` on lines + multiple warehouses. Not a plant master. |
| Multiple warehouses / lines / shifts? | **Yes**, tenant-scoped masters. |
| Required configuration | Tenant type; warehouses; sewing lines (with optional `factory_unit`); shifts; COA; feature flags for advanced packs. |

### 1.5 Shared vs separate records

All business masters and transactions below are **tenant-scoped** (same company). There is **no** share-across-tenants product feature.

| Record / control | Shared inside one tenant? | Separate by site/company? |
|------------------|---------------------------|---------------------------|
| Buyers, suppliers, styles, items | Shared company-wide | Separate **only** by using another tenant |
| Stock | Per warehouse (still one company) | Warehouse-level qty; not plant entity |
| Order numbers / codes | Per-tenant counters | `tenant_code_counters` / voucher series per tenant (+ branch string on vouchers) |
| Approvals / authority | Per tenant (and optional class/roles) | No site-scoped approval matrix as a first-class model |
| Accounting / reports | One set of books | No group consolidation |
| AI retrieval / Celery jobs | Bound to tenant session | CODE — agent catalog drops foreign `tenant_id`; workers call `bind_session_tenant` |

### 1.6 Group owner consolidated view vs local managers

| Capability | Status |
|------------|--------|
| Group owner sees consolidated P&L across legal companies | **GAP** (FIN-12) |
| Local manager sees only assigned companies | **GAP** for multi-company; within one tenant, cost-centre `owner_user_id` can narrow **some** management-performance views when that pack is on |
| Reports that “consolidate” | Account-group / multi-warehouse reports **inside one tenant** only |
| Cross-tenant exports | Separate login/export per company |

### 1.7 Settings and entitlements by level

| Level | Supported today |
|-------|-----------------|
| **Platform** | Plans, AI kill switch, maintenance, rate limits, backups, announcements |
| **Tenant** | Feature flags, base currency, logo, timezone, country, default warehouses, commission mode, production optional units |
| **Company** | Same as tenant (no nested company) |
| **Site** | Not a settings layer; use `factory_unit` / warehouse filters |
| **Seats** | `PlatformPlan.max_users` — enforced only if `plan_enforcement_enabled` |
| **Modules / workflows** | Tenant type + feature flags + presets |
| **Document numbering** | Per-tenant code counters; voucher series by fiscal year / branch_code / type |
| **Currencies** | Tenant `base_currency`; document-level currencies elsewhere |
| **AI allowances** | Platform/tenant AI budgets (not fully driven by plan `max_ai_tokens_monthly` in the enforcer) |
| **Storage** | Plan field exists; **no** strong app-level upload quota enforcement found |
| **Branding** | Tenant logo / name on prints and shell |

### 1.8 Export, backup, restore, audit

| Action | Customer (tenant admin) | Platform operator |
|--------|-------------------------|-------------------|
| Request backup | Yes — Settings backup request | Fulfils server DB backup |
| Restore | **No** in-app (501) | Yes — restore runbook / scripts |
| Audit history | Business activity logs / Settings activity (tenant) | Platform admin audit + monitoring |
| Data export | Module exports / CSV where built | Full DB dump |

**Evidence:** `settings/router.py` backup endpoints; `docs/erp-modernization/BACKUP_RESTORE_RUNBOOK.md`.

### 1.9 Isolation evidence (capability-level)

Shareable proof that data stays in scope:

- Every staff API resolves tenant and rejects user/tenant mismatch (`require_tenant`).
- Related IDs checked with `ensure_owned` patterns.
- Optional Postgres RLS (`p7_tenant_isolation`) with tests in `backend/tests/test_rls_policies.py`.
- AI agent tools run in the session tenant and drop model-supplied `tenant_id`.
- Background jobs bind tenant context per loop.

Omit exploit-level detail from commercial packaging. Engineering depth: `docs/erp-modernization/STAGE2_SECURITY_REMEDIATION.md`, `prime7-security` rules.

### 1.10 Business-structure configuration matrix

| Business structure | Supported setup today | Shared records and workflows | Local controls and reporting | Setup effort | Readiness and evidence |
|---|---|---|---|---|---|
| **One buying house** | **One tenant**, `tenant_type=buying_house`; enable Trade; hide Manufacturing via nav | Customers, styles, inquiries, quotations, orders, PI/BTB/trade, TNA, commission | Single company books and towers | Low–medium (masters + trade docs) | **READY** — CODE/TEST/DOCS (`FACTORY_TYPE_WORKFLOWS`, go-live §D, factory-type workflow test) |
| **One manufacturer with two factory sites** | **One tenant**, `manufacturer`; two `factory_unit` labels on lines; multiple warehouses | Shared styles, items, orders, COA; capacity filters by `factory_unit` | Warehouse stock; line/unit filters; **not** separate legal books | Medium | **PARTIAL** — sites are labels (GAP_ANALYSIS multi-factory; MI notice: orders not split by factory unit) |
| **One business with a buying office and its own factory** | **One tenant**, `tenant_type=both` | One order spine: merch → production → challan → commercial | Same users/roles; Manufacturing + Trade menus both visible | Medium–high | **READY** inside one company — CODE/DOCS (`ORDER_EXECUTION_SPINE`, sidebar `both`) |
| **One group with two separate legal companies** | **Two tenants** (one per legal company) | **Nothing shared** by product | Separate logins, numbers, stock, books | High (double setup) | **GAP** for group consolidation / intercompany — FIN-12 |
| **Independent buying house and supplier factory** | **Two tenants** (or BH only + factory as Vendor master) | No automatic order sync | BH tracks vendor + TNA + trade/commission; factory runs its own ERP or Excel | High if both on Prime7 | **NOT SUPPORTED** as linked handoff — see §4 |

**Explicit checks**

| Check | Verdict |
|-------|---------|
| Group reporting across legal companies | **GAP** — separate exports only |
| Intercompany transactions | **GAP** |
| Cross-tenant collaboration | **GAP** (portals are single-tenant principals; webhooks are DIY) |
| One tenant vs several | One legal company → **one tenant**. Two legal companies → **several tenants**. Own factory + office in one legal entity → **one `both` tenant**. |

---

## 2. Buying-house facilities

### 2.1 Representative order walkthrough

Intended spine (`docs/FACTORY_TYPE_WORKFLOWS.md`):  
**Customer → Order → PI → BTB LC → Trade case → Shipment** (with merchandising inquiry/quotation/samples/TNA around it).

| Stage | Screen (typical) | Who | Inputs | Resulting records | Next | Readiness | Verification |
|-------|------------------|-----|--------|-------------------|------|-----------|--------------|
| Buyer & style | `/app/customers`, `/app/merchandising/styles` | Merchandiser | Buyer master, style code | `customers`, `garment_styles` | Inquiry | READY | CODE, TEST |
| Inquiry | `/app/inquiries` (workbench if flag on) | Merchandiser | Qty, dates, style | `inquiries` | Quotation | READY / PARTIAL | CODE, TEST |
| Consumption & costing | Quotation workspace | Merchandiser | Materials, CM, margin method | Quotation cost lines / summary | Send quote | READY / PARTIAL (`quotation_costing_accuracy_v1` default OFF) | CODE, TEST |
| Quotation & revisions | `/app/quotations`, print page | Merchandiser | Buyer vs internal print | `quotations` | Create order when SENT | READY | CODE, DOCS |
| Confirmed buyer order | `/app/orders` | Merch / admin | Snapshot from quotation | `orders` | Allocation / PI / TNA | READY | CODE, TEST |
| Supplier / factory allocation | Vendors + POs + optional trade `vendor_id` / commission shipment vendor | Merch / commercial | Vendor master, POs | `vendors`, `purchase_orders`; **no** order-line→factory allocation table | Samples / TNA | **GAP / PARTIAL** | DOCS GAP_ANALYSIS L257 |
| Sampling & approvals | `/app/merchandising/samples`, follow-up | Merch / buyer (portal) | Sample tasks, comments | `merch_sample_*`, TNA actions | Production follow-up | READY | CODE, TEST |
| T&A | `/app/followup`, merch control tower | Merch | Templates, due dates | `order_followup_actions` | Shipment | READY | CODE, TEST |
| Quality & shipment follow-up | Quality inspections; `/app/trade/cases`, `/app/logistics` | Commercial / QA | Docs, ETD/ETA, stages | Trade case, shipments, inspections | Commission / close | PARTIAL | CODE, DOCS |
| Commission / profitability | `/app/commercial/commission`; trade margin; merch/finance profitability | Finance / admin | Shipped FOB, rules | `commission_*`; trade margin fields; GL when posted | Close | PARTIAL (parallel lenses) | CODE, TEST |

### 2.2 Explicit buying-house checks

| Check | Finding | Readiness |
|-------|---------|-----------|
| Buyer quotation vs internal costing / margin | Print `docMode` `buyer` \| `internal` hides FOB/margin/RM prices on buyer mode; customer portal quotations whitelist excludes cost/margin; public QR buyer-safe | READY — CODE (`QuotationPrintPage.tsx`, customer portal quotations) |
| Split one buyer order across factories with qty/date/status/cost per allocation | **No** first-class allocation. Workarounds: multiple POs, multiple trade shipments, commission `vendor_id` per shipment | GAP / PARTIAL |
| External factory updates assigned **sales** orders | **No.** Supplier portal is **purchase-order** confirm/decline/ship-date only | PARTIAL (PO) / GAP (production) |
| Samples, inspections, shipment, overdue milestones | Samples + TNA overdue in merch tower; trade tower overdue shipments / at-risk cases; quality module exists | READY / PARTIAL |
| Commission vs quoted margin vs actual profit | **Commission** = rules on shipped FOB → statements → draft voucher. **Trade margin** = case revenue vs linked PO cost. **Finance P&L** = posted GL. Not one reconciled “true margin” | PARTIAL |
| Core BH workflow without factory production / inventory / commercial / accounting | Manufacturing nav **hidden** for `buying_house`. Merch + Trade (+ typically commercial PI/BTB) form the hard gate. Inventory/finance remain visible and useful but not all are compulsory for a light trial | READY for merch+trade path; go-live still expects commercial/finance posting for §D |

### 2.3 Smallest complete workflow — three-person buying office

**Tenant:** one, `buying_house`. **Trade enabled.** Manufacturing unused.

| Person | Repeated work |
|--------|----------------|
| Merchandiser | Customers → inquiry → quotation → order → samples → TNA |
| Commercial | PI / BTB (as needed) → trade case → logistics / documents |
| Admin | Users, parties, optional commission statements, light finance |

**Strongest verified reasons to pay** (capability triggers — not prices):

1. Trade cases + control tower + shipment document discipline  
2. Buyer-safe quotation / optional customer portal quotations  
3. Commission engine with voucher drafts  
4. Supplier portal on material POs (less phone chasing)  
5. Financier portal for bank visibility  
6. Advanced merch packs (inquiry workbench, dozen-first costing) when needed  

**Free-tier / trial candidacy:** Yes for a **narrow** merch + trade loop, if trial seats cover three users and Trade is on. Do not promise multi-factory allocation or factory production portals.

---

## 3. Manufacturing facilities

### 3.1 Representative factory order walkthrough

Canonical spine (`docs/ORDER_EXECUTION_SPINE.md`):  
**Order → Order BOM → TNA → PO → GRN → line plan → hourly → QC → challan (+ commercial as needed).**

| Stage | Screen (typical) | Module | Records | Readiness | Verification |
|-------|------------------|--------|---------|-----------|--------------|
| Order / style / BOM | Orders, styles, order BOM | merch / orders | `orders`, `boms`, colour×size matrix | READY | CODE, TEST |
| Consumption / material plan | Order materials, MRP (flag), consumption recon | merch / inventory | Consumption / MRP artefacts | PARTIAL (duplicate formulas; MRP default OFF) | CODE, DOCS |
| Procurement & receiving | PO, GRN | inventory | PO, GRN, FIFO layers | READY | CODE, TEST |
| Stock issue | Consumption control / PMI | inventory | PMI, stock movements, optional WIP journal | READY / PARTIAL (multiple issue paths) | CODE |
| Planning & line allocation | `/app/production/setup`, line plan, planning | production | `sewing_line_style_configs`, reservations | PARTIAL (reservation UI gaps) | CODE, TEST (MI) |
| Cutting | Cutting pipeline | production | cut tickets, `cutting_bundles` (colour/size) | READY | CODE, TEST |
| Sewing | Hourly / scan station | production | `hourly_production_entries` (reject/rework; **not** colour×size) | PARTIAL | CODE, TEST |
| Finishing | Finishing / Control Center funnel | production | `finishing_stage_entries` (flag) | PARTIAL | CODE |
| Packing | Packing lists / cartons | logistics / inventory | packing lists | READY / PARTIAL | CODE |
| Quality | Production quality / CAPA | production / manufacturing QC | QC checks, NCR/CAPA | PARTIAL (duplicate stacks; CAPA order link gaps) | CODE |
| Shipment | Delivery challans, gate passes | inventory | challans → stock + GL on POSTED | READY | CODE |
| Costing / reconciliation | Production costs, merch recon, MI cost-at-completion | production / finance / MI | WIP journals, CM actuals, read-only CAC | PARTIAL | CODE, TEST (MI) |

### 3.2 Explicit manufacturing checks

| Check | Finding |
|-------|---------|
| Multiple factories / lines / warehouses / shifts / units | Lines, warehouses, shifts, optional process units: **real**. Geographic factory: **`factory_unit` label**. |
| Qty by style / colour / size through stages | Strong on order, PO matrix, cutting bundles, packing, finishing entries (flag). **Weak** on hourly, BOM lines, GRN. |
| Capacity, loading, output, WIP, rejects, wastage, material vs plan | Present across hourly, QC, Control Tower, MI phases — many **flag-gated**. |
| Stock ↔ production ↔ FG ↔ packing ↔ dispatch ↔ accounting | PMI and posted challan link stock/GL. FG receipt policy is **tenant-configurable** (not one global rule). |
| Factory management reports | Production dashboard, efficiency report, Control Tower, MI panels, inventory recon — see tutorials `mfg-efficiency-reports`. |
| In-app vs external | Core floor in-app; attendance devices / Gemini planning / portals optional. |
| Compulsory masters | Users/roles, customers, styles, items, warehouses, vendors, COA, lines, shifts. |
| Training / migration | Tutorials in-app; advanced packs need migrations 295–332+ and flag reviews. |

**Three overlapping stacks (know this for sales honesty):** garment `production/`, discrete `manufacturing/` work orders, inventory process/MRP. Prefer one spine per customer.

### 3.3 Smallest manufacturing package (small factory)

**Tenant:** `manufacturer`.  
**Use:** Orders → Order BOM → PO → GRN → issue → line plan → hourly sewing/cutting → quality → delivery challan.  
**Leave off initially:** Manufacturing Intelligence, Material Control hub, Trade/LC depth (if not exporting), authority classes, BD HR packs, mgmt performance.

**Larger / multi-site buy-up (implementation + flags, not just seats):**

- Consistent `factory_unit` labelling + multi-warehouse  
- `prod_control_center_v1` (+ nested floor/cutting/finishing flags)  
- `manufacturing_intelligence_v1` and Phase 2–5 planning/cost/predictive packs  
- Material Control hub for rolls/shade/landed cost  
- Spine discipline flags (`require_order_id_on_shop_floor`, TNA sync, CAPA/challan gates)  
- Manpower control; optional HR/payroll  
- Founder-led configuration and training services  

---

## 4. Buying-house and manufacturer handoff

### 4.1 Scenario A — Buying office sends order to **own** factory

**Setup:** **One tenant**, `tenant_type=both`.

| Dimension | How it moves | Linked? |
|-----------|--------------|---------|
| Quantities | Same `Order` (and matrix) | Linked |
| BOM / specs | Order BOM → PO / issue | Linked |
| Dates / approvals | Order dates + Follow-up TNA (+ optional event sync) | Linked |
| Production updates | Line plan / hourly / WO with `order_id` | Linked |
| Shipment | Challan and/or trade shipments on same order/case | Linked |
| Buyer vs factory price / margin | Internal users see costing; customer portal hides prices; trade margin / commission internal | Privacy **READY** inside tenant |

**Verdict:** **LINKED** — not a separate “send to factory” document; it is the same order execution spine.

### 4.2 Scenario B — Buying house places order with **independent** supplier factory

**Setup:** **Two tenants** (or BH tenant only + factory as a Vendor).

| Dimension | How it moves | Linked? |
|-----------|--------------|---------|
| Quantities / BOM / specs | Re-enter (or DIY webhook/CSV) in factory tenant | Duplicate / not supported |
| Dates / TNA | BH tracks its own TNA; factory has separate plan | Duplicate |
| Approvals | Customer portal approvals stay on BH tenant | Not shared with factory ERP |
| Production updates | BH does **not** see other tenant’s shop floor | Not linked |
| Shipment truth | BH: trade logistics + **manual** commission shipments; factory: own challans | Partial / manual |
| Factory as counterparty | `Vendor` master **inside BH tenant** (no peer-tenant FK) | Master only |
| Supplier portal | Material **PO** replies only — not garment sales-order production | Partial |
| Outbound webhooks | Per-tenant notify; no built-in inbound mirror | DIY |

**Privacy:** Buyer-facing channels stay buyer-safe. Factory vendor on BH books does not automatically receive BH quotation margin. Factory’s own Prime7 tenant (if any) has its own costing.

**Verdict:** **NOT SUPPORTED** as native cross-tenant handoff. Sell as **BH-side tracking** (vendor + TNA + trade + commission) plus optional portals/webhooks, or as **one `both` tenant** when the factory is the same legal company.

---

## 5. Commercial handoff for ChatGPT

Decision table for packaging conversations. **Do not invent prices or seat caps here.** Mark willingness-to-pay as commercial judgment separate from verified product capability.

| Customer profile | Complete workflow available today | Free-tier candidate | Strongest paid trigger | Multi-company or multi-site requirements | Founder setup and support effort | Evidence and gaps |
|---|---|---|---|---|---|---|
| **Independent merchandiser / small buying office** | Merch chain (customer → inquiry → quotation → order → samples → TNA) + Trade case/shipment when Trade on | **Yes** for 2–3 users on a narrow loop | Trade tower + document discipline; buyer-safe quote print; optional customer portal quotes | One tenant, `buying_house`; no second company | Low: masters, Trade on, 1–2 hours training | READY merch+trade; GAP multi-factory allocation; supplier portal ≠ production |
| **Growing buying house with several supplier factories** | Same as above + vendors, POs, commission shipments per factory, optional supplier portal on **material** POs | **Partial** — usable for tracking, not true split allocation | Commission engine; supplier PO portal; financier portal; inquiry/costing packs | Still **one** BH tenant; factories as **vendors**. Separate factory ERPs = duplicate entry | Medium–high: party model, commission rules, portal invites | PARTIAL; **do not advertise** automated multi-factory order split (GAP_ANALYSIS); marketing copy may overstate |
| **Small single-site garment manufacturer** | Order → BOM → PO/GRN → issue → line plan → hourly → QC → challan | **Yes** if scope stays “core manufacturing” without MI/Material Control/full commercial | Inventory+production spine replacing Excel; challan posting; optional colour×size | One tenant, `manufacturer`; one warehouse set | Medium: item/warehouse/line masters + parallel run | READY core; PARTIAL colour×size through hourly; FG policy must be chosen |
| **Manufacturer with multiple factory sites** | Same spine + `factory_unit` labels, multi-warehouse, plan conflict by unit; advanced Control Center / MI optional | **Weak** as free — needs labelling discipline and often paid packs | Control Tower / MI capacity; Material Control; manpower; spine flags | **One tenant** with labels — **not** separate legal companies. Two legal plants → two tenants (**no** consolidation) | High: unit taxonomy, flags, training | PARTIAL multi-site; GAP plant entity & group P&L |
| **Group operating both a buying house and a manufacturer** | **If same legal company:** one `both` tenant, linked spine. **If two legal companies:** two tenants, **no** native handoff | Only the `both` single-company case is a clean free/trial story | Integrated office+factory on one order; commercial LC + production; portals for buyers/banks | Same legal entity → **1 tenant `both`**. Separate legal entities → **2+ tenants**, duplicate entry / DIY sync | High for `both`; very high for multi-legal | READY for `both`; GAP intercompany & cross-tenant collaboration |

### 5.1 Sell now / scoped implementation / verify before advertising

| Bucket | Items |
|--------|-------|
| **Sell now (verified)** | Single-tenant merch; quotations with buyer/internal print; orders; TNA; samples; trade cases/logistics for BH; core factory floor (plan/hourly/cutting/challan); tenant isolation; customer/financier/supplier (**PO**) portals as opt-in flags; commission engine |
| **Scoped implementation** | `both` company cutover; multi-warehouse + `factory_unit` conventions; MI / Control Center / Material Control packs; BD commercial/HR compliance; authority classes; Lemon Squeezy plan mapping to marketing tiers |
| **Verify or avoid in ads until proven** | “Unlimited factories” as allocation engine; group consolidated reporting; intercompany; cross-tenant order collaboration; factory production portal; storage/AI limits as enforced entitlements; Settings pricing stub as source of plan truth; colour×size through every production stage |

### 5.2 ChatGPT usage notes

When drafting offers or FAQ answers from this file:

1. Prefer **tenant_type** + **one vs many tenants** language over vague “multi-company”.  
2. Say **factory_unit label** not “multi-plant ERP” unless Material Control / MI / warehouses are in scope.  
3. For BH + external factory, say **track on BH books** / **duplicate on factory books**, not “connected factories”.  
4. Keep **quoted margin**, **trade margin**, **commission**, and **posted P&L** as separate sentences.  
5. Point humans to UAT: `docs/GO_LIVE_READINESS_BOTH_TENANT_TYPES.md`, `docs/TRADE_UAT_CHECKLIST.md`, factory-type staging runs.

---

## Appendix A — Evidence index (absolute paths)

| Topic | Path |
|-------|------|
| Tenant model | `backend/app/models/tenant.py` |
| User / roles | `backend/app/models/user.py`, `backend/app/common/system_roles.py` |
| Platform plans | `backend/app/models/platform_admin.py` |
| Plan enforcer | `backend/app/common/plan_enforcer.py` |
| Signup / provision | `backend/app/modules/tenant/router.py`, `backend/app/modules/admin/tenant_provisioning.py` |
| Suspend / backup | `backend/app/modules/admin/tenant_router.py`, `backend/app/modules/settings/router.py` |
| Nav by tenant type | `frontend/src/app/sidebarConfig.tsx`, `frontend/src/components/shell/sidebarNavUtils.ts` |
| Quotation buyer/internal print | `frontend/src/pages/print/QuotationPrintPage.tsx` |
| Trade / commission models | `backend/app/models/trade.py`, `backend/app/models/commission.py` |
| Supplier portal | `backend/app/external_access/supplier_portal/router.py` |
| Production models | `backend/app/models/production.py` |
| Gap: legal entity / multi-factory | `docs/erp-modernization/GAP_ANALYSIS.md` (FIN-12, L257) |
| Marketing plans | `frontend/src/data/marketing/pricingPlans.ts` |

## Appendix B — Synthetic / demo data

Useful for local verification (not production proof):

- Lakhsma interconnected demo: `backend/scripts/seed_lakhsma_interconnected_demo.py` (company code `LAKH806201` by default)  
- Document QR demo / financier full demo scripts listed in `AGENTS.md`  
- Factory-type integration proxy: `backend/tests/test_factory_type_workflow_integration.py`

## Appendix C — Change log

| Date | Change |
|------|--------|
| 2026-12-02 | Initial report created covering packaging context + required sections 1–5 (multi-tenant, buying house, manufacturing, handoff, commercial decision table). |

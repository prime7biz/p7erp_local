# Freemium founder runbook (Milestones 1–2)

Pilot: 2026-12-03. Pilot-only. Existing tenants stay unchanged unless you turn on freemium for them.

## Switches

| Switch | Where | Default | Effect |
|--------|--------|---------|--------|
| `FREEMIUM_CATALOG_ENABLED` | backend env via compose (`docker-compose*.yml`) / `freemium_catalog_enabled` | `false` | Public Free BH signup + pending factory signup + catalog seed. Server `.env` alone is not enough — compose must pass the key. |
| `commercial_freemium_v1` | tenant `feature_flags` | off | Seat + plan feature enforcement for that tenant |
| `PLAN_ENFORCEMENT_ENABLED` | backend env | `false` | Global seat/subscription enforcement (legacy) |
| `TRUSTED_GEO_PROXY_CIDRS` | backend env | empty | Fail-closed: ignore `X-P7-Client-Country` until set to the host Nginx hop |
| `PUBLIC_PRICING_DEFAULT_COUNTRY` | backend env | `BD` | Fallback country for public prices |
| `FREEMIUM_FREE_DAILY_AI_LIMIT` | backend env | `0` | Free-plan AI calls blocked when 0 |
| `FREEMIUM_FREE_MAX_STORAGE_MB` | backend env | `250` | Free-plan upload cap |
| `FREEMIUM_PAYMENT_REMINDER_DAYS` | backend env | `3` | Days before one owner email for pending bank payment (M2) |
| `FREEMIUM_PAST_DUE_GRACE_DAYS` | backend env | `7` | Grace after Lemon Squeezy past_due before feature freeze (M2) |
| `FREEMIUM_DATA_EXPORT_MAX_PER_DAY` | backend env | `3` | Tenant self-service ZIP export rate (M2) |
| `FREEMIUM_DATA_EXPORT_TTL_HOURS` | backend env | `48` | Export file expiry (M2) |

Never add `commercial_freemium_v1` to `DEFAULT_ON_FEATURE_FLAGS`.

## Host Nginx (public pricing country)

On the live host Nginx that terminates Cloudflare, forward:

```
proxy_set_header X-P7-Client-Country $http_cf_ipcountry;
```

Then set `TRUSTED_GEO_PROXY_CIDRS` to the Docker/frontend proxy address that reaches the backend (comma-separated CIDRs). Empty = header ignored.

## Catalog publish → website release

1. Super Admin drafts/publishes a `platform_plan_versions` row.
2. Live `GET /api/v1/public/plans` serves the published version immediately.
3. Static marketing HTML stays currency-neutral (“See local price”) until you rebuild the frontend snapshot (`published_catalog_snapshot.json` / `pricingPlans.ts`) and deploy.

## Pilot flows

1. **Free buying house:** `/signup?plan=p7_free&tenant_type=buying_house` → active tenant, Free entitlements, 3 seats.
2. **Factory:** `/signup?tenant_type=manufacturer` → `is_active=false`, founder bootstrap register only → Platform Admin **Tenants → Pending activations** → Activate.
3. **Upgrade:** Settings → Pricing → bank reference → Platform Admin **Billing → Payment requests** → Approve → entitlements applied in place.
4. **Downgrade:** Settings → Pricing → preview Free → retain seats → apply (business rows kept).
5. **Catalog publish:** Platform Admin **Billing → Plans → Versions** → New draft → Publish (existing subscribers stay pinned).
6. **Dry-run / funnel:** Tenant detail → Billing → Freemium dry-run (zero writes); **Billing → Launch funnel** (counts only).

## Milestone 2 (ops & trust)

1. **Yearly billing:** Settings → Pricing → choose monthly or yearly (server prices the amount).
2. **Payment reminders:** Celery job emails the owner once when a pending bank payment ages past `FREEMIUM_PAYMENT_REMINDER_DAYS` (does not activate the plan).
3. **Past-due grace:** Lemon Squeezy `past_due` starts a grace window, then freezes seats/paid features — never deletes business rows. Payment restore lifts the freeze.
4. **PDF invoice:** Settings → Pricing → download invoice PDF (bank/wire).
5. **Legal packs:** signup stores `legal_pack_region` / `legal_country_code`. Only `lawyer_approved` packs are offered; approve country packs in `legal_pack_approvals` before claiming local compliance.
6. **Download My Company Data:** Settings → Backup & Restore → request ZIP (owner/admin). HR-sensitive tables need payroll/identity permissions.
7. **Offboarding:** owner requests deletion with password + company code; Platform Admin reviews — no silent wipe.
8. **Platform Admin roles:** Super Admin, Developer, Accounts, Support Engineer, Sales (`billing_admin`/`support_agent` still work as aliases). Admin UI base path is `/` (live host `platform.prime7erp.com` waits until you say **deploy**).

## Rollback

1. Set `FREEMIUM_CATALOG_ENABLED=false`.
2. Remove `commercial_freemium_v1` from any pilot tenant.
3. Export new rows, then roll back in order:
   - M2: `docker compose exec backend alembic downgrade 344` (rolls back 345)
   - M1: `docker compose exec backend alembic downgrade 343` (rolls back 344)
4. Code: `git revert <sha>`.

## Factory marketing boundary

Say: factory setup, workforce units, planning, existing garment ERP support.  
Do **not** claim linking/mending execution, sweater panel-weight piece rate, denim recipe MES, or composite WIP transitions until those modules exist.

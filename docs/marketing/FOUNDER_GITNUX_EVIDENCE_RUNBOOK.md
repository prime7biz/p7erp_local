# Founder Gitnux Evidence Runbook (Track A Phase 1C)

**Purpose:** Complete every non-code step that lifts Features / Ease / Value on Gitnux and sibling listicles.  
**Owner:** Founder / marketing. Engineering ships URLs and copy; **accounts, reviews, YouTube uploads, and customer permission are founder-only.**  
**Related:** `GITNUX_SCORE_LIFT_OUTREACH.md` (short pack), `YOUTUBE_WALKTHROUGH_SCRIPTS.md`, case studies under `/resources/*-case-study`.

---

## Why this matters

Gitnux scores from **public** sources (docs, changelog, G2/Capterra reviews, YouTube transcripts). In-repo pages alone cannot move third-party review weight. Target: break flat **6.8** toward **7.5–8.0** and rank **#7 or better**.

---

## Week 0 checklist (one sitting, ~3 hours)

### A. Claim review profiles

| # | Site | Action | Done |
|---|------|--------|------|
| 1 | [G2](https://www.g2.com/products) | Create vendor listing for **Prime7 ERP** (category: Apparel / Fashion / ERP). Enable **unified review syndication** to Capterra, GetApp, Software Advice. | ☐ |
| 2 | [Capterra](https://www.capterra.com/) | Confirm G2 syndication created or claim existing stub; claim company. | ☐ |
| 3 | [TrustRadius](https://www.trustradius.com/) | Create / claim vendor profile. | ☐ |
| 4 | [PeerSpot](https://www.peerspot.com/) | Create / claim vendor profile. | ☐ |
| 5 | Product copy | Use only claims verified on `/features`, `/integrations`, `/security`, `/pricing`. Never claim Shopify, X12 EDI, or Centric-class PLM. | ☐ |

**G2 profile fields (paste-ready):**

- **Product:** Prime7 ERP  
- **Tagline:** Cloud ERP for garment manufacturers and buying houses (inquiry → production → export LC → finance → BD HR).  
- **Website:** https://prime7erp.com  
- **Integrations summary:** Staff REST API, document QR verify, shop-floor barcode scan, ZKTeco `/iclock`, Customer & Financier portals; outbound webhooks (company switch). No native Shopify or X12/EDIFACT EDI.  
- **Screenshots:** Login, Order list, LC Performance, Material Control (if demo flag on), Settings Configuration presets.

### B. Customer review campaign (10–15 in 90 days)

1. List **15–20** active users (factory MD/merch head/commercial/finance) who completed go-live or a real pilot.  
2. Send the **review ask email** below (personalize; never buy stars or require a rating).  
3. Track invites in a private sheet: name | company | date sent | G2/Capterra link clicked | review live | reply posted.  
4. Reply publicly to **every** review within **48 hours** (thank + one concrete product note).

**Review themes that raise Ease/Value (mirror ApparelMagic patterns):**

- Onboarding / go-live speed (2–4 week methodology)  
- Support responsiveness  
- Export LC / BTB clarity  
- Shop-floor + payroll in one system  
- Honest scope (what they used Excel for before)

**Review ask email (copy):**

```
Subject: 2-minute review of Prime7 ERP (helps other factories)

Hi {Name},

Would you leave a short verified review of Prime7 ERP on G2?
Link: {G2_REVIEW_LINK}

1–2 sentences on what you used before, what improved (orders, LC, floor, payroll), and support.
No gift or discount is tied to the star rating — only honest feedback.

Thank you,
{Your name}
Prime7 ERP
```

### C. Send factual correction emails (same day as profiles)

Use full bodies in `GITNUX_SCORE_LIFT_OUTREACH.md` § Directory emails. Checklist:

| Recipient | Address / channel | Done |
|-----------|-------------------|------|
| Gitnux | info@gitnux.org | ☐ |
| WorldMetrics | their contact / submission form | ☐ |
| StatPit | their contact / submission form | ☐ |
| 2–3 BD RMG blogs | ScanERP / Xponent / Coats Digital style lists | ☐ |

Attach or paste the **Live URL table** from the outreach pack.

### D. Videos + case studies

| Asset | Where | Done |
|-------|-------|------|
| 3 YouTube walkthroughs | Official Prime7 channel; scripts in `YOUTUBE_WALKTHROUGH_SCRIPTS.md` | ☐ |
| 2–3 case studies | Live at `/resources/...-case-study` (anonymized composites shipped; replace with named after written OK) | ☐ |
| Social proof | Fill `frontend/src/data/marketing/socialProof.ts` **only** after written logo/quote approval | ☐ |

### E. After deploy

Confirm crawlers can reach: `/integrations`, `/changelog`, `/security`, `/trust-center`, `/pricing`, `/features`, `/getting-started`, `/resources`, `/.well-known/openapi.json`.

---

## 30 / 60 / 90 day targets

| Day | Reviews | Videos | Case studies | Outreach |
|-----|---------|--------|--------------|----------|
| 30 | ≥5 verified | 3 scripts filmed or live | 3 pages live (anonymized OK) | Gitnux + WorldMetrics + StatPit sent |
| 60 | ≥10 | 3 live + 2 short testimonials | ≥1 named (if approved) | Reply to all reviews |
| 90 | ≥15 | Channel playlist “Prime7 apparel ERP” | 2–3 named or clear anonymized | One third-party BD mention |

---

## What engineering already shipped (do not rebuild)

- Public evidence pages + OpenAPI + Getting Started  
- Outreach short pack + this runbook + YouTube scripts  
- Anonymized case study articles under Resources  
- `socialProof.ts` approval-gated (empty until you approve entries)  
- Outbound webhooks + Celery retry note (worker must run in prod)

---

## Explicit non-goals

Do not claim native Shopify, JOOR, Gerber/Lectra CAD import, full retail EDI, or Digital Product Passport. Document boundaries on `/integrations` and `/features` instead.

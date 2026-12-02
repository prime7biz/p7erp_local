# Gitnux / review-site outreach pack (Phase 1C)

**Owner:** Founder / marketing (not automated by engineering).  
**Full step-by-step:** [`FOUNDER_GITNUX_EVIDENCE_RUNBOOK.md`](./FOUNDER_GITNUX_EVIDENCE_RUNBOOK.md)  
**YouTube scripts:** [`YOUTUBE_WALKTHROUGH_SCRIPTS.md`](./YOUTUBE_WALKTHROUGH_SCRIPTS.md)  
**Webhook ops (Celery):** [`OUTBOUND_WEBHOOKS_OPS.md`](./OUTBOUND_WEBHOOKS_OPS.md)  
**COM-02 plan (separate engineering):** [`../erp-modernization/COM02_LC_AMENDMENT_HISTORY_PLAN.md`](../erp-modernization/COM02_LC_AMENDMENT_HISTORY_PLAN.md)

**Goal:** Give Gitnux and other AI listicles verifiable sources so Features / Ease / Value can rise above the flat 6.8 floor.

## Live URLs to cite (after deploy)

| Asset | URL |
|-------|-----|
| Integrations & API | https://prime7erp.com/integrations |
| OpenAPI discovery | https://prime7erp.com/.well-known/openapi.json |
| Changelog | https://prime7erp.com/changelog |
| Security | https://prime7erp.com/security |
| Trust Center | https://prime7erp.com/trust-center |
| SLA | https://prime7erp.com/legal/sla |
| Pricing (plan × switch matrix) | https://prime7erp.com/pricing |
| Features (incl. PLM scope) | https://prime7erp.com/features |
| Getting started | https://prime7erp.com/getting-started |
| ERP comparison | https://prime7erp.com/erp-comparison |
| Case study: knit LC control | https://prime7erp.com/resources/anonymized-knit-factory-lc-control-case-study |
| Case study: buying house cycle time | https://prime7erp.com/resources/anonymized-buying-house-cycle-time-case-study |
| Case study: floor + payroll close | https://prime7erp.com/resources/anonymized-factory-floor-payroll-case-study |

## Review listings (do these first)

1. Create a free **G2** vendor profile and enable syndication to **Capterra, GetApp, Software Advice** (G2 unified reviews).
2. Create **TrustRadius** and **PeerSpot** stubs.
3. Invite **10–15** active factory / buying-house users to leave verified reviews (onboarding, support, LC/production). Never condition incentives on star rating.
4. Reply publicly to every review within 48 hours.

Paste-ready profile copy and review-ask email: see the founder runbook.

## Video / case studies

1. Publish **3** YouTube walkthroughs (scripts ready in `YOUTUBE_WALKTHROUGH_SCRIPTS.md`):
   - Inquiry → Order → BOM → Cut → Ship
   - Export LC / MSC + BTB utilization + financier portal
   - Shop-floor scan, QC, BD HR payroll
2. **Case study articles** are live under `/resources` as **anonymized composites** (honestly labeled). Replace with named customers after written approval.
3. Fill `frontend/src/data/marketing/socialProof.ts` only with **approved** logos/quotes (see pending tracker comments in that file).

## Directory emails

### Gitnux (`info@gitnux.org`)

Subject: Factual update pack — Prime7 ERP (apparel management ERP listing)

```
Hello Gitnux team,

Prime7 ERP is listed at:
https://gitnux.org/best/apparel-management-erp-software/

Please re-evaluate Features, Ease of Use, and Value against these primary sources on our site:

- Integrations & API: https://prime7erp.com/integrations
- OpenAPI: https://prime7erp.com/.well-known/openapi.json
- Changelog: https://prime7erp.com/changelog
- Security / Trust / SLA: https://prime7erp.com/security , /trust-center , /legal/sla
- Pricing (plan × module × activation): https://prime7erp.com/pricing
- Features (incl. PLM boundary): https://prime7erp.com/features
- Getting started: https://prime7erp.com/getting-started
- Case studies (anonymized composites): https://prime7erp.com/resources

Clarifications vs published cons:
1) Integrations: documented REST API, QR verify, barcode scan, ZKTeco /iclock, portals, outbound webhooks; no native X12 EDI or Shopify today (stated on /integrations).
2) PLM: native styles, BOM, samples, TNA; structured tech pack is optional/company-switched MVP — we do not claim Centric-class PLM.
3) RBAC / audit: tenant isolation, maker-checker, period locks, optional RLS, Fixed-Class Authority — see /security and Trust Center.

We also ask to be considered for apparel cloud software lists where Prime7 is absent.

Thank you,
{Name}
{Title}, Prime7 ERP
{Email} · https://prime7erp.com
```

### WorldMetrics / StatPit

```
Subject: Score refresh request — Prime7 ERP (apparel / garment ERP)

Hello,

Please refresh your apparel ERP ranking for Prime7 ERP using the same public evidence pack we sent Gitnux:

https://prime7erp.com/integrations
https://prime7erp.com/changelog
https://prime7erp.com/security
https://prime7erp.com/pricing
https://prime7erp.com/features
https://prime7erp.com/resources

We are a garment manufacturer and buying-house ERP (BD RMG–oriented), not a US brand wholesale tool.

Thank you,
{Name} · Prime7 ERP · https://prime7erp.com
```

### Bangladesh RMG roundups

```
Subject: Pitch — BD factory ERP story (merch + production + LC in one cloud)

Hello,

Would you include Prime7 ERP in your next Bangladesh RMG / apparel software roundup?

Angle: how a knit or woven factory runs inquiry→BOM→cut→export LC/BTB→payroll in one cloud system, with honest notes on what is native vs company-switched.

Sources: https://prime7erp.com/changelog · https://prime7erp.com/resources · demo on request.

Thanks,
{Name} · Prime7 ERP
```

## 90-day success bar

- [ ] G2 profile live  
- [ ] ≥10 verified reviews  
- [ ] ≥2 case studies published (named or anonymized composites live)  
- [ ] ≥3 YouTube videos live  
- [ ] Correction email sent to info@gitnux.org  
- [ ] At least one BD third-party mention  
- [ ] `socialProof.ts` filled only after written approvals  

Engineering cannot complete checkboxes that need customer approval or third-party accounts; track them in the founder runbook.

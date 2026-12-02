/**
 * Public product changelog for /changelog.
 * Only list milestones that are verifiable in the product or AGENTS.md.
 * Prefer dated entries; keep copy honest about default-OFF company switches.
 */

export interface ChangelogEntry {
  /** ISO date YYYY-MM-DD for sorting / display. */
  date: string;
  title: string;
  summary: string;
  /** Optional tags for filtering UI. */
  tags: readonly string[];
  /** When true, feature needs an admin company switch before use. */
  companySwitch?: boolean;
}

export const CHANGELOG_ENTRIES: readonly ChangelogEntry[] = [
  {
    date: "2026-11-25",
    title: "Dozen-first quotation costing",
    summary:
      "Quotations can cost per dozen and price per piece with wastage %, CM modes, and markup or margin rules. Server-side Decimal engine; live preview in the quotation workspace. Switched on per company after review.",
    tags: ["Merchandising", "Costing"],
    companySwitch: true,
  },
  {
    date: "2026-11-23",
    title: "Style-first Raw Material & Goods Control hub",
    summary:
      "Inventory hub for inbound materials, roll/shade allocation, conversion, physical counts, returns, budget plans, and landed cost. Phase switches are available per company; legacy material URLs redirect into the hub.",
    tags: ["Inventory", "Material Control"],
    companySwitch: true,
  },
  {
    date: "2026-11-23",
    title: "Production Control Center",
    summary:
      "Manufacturing hub for machine match, cutting loss control, floor live monitor, finishing stage WIP, and TNA auto-plan. Nested switches stay off until an admin enables them.",
    tags: ["Production"],
    companySwitch: true,
  },
  {
    date: "2026-11-23",
    title: "Customer 360 and commercial deep links",
    summary:
      "Customer profile with timeline, contacts, AR aging by customer, and deep links into PI / Export Case / Master Contract screens with list search and highlight support.",
    tags: ["Merchandising", "Commercial"],
  },
  {
    date: "2026-11-23",
    title: "Inquiry Workbench",
    summary:
      "Five-step inquiry create/edit, related quotations/orders/samples/timeline, clone, and terminal edit lock. Product fields and tech files are always available on the API; the workbench UI is switched on per company.",
    tags: ["Merchandising"],
    companySwitch: true,
  },
  {
    date: "2026-11-23",
    title: "Quotation wiring, public QR, and customer portal quotations",
    summary:
      "Send-gated create order, buyer vs internal print with QR when Sent, wiring-context API, and optional customer portal ACCEPT / REQUEST_REVISION (notify-only).",
    tags: ["Merchandising", "External Access"],
    companySwitch: true,
  },
  {
    date: "2026-11-23",
    title: "Inbound Job Work / CMT",
    summary:
      "Customer free-issue materials and CM service billing with a separate material ledger (not FIFO stock). Bills and receipts post through system vouchers when permitted.",
    tags: ["Production", "Finance"],
    companySwitch: true,
  },
  {
    date: "2026-11-18",
    title: "Factory Manpower & SMV Control",
    summary:
      "Sanctioned posts, exceptions, floor suggested staffing, organogram, SMV panel, and optional hire quota enforcement. Nested switches stay off by default.",
    tags: ["HR", "Production"],
    companySwitch: true,
  },
  {
    date: "2026-11-14",
    title: "Management Performance",
    summary:
      "Finance view of posted profit, finished-goods contribution, opex forecast by cost centre, budget exceptions, and cash requirement. Money access fails closed without finance permissions.",
    tags: ["Finance"],
    companySwitch: true,
  },
  {
    date: "2026-11-13",
    title: "Manufacturing Intelligence Phases 3–5",
    summary:
      "Cost-at-completion, cash requirement, predictive delivery and recommendations (decision-only), and forward plan / scheduler views in Control Tower. All require parent intelligence switches.",
    tags: ["Production", "AI"],
    companySwitch: true,
  },
  {
    date: "2026-11-12",
    title: "Manufacturing Intelligence Phases 1–2",
    summary:
      "Read-only capacity, line loading, readiness, and delivery prediction, plus material allocation, plan revisions with four-eyes, tentative demand, and dated people/machine assignments.",
    tags: ["Production"],
    companySwitch: true,
  },
  {
    date: "2026-11-12",
    title: "AI chat agent mode",
    summary:
      "Optional read-only tool-using AI agent with allowlisted tools, safety gates, and human confirmation for actions. Falls back to the keyword assistant on failure.",
    tags: ["AI"],
    companySwitch: true,
  },
  {
    date: "2026-11-11",
    title: "Installable mobile app (PWA)",
    summary:
      "Optional progressive web app with network-first pages, hashed asset cache, offline page, and update banner that never reloads while a form is dirty. Enabled per release build.",
    tags: ["Platform", "Mobile"],
  },
  {
    date: "2026-11-08",
    title: "Unified employee workspace & onboarding",
    summary:
      "Create/edit employee workspace with employment & salary, checklist, live compensation preview, and onboarding runs. Switched on per company.",
    tags: ["HR"],
    companySwitch: true,
  },
  {
    date: "2026-11-07",
    title: "Bangladesh RMG HR compliance pack",
    summary:
      "Wage schedule versions, BD labour-rule catalogs, gate/discipline/separation, salary registers, allowances, and optional salary TDS. Managed compliance switches stay off until approved.",
    tags: ["HR", "Compliance"],
    companySwitch: true,
  },
  {
    date: "2026-11-23",
    title: "Fixed-class authority (optional)",
    summary:
      "Super Admin plus Class 1–4 with per-user module grants, authority inbox, and HR class requests. Enable only after dry-run and human confirmation.",
    tags: ["Security", "HR"],
    companySwitch: true,
  },
];

/** Newest first — entries are authored newest-first already. */
export function getChangelogEntries(): readonly ChangelogEntry[] {
  return CHANGELOG_ENTRIES;
}

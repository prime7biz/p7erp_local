/**
 * Social proof shown on the public landing page.
 *
 * Only add a customer logo or testimonial after the customer has given written permission.
 * Invented quotes or logos are misleading advertising, so the public lists stay empty until real entries exist.
 * When a list is empty the landing page hides that block (logos fall back to the industry segments below).
 *
 * Founder workflow: docs/marketing/FOUNDER_GITNUX_EVIDENCE_RUNBOOK.md
 * After written approval, move a row from `pendingSocialProofApprovals` into `customerLogos` / `testimonials`
 * and add the logo file under `frontend/public/images/customers/`.
 */

export type CustomerLogo = {
  name: string;
  /** Path under `frontend/public`, e.g. `/images/customers/acme.svg`. */
  src: string;
};

export type Testimonial = {
  quote: string;
  /** Person's name, or leave empty if the customer only approved a role + company line. */
  name?: string;
  role: string;
  company: string;
};

/** Public — rendered on the landing page. Keep empty until written approval. */
export const customerLogos: readonly CustomerLogo[] = [];

/** Public — rendered on the landing page. Keep empty until written approval. */
export const testimonials: readonly Testimonial[] = [];

/**
 * Private founder tracker (not imported by UI). Fill while waiting for email approval.
 * Status values: "asked" | "approved" | "declined" | "logo_received".
 */
export type PendingSocialProofApproval = {
  company: string;
  contactName: string;
  askedOn: string;
  status: "asked" | "approved" | "declined" | "logo_received";
  notes?: string;
  approvedQuote?: string;
  approvedRole?: string;
  logoFileHint?: string;
};

/**
 * Example shape only — replace with real outreach rows. Do not publish these as live testimonials.
 */
export const pendingSocialProofApprovals: readonly PendingSocialProofApproval[] = [
  // {
  //   company: "Example Knit Ltd",
  //   contactName: "Merchandising Head",
  //   askedOn: "2026-12-02",
  //   status: "asked",
  //   notes: "Asked for logo + 1-sentence quote on LC visibility",
  // },
];

/** Business types Prime7 ERP is built for. Used in the trust strip while no customer logos are approved. */
export const industrySegments: readonly string[] = [
  "Knit garments",
  "Woven garments",
  "Denim",
  "Sweaters",
  "Lingerie & intimates",
  "Buying houses",
  "Sourcing offices",
  "Export LC & commercial teams",
  "Washing & dyeing units",
  "Accessories & trims",
];

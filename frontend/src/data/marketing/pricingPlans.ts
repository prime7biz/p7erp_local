/**
 * Public price plans for /pricing and the homepage teaser.
 * Keep field shapes aligned with backend/app/modules/billing_catalog/published_catalog_snapshot.json
 * (catalog_version + plan codes). Static HTML stays currency-neutral; live prices refresh from
 * GET /api/v1/public/plans after mount.
 */
export type PricingPlanId = "p7_free" | "p7_bh_business" | "p7_bh_pro" | "p7_factory_ops";

export interface PricingPlan {
  id: PricingPlanId;
  code: PricingPlanId;
  name: string;
  /** Monthly price in BDT; null = custom / pending activation. */
  priceBDT: number | null;
  /** Monthly price in USD; null = custom / pending activation. */
  priceUSD: number | null;
  users: string;
  description: string;
  /** Everything included apart from the user limit; the first items are shown in the homepage teaser. */
  features: string[];
  popular: boolean;
  cta: string;
  href: string;
  /** Shown in static HTML instead of a currency amount until client geo refresh. */
  seeLocalPrice: boolean;
}

export const CATALOG_VERSION = "freemium-v1-2026-12-03";

export const PRICING_PLANS: readonly PricingPlan[] = [
  {
    id: "p7_free",
    code: "p7_free",
    name: "Free",
    priceBDT: 0,
    priceUSD: 0,
    users: "Up to 3 users",
    description: "Run costing, quotations, and order follow-up free for up to 3 people.",
    features: [
      "Buyer and style setup",
      "Inquiries and basic quotation costing",
      "Buyer PDF print and order conversion",
      "Samples and per-order T&A follow-up",
      "Up to 3 users",
    ],
    popular: false,
    cta: "Start Free",
    href: "/signup?plan=p7_free&tenant_type=buying_house",
    seeLocalPrice: true,
  },
  {
    id: "p7_bh_business",
    code: "p7_bh_business",
    name: "Business",
    priceBDT: 5990,
    priceUSD: 49,
    users: "Up to 5 users",
    description: "Commercial documents, trade cases, logistics, and more seats for growing buying houses.",
    features: [
      "Everything in Free",
      "Export cases, PI, MSC, BTB LC",
      "Trade cases and logistics",
      "Up to 5 users",
    ],
    popular: true,
    cta: "Upgrade to Business",
    href: "/signup?plan=p7_bh_business&tenant_type=buying_house",
    seeLocalPrice: true,
  },
  {
    id: "p7_bh_pro",
    code: "p7_bh_pro",
    name: "Pro",
    priceBDT: 9990,
    priceUSD: 89,
    users: "Up to 8 users",
    description: "Commission engine and buyer/supplier portals for professional buying houses.",
    features: [
      "Everything in Business",
      "Commission engine",
      "Buyer quotation and supplier portals",
      "Up to 8 users",
    ],
    popular: false,
    cta: "Upgrade to Pro",
    href: "/signup?plan=p7_bh_pro&tenant_type=buying_house",
    seeLocalPrice: true,
  },
  {
    id: "p7_factory_ops",
    code: "p7_factory_ops",
    name: "Factory Operations",
    priceBDT: null,
    priceUSD: null,
    users: "Negotiated seats",
    description: "Factory setup for woven, knit, sweater, composite, and denim — activated after confirmation.",
    features: [
      "Factory setup profiles and workforce units",
      "Pending activation with founder contact details",
      "Negotiated seats and pricing",
    ],
    popular: false,
    cta: "Register your factory",
    href: "/signup?plan=p7_factory_ops&tenant_type=manufacturer",
    seeLocalPrice: true,
  },
];

/** Number of features shown per plan in the homepage teaser. */
export const TEASER_FEATURE_COUNT = 4;

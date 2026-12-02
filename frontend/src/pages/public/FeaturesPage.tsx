import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import {
  Calculator,
  Package,
  Factory,
  Palette,
  FileText,
  Users,
  ShieldCheck,
  Brain,
  Landmark,
  ArrowRight,
  CheckCircle2,
  Layers,
  Zap,
  BarChart3,
  Globe,
  RefreshCw,
  ChevronDown,
} from "lucide-react";

/** Module sections that have their own solution page (src/config/solutionPages.ts). */
const MODULE_PAGE_LINKS: Record<string, { to: string; label: string }[]> = {
  "Accounting & Finance": [{ to: "/garment-accounting-software", label: "Garment accounting software" }],
  "Inventory Management": [{ to: "/garment-inventory-management-software", label: "Garment inventory management" }],
  "Production & WIP": [{ to: "/garment-production-management-software", label: "Garment production management" }],
  Merchandising: [
    { to: "/garment-merchandising-software", label: "Garment merchandising software" },
    { to: "/garment-costing-software", label: "Costing and consumption" },
  ],
  "Commercial & LC": [{ to: "/back-to-back-lc-management-software", label: "Back-to-back LC management" }],
  "AI & Analytics": [{ to: "/ai-garment-erp", label: "AI-powered garment ERP" }],
};

const modules = [
  {
    icon: Calculator,
    title: "Accounting & Finance",
    color: "bg-primary/10 text-primary",
    description: "Tally-inspired double-entry accounting built for garment industry workflows.",
    features: [
      "Chart of Accounts with hierarchical groups",
      "Voucher lifecycle: Draft → Approved → Posted",
      "Multi-currency support with BDT as base currency",
      "Trial Balance, Profit & Loss, Balance Sheet",
      "AR/AP aging reports with party-wise breakdowns",
      "Accounting period locks for financial control",
    ],
  },
  {
    icon: Package,
    title: "Inventory Management",
    color: "bg-status-success-subtle text-status-success-foreground",
    description: "Real-time visibility into every yard of fabric, cone of yarn, and carton of trims.",
    features: [
      "Real-time stock ledger with running balances",
      "Goods Received Notes (GRN) with quality checks",
      "Delivery challans with multi-warehouse support",
      "Lot/batch traceability from yarn to shipment",
      "Stock adjustments with approval workflows",
      "Multi-warehouse transfer management",
      "Optional Material Control hub — rolls/shade allocation, style control sheet, landed cost (company switch, off by default)",
    ],
  },
  {
    icon: Factory,
    title: "Production & WIP",
    color: "bg-brand-primary/10 text-brand-primary",
    description: "Track every stage from yarn receiving to packed cartons with real-time WIP visibility.",
    features: [
      "Production orders linked to sales orders",
      "Material consumption tracking vs BOM standards",
      "Cutting, sewing, finishing & packing modules",
      "IE/SMV efficiency tracking per operation",
      "Bundle tracking and line balancing tools",
    ],
  },
  {
    icon: Palette,
    title: "Merchandising",
    color: "bg-status-info-subtle text-status-info-foreground",
    description: "Centralized style management from buyer inquiry to shipment with full BOM control.",
    features: [
      "Style master with components & colorways",
      "BOM lifecycle: Draft → Approved → Locked",
      "Sample development tracking (Proto/Fit/PP/TOP)",
      "Buyer-wise costing sheets with margin analysis",
      "TNA/critical path management per order",
    ],
  },
  {
    icon: FileText,
    title: "Commercial & LC",
    color: "bg-primary/10 text-primary",
    description: "End-to-end LC management designed for export/import workflows.",
    features: [
      "Master LC / sales contract with document set",
      "Back-to-back LC for raw material import",
      "BTB utilization caps and discrepancy checks",
      "LC performance tracking against shipments",
      "Shipment workflow from booking to BL release",
    ],
  },
  {
    icon: Users,
    title: "HR & Payroll",
    color: "bg-status-neutral-subtle text-status-neutral-foreground",
    description: "Complete workforce management from hiring to payslips, built for factory environments.",
    features: [
      "Employee master with full profile management",
      "Automated payroll runs with tax calculations",
      "Attendance tracking with shift management",
      "Leave management with approval workflows",
    ],
  },
  {
    icon: ShieldCheck,
    title: "Quality Management",
    color: "bg-status-danger-subtle text-status-danger-foreground",
    description: "Ensure every shipment meets buyer standards with systematic QC workflows.",
    features: [
      "Inline, endline & final inspection workflows",
      "Lab testing management with results tracking",
      "CAPA lifecycle: Identify → Correct → Verify",
      "Returns management with root cause analysis",
    ],
  },
  {
    icon: Brain,
    title: "AI & Analytics",
    color: "bg-status-info-subtle text-status-info-foreground",
    description: "Governed AI that reads your ERP data, with a person confirming every action.",
    features: [
      "In-app AI assistant for search and Q&A on your data",
      "Document extraction into forms (review before save)",
      "Exception alerts with human confirmation",
      "Optional predictive delivery risk (switched on per company)",
    ],
  },
  {
    icon: Landmark,
    title: "Banking & Reconciliation",
    color: "bg-status-warning-subtle text-status-warning-foreground",
    description: "Streamline bank transactions and reconciliation with automated matching.",
    features: [
      "Multi-bank account management",
      "Bank statement import (CSV/Excel/MT940)",
      "Auto-matching with configurable rules",
      "Payment runs for batch vendor payments",
    ],
  },
];

const moduleImages: Record<number, { src: string; alt: string }> = {
  0: { src: "/images/finance-analytics.png", alt: "Finance Analytics Dashboard" },
  1: { src: "/images/inventory-visual.png", alt: "Inventory Management Visualization" },
  2: { src: "/images/production-visual.png", alt: "Production Automation Visualization" },
  7: { src: "/images/ai-brain-features.png", alt: "AI Neural Network Visualization" },
};

const featureFaqs = [
  { q: "What modules are included in Prime7 ERP?", a: "Prime7 includes Merchandising, Order & Commercial, Inventory, Production & WIP, Financial Accounting, HR & Payroll, Quality Management, and AI assistance — integrated in one platform. Some advanced packs (Material Control hub, Manufacturing Intelligence, portals) are switched on per company after go-live review." },
  { q: "Does Prime7 ERP include AI features?", a: "Yes. Prime7 includes a governed AI assistant, document-to-form extraction, and exception alerts that need a human confirm. Optional predictive intelligence packs are enabled per company after review — they are not always-on by default." },
  { q: "Can Prime7 ERP handle multiple warehouses?", a: "Yes. Prime7 ERP supports multi-warehouse management with real-time stock tracking, lot traceability, and inter-warehouse transfers." },
  { q: "Does Prime7 ERP support approval workflows?", a: "Yes. Prime7 ERP has configurable multi-level approval workflows for purchase orders, vouchers, production orders, and other documents with amount-based routing and segregation of duties." },
  { q: "Is Prime7 a full apparel PLM?", a: "Prime7 is a merchandising and order-execution ERP with styles, colorways, size scales, dual style/order BOM workflow, samples, inquiry tech files, and TNA. Structured buyer tech-pack authoring and CAD nesting links are on the near-term roadmap — we do not claim Centric-class PLM depth today." },
];

function ModuleVisual({ mod, index }: { mod: typeof modules[0]; index: number }) {
  const imageData = moduleImages[index];
  if (imageData) {
    return (
      <div className="relative rounded-2xl overflow-hidden shadow-xl border border-border">
        <picture>
          <source srcSet={imageData.src.replace(/\.png$/, ".webp")} type="image/webp" />
          <img src={imageData.src} alt={imageData.alt} width={1376} height={768} className="w-full h-auto" loading="lazy" />
        </picture>
        <div className="absolute inset-0 bg-gradient-to-t from-black/20 to-transparent pointer-events-none" />
      </div>
    );
  }
  return (
    <div className={`relative rounded-xl p-8 lg:p-12 ${mod.color.split(" ")[0]} border border-border-subtle overflow-hidden`}>
      <div className="absolute inset-0 border-2 border-transparent bg-gradient-to-br from-primary/10 via-transparent to-primary/5 rounded-xl pointer-events-none" />
      <mod.icon className="w-20 h-20 mx-auto mb-6 opacity-20 relative" />
      <div className="grid grid-cols-2 gap-4 relative">
        {mod.features.slice(0, 4).map((feature) => (
          <div key={feature} className="bg-white/80 rounded-lg p-3 text-center">
            <p className="text-xs font-medium text-text-secondary">{feature.split(",")[0]}</p>
          </div>
        ))}
      </div>
      <div className="absolute inset-x-0 bottom-0 h-16 bg-gradient-to-t from-white/40 to-transparent pointer-events-none rounded-b-2xl" />
    </div>
  );
}

export function FeaturesPage() {
  const [openFaq, setOpenFaq] = useState<number | null>(null);
  const { hash } = useLocation();

  // Landing module cards deep-link here (/features#merchandising); SPA navigation does not scroll to hashes.
  useEffect(() => {
    if (!hash) return;
    const el = document.getElementById(decodeURIComponent(hash.slice(1)));
    if (el) el.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [hash]);

  return (
    <>
      {/* Hero */}
      <section className="relative overflow-hidden bg-gradient-to-br from-primary/5 via-white to-white py-20 lg:py-28">
        <div className="absolute top-10 -right-20 w-72 h-72 bg-primary/10 rounded-full blur-3xl pointer-events-none" />
        <div className="absolute -bottom-10 -left-16 w-64 h-64 bg-primary/5 rounded-full blur-3xl pointer-events-none" />
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 text-center relative z-10">
          <div className="inline-flex items-center gap-2 bg-primary/10 text-primary px-4 py-1.5 rounded-full text-sm font-medium mb-6">
            <Layers className="w-4 h-4" />
            9 Integrated Modules
          </div>
          <h1 className="text-4xl md:text-5xl lg:text-6xl font-bold text-text-primary mb-6 leading-tight">
            Everything You Need to Run
            <br />
            <span className="text-primary">Your Garment Business</span>
          </h1>
          <p className="text-lg md:text-xl text-text-secondary max-w-3xl mx-auto mb-8 leading-relaxed">
            From buyer inquiry to LC realization, Prime7 ERP covers every aspect of garment manufacturing
            and export operations with deeply integrated modules.
          </p>
          <div className="flex flex-col sm:flex-row gap-4 justify-center">
            <Link to="/signup" className="inline-flex items-center justify-center gap-2 rounded-lg bg-primary px-8 py-3 text-base font-semibold text-white hover:bg-primary/90 transition-colors">
              Start Free Trial <ArrowRight className="w-4 h-4" />
            </Link>
            <Link to="/contact" className="inline-flex items-center justify-center gap-2 rounded-lg border border-primary/20 px-8 py-3 text-base font-semibold text-text-secondary hover:border-primary hover:text-primary hover:bg-primary/5 transition-colors">
              Request a Demo
            </Link>
          </div>
        </div>
      </section>

      {/* Module Quick Nav */}
      <section className="bg-white border-b sticky top-0 z-10">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="flex overflow-x-auto gap-1 py-3 scrollbar-hide">
            {modules.map((mod) => (
              <a
                key={mod.title}
                href={`#${mod.title.toLowerCase().replace(/[^a-z]/g, "-")}`}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-full text-sm font-medium text-text-secondary hover:bg-primary/5 hover:text-primary whitespace-nowrap transition-colors"
              >
                <mod.icon className="w-3.5 h-3.5" />
                {mod.title.split(" ")[0]}
              </a>
            ))}
          </div>
        </div>
      </section>

      {/* Module Detail Sections */}
      {modules.map((mod, index) => (
        <div key={mod.title}>
          {index > 0 && (
            <div className="h-px bg-gradient-to-r from-transparent via-primary/30 to-transparent" />
          )}
          <section
            id={mod.title.toLowerCase().replace(/[^a-z]/g, "-")}
            className={`py-16 lg:py-24 ${index % 2 === 0 ? "bg-white" : "bg-surface-subtle/50"}`}
          >
            <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
              <div className={`grid lg:grid-cols-2 gap-12 items-center ${index % 2 === 1 ? "lg:grid-flow-dense" : ""}`}>
                <div className={index % 2 === 1 ? "lg:col-start-2" : ""}>
                  <div className={`inline-flex items-center gap-2 px-3 py-1.5 rounded-lg ${mod.color} text-sm font-medium mb-4`}>
                    <mod.icon className="w-4 h-4" />
                    Module {index + 1} of 9
                  </div>
                  <h2 className="text-3xl md:text-4xl font-semibold text-text-primary mb-4">{mod.title}</h2>
                  <p className="text-lg text-text-secondary mb-8">{mod.description}</p>
                  <ul className="space-y-3">
                    {mod.features.map((feature) => (
                      <li key={feature} className="flex items-start gap-3">
                        <CheckCircle2 className="w-5 h-5 text-primary mt-0.5 flex-shrink-0" />
                        <span className="text-text-secondary">{feature}</span>
                      </li>
                    ))}
                  </ul>
                  {MODULE_PAGE_LINKS[mod.title]?.map((link) => (
                    <Link
                      key={link.to}
                      to={link.to}
                      className="mt-6 mr-6 inline-flex items-center gap-1.5 font-semibold text-primary hover:underline"
                    >
                      {link.label} <ArrowRight className="w-4 h-4" aria-hidden />
                    </Link>
                  ))}
                </div>
                <div className={index % 2 === 1 ? "lg:col-start-1" : ""}>
                  <ModuleVisual mod={mod} index={index} />
                </div>
              </div>
            </div>
          </section>
        </div>
      ))}

      {/* PLM & tech pack scope — honest boundary for analysts */}
      <section className="py-16 lg:py-24 bg-surface-subtle">
        <div className="max-w-4xl mx-auto px-4 sm:px-6 lg:px-8">
          <h2 className="text-3xl md:text-4xl font-semibold text-text-primary mb-4 text-center">
            PLM &amp; tech pack scope
          </h2>
          <p className="text-lg text-text-secondary text-center mb-10 leading-relaxed">
            Prime7 is a merchandising and order-execution ERP for factories and buying houses — not a
            Centric-class design PLM. Here is what is native today versus what is on the roadmap.
          </p>
          <div className="grid md:grid-cols-2 gap-6">
            <div className="rounded-xl border border-border bg-surface-raised p-6">
              <h3 className="font-semibold text-text-primary mb-3">Native today</h3>
              <ul className="space-y-2 text-sm text-text-secondary">
                {[
                  "Styles with colorways, components, and size scales",
                  "Style BOM and order BOM with submit / approve / freeze / revise-from-frozen",
                  "Samples (proto / fit / PP / TOP) with tasks and comments",
                  "Inquiry tech file attachments",
                  "Optional structured Tech Pack MVP (POM, construction notes, PDF) — company switch",
                  "TNA / follow-up calendars with milestone gates",
                  "Quotation costing (including optional dozen-first mode)",
                ].map((line) => (
                  <li key={line} className="flex items-start gap-2">
                    <CheckCircle2 className="w-4 h-4 text-primary mt-0.5 flex-shrink-0" />
                    {line}
                  </li>
                ))}
              </ul>
            </div>
            <div className="rounded-xl border border-border bg-surface-raised p-6">
              <h3 className="font-semibold text-text-primary mb-3">Near-term roadmap</h3>
              <ul className="space-y-2 text-sm text-text-secondary">
                {[
                  "Richer tech-pack artwork workflows and collaborative buyer markup",
                  "CAD nesting file import (Gerber / Lectra links)",
                  "Lab-dip science domain beyond TNA milestones",
                ].map((line) => (
                  <li key={line} className="flex items-start gap-2">
                    <span className="mt-1 h-1.5 w-1.5 rounded-full bg-text-muted flex-shrink-0" />
                    {line}
                  </li>
                ))}
              </ul>
              <p className="mt-4 text-xs text-text-muted">
                See also{" "}
                <Link to="/integrations" className="text-primary hover:underline">
                  Integrations &amp; API
                </Link>{" "}
                and the{" "}
                <Link to="/changelog" className="text-primary hover:underline">
                  changelog
                </Link>
                .
              </p>
            </div>
          </div>
        </div>
      </section>

      {/* Integration Highlights */}
      <section className="relative overflow-hidden py-16 lg:py-24 bg-gradient-to-br from-primary/5 to-white">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 text-center relative z-10">
          <div className="inline-flex items-center gap-2 bg-primary/10 text-primary px-4 py-1.5 rounded-full text-sm font-medium mb-6">
            <RefreshCw className="w-4 h-4" />
            Unified Platform
          </div>
          <h2 className="text-3xl md:text-4xl font-semibold text-text-primary mb-4">Seamlessly Connected</h2>
          <p className="text-lg text-text-secondary max-w-3xl mx-auto mb-12 leading-relaxed">
            Every module in Prime7 ERP shares a single source of truth. When merchandising creates a BOM,
            inventory knows what to order. When production consumes material, accounting records the cost.
          </p>
          <div className="grid md:grid-cols-3 gap-8 max-w-4xl mx-auto">
            <div className="bg-white rounded-xl p-6 shadow-sm border border-border-subtle hover:border-primary/20 transition-colors">
              <Globe className="w-10 h-10 text-primary mx-auto mb-4" />
              <h3 className="text-lg font-semibold text-text-primary mb-2">Single Source of Truth</h3>
              <p className="text-text-secondary text-sm">One database, one login, one platform.</p>
            </div>
            <div className="bg-white rounded-xl p-6 shadow-sm border border-border-subtle hover:border-primary/20 transition-colors">
              <Zap className="w-10 h-10 text-primary mx-auto mb-4" />
              <h3 className="text-lg font-semibold text-text-primary mb-2">Automatic Workflows</h3>
              <p className="text-text-secondary text-sm">GRN updates stock and triggers accounting entries.</p>
            </div>
            <div className="bg-white rounded-xl p-6 shadow-sm border border-border-subtle hover:border-primary/20 transition-colors">
              <BarChart3 className="w-10 h-10 text-primary mx-auto mb-4" />
              <h3 className="text-lg font-semibold text-text-primary mb-2">Cross-Module Analytics</h3>
              <p className="text-text-secondary text-sm">AI insights across production, inventory, and finance.</p>
            </div>
          </div>
        </div>
      </section>

      {/* FAQ */}
      <section className="py-16 lg:py-24 bg-white">
        <div className="max-w-3xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="text-center mb-12">
            <h2 className="text-3xl md:text-4xl font-semibold text-text-primary mb-4">Frequently Asked Questions</h2>
            <p className="text-lg text-text-secondary">Common questions about Prime7 ERP features and capabilities.</p>
          </div>
          <div className="space-y-3">
            {featureFaqs.map((faq, i) => (
              <div key={i} className="border border-primary/20 rounded-xl overflow-hidden hover:border-primary/30 transition-colors">
                <button
                  type="button"
                  onClick={() => setOpenFaq(openFaq === i ? null : i)}
                  className="w-full flex items-center justify-between px-6 py-5 text-left hover:bg-primary/5 transition-colors"
                >
                  <span className="font-semibold text-text-primary pr-4">{faq.q}</span>
                  <ChevronDown className={`h-5 w-5 text-text-muted shrink-0 transition-transform duration-200 ${openFaq === i ? "rotate-180" : ""}`} />
                </button>
                {openFaq === i && (
                  <div className="px-6 pb-5 text-text-secondary leading-relaxed border-t border-border-subtle pt-4">{faq.a}</div>
                )}
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* CTA */}
      <section className="relative overflow-hidden py-16 lg:py-24 bg-primary">
        <div className="max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 text-center relative z-10">
          <h2 className="text-3xl md:text-4xl font-bold text-white mb-4">See It in Action</h2>
          <p className="text-lg text-white/90 mb-8 max-w-2xl mx-auto leading-relaxed">
            Experience how Prime7 ERP can transform your garment manufacturing operations.
          </p>
          <div className="flex flex-col sm:flex-row gap-4 justify-center">
            <Link to="/signup" className="inline-flex items-center justify-center gap-2 rounded-lg bg-surface-raised text-primary px-8 py-3 text-base font-semibold hover:bg-surface-subtle transition-colors">
              Start Free Trial <ArrowRight className="w-4 h-4" />
            </Link>
            <Link to="/contact" className="inline-flex items-center justify-center gap-2 rounded-lg border border-white/50 text-white px-8 py-3 text-base font-semibold hover:bg-white/10 transition-colors">
              Contact Sales
            </Link>
          </div>
        </div>
      </section>
    </>
  );
}

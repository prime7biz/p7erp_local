import { useEffect, useRef, useState } from "react";
import { Helmet } from "react-helmet-async";
import { Link } from "react-router-dom";
import { motion, useInView } from "framer-motion";
import { trackEvent } from "@/lib/analytics";
import { jsonLd } from "@/utils/jsonLd";
import { PRICING_PLANS, TEASER_FEATURE_COUNT } from "@/data/marketing/pricingPlans";
import {
  Palette,
  FileText,
  Package,
  Factory,
  Calculator,
  Users,
  ShieldCheck,
  Brain,
  Landmark,
  ArrowRight,
  CheckCircle2,
  XCircle,
  Lock,
  Shield,
  Server,
  TrendingUp,
  AlertTriangle,
  Lightbulb,
  ChevronDown,
  BarChart3,
  Clock,
  type LucideIcon,
} from "lucide-react";
import { ModuleCardMotif, type ModuleMotif } from "@/components/public/landing/ModuleCardMotif";
import { InstallAppLink } from "@/components/public/InstallAppLink";
import { PWA_ENABLED } from "@/lib/pwa/appUpdate";
import {
  BeforeAfterSection,
  HeroEnhancedSection,
  InteractiveProcessFlowSection,
  LandingTrustHighlights,
  LandingTrustLogoStrip,
  StickyCtaBar,
  TestimonialsSection,
  TrustBadgesBar,
  FloatingActions,
} from "@/components/public/landing/LandingEnhancements";

const modules: { icon: LucideIcon; title: string; description: string; href: string; motif: ModuleMotif }[] = [
  // Modules with their own solution page link there (src/config/solutionPages.ts); the rest use
  // FeaturesPage section ids (title lowercased, non-letters → "-").
  { icon: Palette, title: "Merchandising & Styles", description: "Manage style libraries, BOMs, samples, TNA, and buyer requirements in a centralized hub.", href: "/garment-merchandising-software", motif: "swatches" },
  { icon: FileText, title: "Order & Commercial", description: "Handle export LC / MSC, PI, BTB utilization, and commercial documents for garment exporters.", href: "/back-to-back-lc-management-software", motif: "document" },
  { icon: Package, title: "Inventory & Warehouse", description: "Real-time stock tracking, lot traceability, GRN processing, and multi-warehouse management.", href: "/garment-inventory-management-software", motif: "grid" },
  { icon: Factory, title: "Production & WIP", description: "Track cutting, sewing, finishing, and packing with real-time WIP visibility across lines.", href: "/garment-production-management-software", motif: "flow" },
  { icon: Calculator, title: "Accounting & Finance", description: "Double-entry bookkeeping, voucher management, financial statements, and tax compliance.", href: "/garment-accounting-software", motif: "bars" },
  { icon: Users, title: "HR & Payroll", description: "Employee records, attendance, leave management, and automated payroll with compliance.", href: "/features#hr---payroll", motif: "people" },
  { icon: ShieldCheck, title: "Quality Management", description: "Inline, endline, and final inspections with AQL standards, CAPA tracking, and audit reports.", href: "/features#quality-management", motif: "checklist" },
  { icon: Brain, title: "AI Analytics", description: "Governed AI assistant, document extraction, and exception alerts with human confirmation — optional predictive packs per company.", href: "/ai-garment-erp", motif: "nodes" },
  { icon: Landmark, title: "Bank Reconciliation", description: "Automated bank statement matching, reconciliation reports, and cash flow monitoring.", href: "/features#banking---reconciliation", motif: "ledger" },
];

const faqs = [
  { q: "What is Prime7 ERP?", a: "Prime7 ERP is an AI-powered cloud ERP system designed specifically for garment manufacturers and buying houses. It covers merchandising, production, inventory, LC management, accounting, and HR in one unified platform." },
  { q: "How long does it take to implement Prime7 ERP?", a: "Most factories are up and running within 2-4 weeks. Our team handles data migration, training, and configuration. You can start with core modules and add more as needed." },
  { q: "Is Prime7 ERP suitable for small garment factories?", a: "Yes. Prime7 offers flexible plans for factories of all sizes. The system scales as your business grows." },
  { q: "Does Prime7 support multi-currency and LC management?", a: "Yes. Prime7 has multi-currency support and Letter of Credit management including back-to-back LC, utilization tracking, discrepancy checks, LC performance views, and commercial document management." },
  { q: "Can I try Prime7 ERP before purchasing?", a: "Yes, we offer a free trial with full access to core features. No credit card required." },
];

function FAQItem({ q, a }: { q: string; a: string }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="border border-border rounded-xl overflow-hidden hover:border-brand-primary/25 transition-colors">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        className="w-full flex items-center justify-between px-4 py-4 text-left hover:bg-surface-subtle/50 transition-colors sm:px-6 sm:py-5"
      >
        <span className="font-semibold text-text-primary pr-4">{q}</span>
        <ChevronDown className={`h-5 w-5 text-text-muted shrink-0 transition-transform duration-200 ${open ? "rotate-180" : ""}`} />
      </button>
      {/* Always in the HTML (crawlers and the FAQ JSON-LD need the answer); hidden until opened. */}
      <div
        hidden={!open}
        className="border-t border-border-subtle px-4 pb-4 pt-3 text-text-secondary leading-relaxed max-w-3xl sm:px-6 sm:pb-5 sm:pt-4"
      >
        {a}
      </div>
    </div>
  );
}

function GradientDivider() {
  return <div className="h-px w-full bg-gradient-to-r from-transparent via-brand-primary/30 to-transparent" />;
}

const btnPrimary =
  "inline-flex items-center justify-center rounded-lg bg-brand-primary px-6 py-3 text-base font-semibold text-brand-primary-foreground shadow-lg hover:bg-brand-primary/90 transition-colors";
const btnOutline =
  "inline-flex items-center justify-center rounded-lg border border-white/30 bg-transparent px-6 py-3 text-base font-semibold text-white hover:bg-surface-raised/10 transition-colors";

function DashboardSection() {
  const ref = useRef<HTMLDivElement>(null);
  const isInView = useInView(ref, { once: true, amount: 0.2 });
  return (
    <section ref={ref} className="py-20 lg:py-28 bg-surface-subtle" aria-labelledby="dashboard-heading">
      <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8">
        <p className="text-sm font-medium text-brand-primary uppercase tracking-wide mb-3 text-center">Your command center</p>
        <h2 id="dashboard-heading" className="font-display text-3xl sm:text-4xl font-semibold tracking-tight text-text-primary mb-5 text-center">Prime7 ERP Dashboard</h2>
        <p className="text-lg text-text-secondary max-w-2xl mx-auto text-center mb-12 leading-relaxed">
          Live production snapshots, line efficiency, and unified insights across operations, finance, and planning — in one place.
        </p>
        <motion.div
          initial={{ opacity: 0, y: 24 }}
          animate={isInView ? { opacity: 1, y: 0 } : {}}
          transition={{ duration: 0.5, ease: "easeOut" }}
          className="rounded-2xl overflow-hidden border border-border bg-surface-raised shadow-xl shadow-border/60 hover:shadow-2xl hover:shadow-brand-primary/10 transition-shadow duration-500"
          style={{ boxShadow: isInView ? "0 25px 50px -12px rgba(0,0,0,0.15), 0 0 0 1px rgba(0,0,0,0.05)" : undefined }}
        >
          <motion.div
            initial={{ scale: 0.98 }}
            animate={isInView ? { scale: 1 } : { scale: 0.98 }}
            transition={{ duration: 0.6, ease: "easeOut" }}
            className="relative"
          >
            <picture>
              <source srcSet="/images/prime7-dashboard.webp" type="image/webp" />
              <img
                src="/images/prime7-dashboard.png"
                alt="Prime7 ERP home dashboard with pending approvals, overdue TNA tasks, critical alerts and order KPIs"
                width={1440}
                height={900}
                className="w-full h-auto"
                loading="lazy"
              />
            </picture>
          </motion.div>
        </motion.div>
      </div>
    </section>
  );
}

export function Landing() {
  const [showBdBanner, setShowBdBanner] = useState(true);

  useEffect(() => {
    const dismissed = sessionStorage.getItem("bd_banner_dismissed");
    if (dismissed === "1") setShowBdBanner(false);
  }, []);

  return (
    <div className="min-h-screen flex flex-col">
      <StickyCtaBar />
      <FloatingActions />

      {/* Optional BD banner - same as reference */}
      {showBdBanner && (
        <div className="bg-brand-primary text-brand-primary-foreground py-2.5 px-4 text-center text-sm relative">
          <div className="max-w-7xl mx-auto flex items-center justify-center gap-2 flex-wrap">
            <span>🇧🇩 Browsing from Bangladesh?</span>
            <Link to="/erp-bangladesh" className="underline font-semibold hover:text-white/90">
              View Bangladesh-specific ERP features →
            </Link>
            <button
              type="button"
              onClick={() => {
                setShowBdBanner(false);
                sessionStorage.setItem("bd_banner_dismissed", "1");
              }}
              className="text-white/70 hover:text-white sm:absolute sm:right-3 sm:top-1/2 sm:-translate-y-1/2"
              aria-label="Dismiss Bangladesh banner"
            >
              <span aria-hidden="true">✕</span>
            </button>
          </div>
        </div>
      )}

      <HeroEnhancedSection />
      <LandingTrustLogoStrip />
      <TrustBadgesBar />
      <BeforeAfterSection />
      <TestimonialsSection />

      {/* Dashboard preview — Prime7 ERP at a glance */}
      <DashboardSection />

      {/* Demo Video — value: see the product */}
      <section className="py-20 lg:py-28 bg-surface-raised" aria-labelledby="demo-heading">
        <div className="max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 text-center">
          <p className="text-sm font-medium text-brand-primary uppercase tracking-wide mb-3">See it in action</p>
          <h2 id="demo-heading" className="font-display text-3xl sm:text-4xl font-semibold tracking-tight text-text-primary mb-5">See Prime7 ERP in Action</h2>
          <p className="text-lg text-text-secondary mb-10 max-w-2xl mx-auto leading-relaxed">
            A short walkthrough of how garment manufacturers run their operation — from order to shipment — in one platform.
          </p>
          <div className="relative bg-gray-900 rounded-2xl overflow-hidden aspect-video shadow-2xl border border-border">
            {/* preload="metadata" avoids downloading the ~11 MB file until the visitor presses play. */}
            <video
              className="w-full h-full object-contain"
              controls
              playsInline
              preload="metadata"
              poster="/images/prime7-dashboard.webp"
            >
              <source src="/demo-intro.mp4" type="video/mp4" />
              Your browser does not support the video tag.
            </video>
          </div>
        </div>
      </section>

      {/* Problem-Solution — value: why Prime7 */}
      <section className="py-20 lg:py-24 bg-surface-raised" aria-labelledby="why-prime7-heading">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="text-center mb-16">
            <p className="text-sm font-medium text-brand-primary uppercase tracking-wide mb-2">Why choose Prime7</p>
            <h2 id="why-prime7-heading" className="font-display text-3xl sm:text-4xl font-semibold tracking-tight text-text-primary">Why Garment Factories Choose Prime7</h2>
            <p className="mt-4 text-lg text-text-secondary max-w-3xl mx-auto leading-relaxed">
              We understand the unique challenges of the garment industry and built solutions that address them head-on.
            </p>
          </div>
          <div className="grid md:grid-cols-2 gap-10 lg:gap-16">
            <motion.div initial={{ opacity: 0, y: 12 }} whileInView={{ opacity: 1, y: 0 }} viewport={{ once: true, amount: 0.2 }}>
              <h3 className="text-xl font-semibold text-status-danger-foreground mb-6 flex items-center gap-2">
                <XCircle className="h-6 w-6" />
                The Challenges RMG Manufacturers Face
              </h3>
              <div className="space-y-5">
                {[
                  { title: "Disconnected Excel Spreadsheets", desc: "Critical data scattered across dozens of files with no single source of truth." },
                  { title: "LC Deadline Misses", desc: "Missed shipment dates and LC expiry leading to financial penalties and buyer dissatisfaction." },
                  { title: "Costing Errors", desc: "Manual cost calculations resulting in underquoting, margin erosion, and lost profits." },
                  { title: "Compliance Gaps", desc: "Difficulty maintaining audit trails for buyer audits, social compliance, and regulatory requirements." },
                ].map((item) => (
                  <div key={item.title} className="flex gap-4 p-4 rounded-xl bg-status-danger-subtle border border-status-danger/20">
                    <div className="shrink-0 mt-0.5">
                      <div className="h-8 w-8 rounded-lg bg-status-danger-subtle flex items-center justify-center">
                        <XCircle className="h-4 w-4 text-status-danger-foreground" />
                      </div>
                    </div>
                    <div>
                      <h4 className="font-semibold text-text-primary">{item.title}</h4>
                      <p className="text-sm text-text-secondary mt-1">{item.desc}</p>
                    </div>
                  </div>
                ))}
              </div>
            </motion.div>
            <motion.div initial={{ opacity: 0, y: 12 }} whileInView={{ opacity: 1, y: 0 }} viewport={{ once: true, amount: 0.2 }} transition={{ delay: 0.1 }}>
              <h3 className="text-xl font-semibold text-brand-primary mb-6 flex items-center gap-2">
                <CheckCircle2 className="h-6 w-6" />
                How Prime7 Solves Them
              </h3>
              <div className="space-y-5">
                {[
                  { title: "Unified Platform", desc: "All departments — merchandising, production, inventory, accounts — connected in one cloud system." },
                  { title: "TNA Alerts & Tracking", desc: "Automated Time & Action calendar with real-time alerts so you never miss a critical deadline.", link: "/features" },
                  { title: "AI-Powered Costing", desc: "Intelligent cost estimation using historical data, material prices, and production benchmarks.", link: "/features" },
                  { title: "Complete Audit Trails", desc: "Every action logged with timestamps, user tracking, and full compliance documentation." },
                ].map((item) => (
                  <div key={item.title} className="flex gap-4 p-4 rounded-xl bg-brand-primary/5 border border-brand-primary/20">
                    <div className="shrink-0 mt-0.5">
                      <div className="h-8 w-8 rounded-lg bg-brand-primary/10 flex items-center justify-center">
                        <CheckCircle2 className="h-4 w-4 text-brand-primary" />
                      </div>
                    </div>
                    <div>
                      <h4 className="font-semibold text-text-primary">
                        {item.link ? (
                          <Link to={item.link} className="text-brand-primary hover:underline">{item.title}</Link>
                        ) : (
                          item.title
                        )}
                      </h4>
                      <p className="text-sm text-text-secondary mt-1">{item.desc}</p>
                    </div>
                  </div>
                ))}
              </div>
            </motion.div>
          </div>
        </div>
      </section>

      <GradientDivider />

      {/* Core Modules Grid — value: integrated platform */}
      <section className="relative py-20 lg:py-24 bg-gradient-to-b from-primary/5 to-surface-subtle overflow-hidden" aria-labelledby="modules-heading">
        <div className="absolute inset-0 pointer-events-none opacity-40" style={{ backgroundImage: "radial-gradient(circle, rgba(0,0,0,0.06) 1px, transparent 1px)", backgroundSize: "24px 24px" }} />
        <div className="absolute -top-20 -right-20 w-96 h-96 bg-brand-primary/10 rounded-full blur-3xl pointer-events-none" />
        <div className="absolute bottom-0 -left-20 w-80 h-80 bg-brand-primary/5 rounded-full blur-3xl pointer-events-none" />
        <div className="relative max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="text-center mb-16">
            <p className="text-sm font-medium text-brand-primary uppercase tracking-wide mb-2">Integrated platform</p>
            <h2 id="modules-heading" className="font-display text-3xl sm:text-4xl font-semibold tracking-tight text-text-primary">Everything You Need, All in One Place</h2>
            <p className="mt-4 text-lg text-text-secondary max-w-3xl mx-auto leading-relaxed">
              9 integrated modules covering every aspect of garment manufacturing and export operations.
            </p>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
            {modules.map((mod) => (
              <Link
                key={mod.title}
                to={mod.href}
                className="group relative block h-full overflow-hidden rounded-xl border border-border-subtle bg-surface-raised p-6 shadow-sm transition-all duration-300 hover:-translate-y-1 hover:border-brand-primary/30 hover:shadow-card-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-focus-ring focus-visible:ring-offset-2"
              >
                <ModuleCardMotif motif={mod.motif} />
                <div className="relative">
                  <div className="h-12 w-12 rounded-xl bg-brand-primary/10 flex items-center justify-center mb-4 group-hover:bg-brand-primary/15 transition-colors">
                    <mod.icon className="h-6 w-6 text-brand-primary" aria-hidden />
                  </div>
                  <h3 className="text-lg font-semibold text-text-primary">{mod.title}</h3>
                  <p className="mt-2 text-sm text-text-secondary leading-relaxed">{mod.description}</p>
                  <span className="inline-flex items-center gap-1 mt-3 text-sm text-brand-pressed font-medium group-hover:underline">
                    Learn more <span className="sr-only">about {mod.title}</span>
                    <ArrowRight className="h-3.5 w-3.5" aria-hidden />
                  </span>
                </div>
              </Link>
            ))}
          </div>
          <div className="mt-12 text-center">
            <p className="text-sm text-text-muted mb-4">Learn more from our resources</p>
            <div className="flex flex-wrap justify-center gap-3">
              <Link to="/resources/what-is-erp-garment-manufacturing" className="text-sm text-brand-primary hover:underline">What is Garment ERP? →</Link>
              <Link to="/resources/how-to-choose-garments-erp-software-bangladesh" className="text-sm text-brand-primary hover:underline">How to Choose Garments ERP Software →</Link>
              <Link to="/resources/signs-factory-needs-erp" className="text-sm text-brand-primary hover:underline">5 Signs You Need ERP →</Link>
              <Link to="/resources/ai-transforming-apparel-industry" className="text-sm text-brand-primary hover:underline">AI in Apparel Industry →</Link>
            </div>
          </div>
        </div>
      </section>

      <GradientDivider />

      <InteractiveProcessFlowSection />

      <LandingTrustHighlights />

      <GradientDivider />

      {/* AI Highlights */}
      <section className="relative py-16 lg:py-24 bg-gradient-to-br from-gray-900 via-gray-900 to-gray-900 text-white overflow-hidden">
        <div className="absolute inset-0 pointer-events-none opacity-[0.07]" style={{ backgroundImage: "url(/images/tech-pattern.svg)", backgroundSize: "cover", backgroundPosition: "center" }} />
        <div className="absolute top-10 left-[10%] w-2 h-2 bg-brand-primary/50 rounded-full pointer-events-none animate-pulse" />
        <div className="absolute top-[30%] right-[8%] w-2.5 h-2.5 bg-brand-primary/40 rounded-full pointer-events-none animate-pulse" style={{ animationDelay: "1s" }} />
        <div className="relative max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="grid lg:grid-cols-2 gap-12 items-center mb-16">
            <div>
              <div className="inline-flex items-center gap-2 bg-brand-primary/15 border border-brand-primary/20 rounded-full px-4 py-1.5 mb-6">
                <Brain className="h-4 w-4 text-brand-primary" />
                <span className="text-sm text-brand-muted font-medium">Artificial Intelligence</span>
              </div>
              <h2 className="font-display text-3xl sm:text-4xl font-semibold tracking-tight">AI That Understands Your Business</h2>
              <p className="mt-4 text-lg text-white/90 max-w-xl leading-relaxed">
                AI that reads your own ERP data to answer questions, flag exceptions and suggest next steps, with a person confirming every action.
              </p>
              <Link to="/ai-garment-erp" className="mt-6 inline-flex items-center gap-2 text-sm font-semibold text-brand-muted hover:text-white">
                How AI works in Prime7 ERP <ArrowRight className="h-4 w-4" aria-hidden />
              </Link>
            </div>
            <div className="flex justify-center lg:justify-end">
              <div className="relative w-64 h-64 sm:w-80 sm:h-80">
                <div className="absolute inset-0 bg-gradient-to-br from-brand-primary/20 to-brand-primary/20 rounded-full blur-2xl pointer-events-none" />
                <img src="/images/ai-brain.svg" alt="AI analytics" width={512} height={512} className="relative w-full h-full object-contain drop-shadow-2xl" loading="lazy" />
              </div>
            </div>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-8">
            {[
              { icon: TrendingUp, title: "Demand Forecasting", description: "Predict material needs based on historical order patterns, seasonal trends, and buyer behavior to optimize procurement." },
              { icon: AlertTriangle, title: "Anomaly Detection", description: "Automatically flag unusual transactions, cost overruns, and production bottlenecks before they impact your bottom line." },
              { icon: Lightbulb, title: "Smart Recommendations", description: "Get actionable suggestions to optimize inventory levels, production scheduling, and cash flow management." },
            ].map((item) => (
              <div key={item.title} className="bg-surface-raised/5 backdrop-blur-sm border border-white/10 rounded-xl p-8 hover:bg-surface-raised/10 transition-all duration-300">
                <div className="h-14 w-14 rounded-xl bg-brand-primary flex items-center justify-center mb-6 shadow-lg">
                  <item.icon className="h-7 w-7 text-white" />
                </div>
                <h3 className="text-xl font-semibold mb-3">{item.title}</h3>
                <p className="text-white/90 leading-relaxed">{item.description}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      <GradientDivider />

      {/* Security */}
      <section className="py-20 lg:py-24 bg-surface-raised">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="text-center mb-12">
            <h2 className="font-display text-3xl sm:text-4xl font-semibold tracking-tight text-text-primary">Enterprise-Grade Security</h2>
            <p className="mt-4 text-lg text-text-secondary max-w-3xl mx-auto leading-relaxed">
              Your business data is protected by encrypted connections, role-based access, audit logs and company-level data separation.
            </p>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-6 max-w-4xl mx-auto">
            {[
              { icon: Lock, title: "Encrypted Connections", desc: "All traffic uses HTTPS, and passwords are stored as bcrypt hashes." },
              { icon: Shield, title: "Role-Based Access", desc: "Granular permissions ensure users only see what they need." },
              { icon: BarChart3, title: "Audit Logging", desc: "Important actions are recorded with user and time for accountability." },
              { icon: Server, title: "Multi-Tenant Isolation", desc: "Every record belongs to one company, and access is checked on each request." },
            ].map((item) => (
              <div key={item.title} className="text-center p-6 rounded-xl bg-surface-subtle border border-border">
                <div className="h-12 w-12 rounded-xl bg-brand-primary/10 flex items-center justify-center mx-auto mb-4">
                  <item.icon className="h-6 w-6 text-brand-primary" />
                </div>
                <h3 className="font-semibold text-text-primary mb-2">{item.title}</h3>
                <p className="text-sm text-text-secondary">{item.desc}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Pricing Teaser */}
      <section className="py-20 lg:py-28 bg-surface-subtle">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="text-center mb-16">
            <h2 className="font-display text-3xl sm:text-4xl font-semibold tracking-tight text-text-primary">Simple, Transparent Pricing</h2>
            <p className="mt-5 text-lg text-text-secondary max-w-2xl mx-auto leading-relaxed">
              Choose the plan that fits your factory. No hidden fees — no long-term contracts.
            </p>
          </div>
          <div className="max-w-5xl mx-auto mb-12 flex flex-col gap-4 rounded-2xl border border-accent-secondary/30 bg-accent-secondary-subtle p-5 sm:flex-row sm:items-center sm:justify-between sm:p-6">
            <div className="flex items-start gap-4">
              <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-accent-secondary text-accent-secondary-foreground">
                <Calculator className="h-5 w-5" aria-hidden />
              </div>
              <div>
                <p className="font-semibold text-text-primary">Not sure which plan pays off?</p>
                <p className="mt-1 text-sm text-text-secondary">
                  Enter your admin team size, weekly admin hours and salaries to estimate the time your team could get back.
                </p>
              </div>
            </div>
            <Link
              to="/roi-calculator"
              onClick={() => trackEvent("cta_click", { cta: "roi_calculator", from: "landing_pricing" })}
              className="inline-flex min-h-[44px] shrink-0 items-center justify-center gap-2 rounded-lg bg-gray-900 px-5 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-gray-900/85"
            >
              Calculate your ROI
              <ArrowRight className="h-4 w-4" aria-hidden />
            </Link>
          </div>
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-8 max-w-md lg:max-w-5xl mx-auto items-stretch">
            {PRICING_PLANS.map((p) => ({
              name: p.name,
              price: p.priceBDT === null ? "Custom" : `BDT ${p.priceBDT.toLocaleString("en-BD")}`,
              period: p.priceBDT === null ? "" : "/mo",
              users: p.users,
              features: p.features.slice(0, TEASER_FEATURE_COUNT),
              highlighted: p.popular,
            })).map((plan) => (
              <div
                key={plan.name}
                className={`relative rounded-xl border bg-surface-raised p-8 lg:p-10 flex flex-col ${
                  plan.highlighted
                    ? "ring-2 ring-brand-primary shadow-xl shadow-border/60 lg:scale-105 z-10"
                    : "border-border shadow-sm"
                }`}
              >
                {plan.highlighted && (
                  <div className="absolute -top-3 left-1/2 -translate-x-1/2 bg-brand-primary text-brand-primary-foreground text-xs font-bold px-4 py-1.5 rounded-full shadow-sm">
                    Most Popular
                  </div>
                )}
                <h3 className="text-lg font-semibold text-text-primary">{plan.name}</h3>
                <div className="mt-4 flex items-baseline gap-1 whitespace-nowrap">
                  <span className="text-3xl xl:text-4xl font-extrabold tracking-tight text-text-primary">{plan.price}</span>
                  {plan.period && <span className="text-sm text-text-muted">{plan.period}</span>}
                </div>
                <p className="mt-2 text-sm text-text-muted">{plan.users}</p>
                <ul className="mt-6 space-y-3 flex-1">
                  {plan.features.map((f) => (
                    <li key={f} className="flex items-center gap-3 text-sm">
                      <CheckCircle2 className="h-4 w-4 shrink-0 text-brand-primary" />
                      <span className="text-text-secondary">{f}</span>
                    </li>
                  ))}
                </ul>
                <Link
                  to="/pricing"
                  className={`block w-full mt-8 rounded-lg text-center font-semibold py-3 transition-colors ${
                    plan.highlighted ? "bg-brand-primary text-brand-primary-foreground hover:bg-brand-primary/90" : "bg-brand-primary text-white hover:bg-brand-hover"
                  }`}
                >
                  {plan.name === "Enterprise" ? "Contact Sales" : "Get Started"}
                </Link>
              </div>
            ))}
          </div>
          <div className="text-center mt-10">
            <Link to="/pricing" className="inline-flex items-center gap-2 rounded-lg border border-brand-primary/20 px-5 py-2.5 text-text-secondary font-medium hover:border-brand-primary hover:text-brand-primary hover:bg-brand-primary/5 transition-colors">
              View Full Pricing
              <ArrowRight className="h-4 w-4" />
            </Link>
          </div>
        </div>
      </section>

      <Helmet>
        <script type="application/ld+json">
          {jsonLd({
            "@context": "https://schema.org",
            "@type": "FAQPage",
            mainEntity: faqs.map((f) => ({
              "@type": "Question",
              name: f.q,
              acceptedAnswer: { "@type": "Answer", text: f.a },
            })),
          })}
        </script>
      </Helmet>
      {/* FAQ */}
      <section className="py-20 lg:py-24 bg-surface-raised">
        <div className="max-w-3xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="text-center mb-16">
            <h2 className="font-display text-3xl sm:text-4xl font-semibold tracking-tight text-text-primary">Frequently Asked Questions</h2>
            <p className="mt-4 text-lg text-text-secondary max-w-3xl mx-auto leading-relaxed">Common questions from garment manufacturers considering Prime7 ERP.</p>
          </div>
          <div className="space-y-4">
            {faqs.map((faq) => (
              <FAQItem key={faq.q} q={faq.q} a={faq.a} />
            ))}
          </div>
        </div>
      </section>

      {/* Explore More */}
      <section className="py-20 lg:py-24 bg-surface-subtle border-t border-border-subtle">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="text-center mb-8">
            <h2 className="font-display text-3xl sm:text-4xl font-semibold tracking-tight text-text-primary">Explore More</h2>
          </div>
          <div className="flex flex-wrap items-center justify-center gap-4 sm:gap-6">
            <Link to="/garments-erp" className="inline-flex items-center gap-1.5 px-5 py-2.5 rounded-lg bg-surface-raised border border-brand-primary/20 text-sm font-medium text-text-secondary hover:border-brand-primary hover:text-brand-primary hover:bg-brand-primary/5 transition-colors shadow-sm">
              Garments ERP <ArrowRight className="h-3.5 w-3.5" />
            </Link>
            <Link to="/buying-house-erp" className="inline-flex items-center gap-1.5 px-5 py-2.5 rounded-lg bg-surface-raised border border-brand-primary/20 text-sm font-medium text-text-secondary hover:border-brand-primary hover:text-brand-primary hover:bg-brand-primary/5 transition-colors shadow-sm">
              Buying House ERP <ArrowRight className="h-3.5 w-3.5" />
            </Link>
            <Link to="/features" className="inline-flex items-center gap-1.5 px-5 py-2.5 rounded-lg bg-surface-raised border border-brand-primary/20 text-sm font-medium text-text-secondary hover:border-brand-primary hover:text-brand-primary hover:bg-brand-primary/5 transition-colors shadow-sm">
              All Features <ArrowRight className="h-3.5 w-3.5" />
            </Link>
            <Link to="/resources" className="inline-flex items-center gap-1.5 px-5 py-2.5 rounded-lg bg-surface-raised border border-brand-primary/20 text-sm font-medium text-text-secondary hover:border-brand-primary hover:text-brand-primary hover:bg-brand-primary/5 transition-colors shadow-sm">
              Guides & Resources <ArrowRight className="h-3.5 w-3.5" />
            </Link>
            <InstallAppLink
              from="landing_explore"
              className="inline-flex items-center gap-1.5 px-5 py-2.5 rounded-lg bg-surface-raised border border-brand-primary/20 text-sm font-medium text-text-secondary hover:border-brand-primary hover:text-brand-primary hover:bg-brand-primary/5 transition-colors shadow-sm"
            />
          </div>
        </div>
      </section>

      {/* Final CTA — clear next step */}
      <section className="relative py-20 lg:py-24 bg-gradient-to-br from-gray-900 via-gray-900 to-gray-900 overflow-hidden" aria-labelledby="cta-heading">
        <img src="/images/hero-factory.svg" alt="" className="absolute inset-0 w-full h-full object-cover opacity-[0.12] pointer-events-none" />
        <div className="absolute inset-0 bg-gradient-to-t from-gray-900/80 via-transparent to-gray-900/80 pointer-events-none" />
        <div className="absolute top-10 -left-32 w-80 h-80 bg-brand-primary/15 rounded-full blur-3xl pointer-events-none" />
        <div className="absolute bottom-10 -right-32 w-80 h-80 bg-brand-primary/10 rounded-full blur-3xl pointer-events-none" />
        <div className="relative max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 text-center">
          <p className="text-sm font-medium text-brand-muted uppercase tracking-wide mb-2">Get started</p>
          <h2 id="cta-heading" className="font-display text-4xl sm:text-5xl lg:text-6xl font-semibold tracking-tight text-white leading-tight">
            Ready to Transform Your Garment Business?
          </h2>
          <p className="mt-6 text-lg text-white/90 max-w-2xl mx-auto">
            Replace disconnected spreadsheets with one system for merchandising, production, commercial and finance — set up with local support in Bangladesh.
          </p>
          <div className="mt-10 flex flex-col sm:flex-row items-center justify-center gap-4">
            <Link
              to="/signup"
              onClick={() => trackEvent("signup_started", { from: "landing_final_cta" })}
              className={`${btnPrimary} px-8 py-4 bg-brand-primary shadow-xl shadow-brand-primary/30`}
            >
              Start Free Trial
              <ArrowRight className="ml-2 h-5 w-5" />
            </Link>
            <Link to="/book-demo" onClick={() => trackEvent("cta_click", { cta: "book_demo", from: "landing_final_cta" })} className={btnOutline}>
              Book a Demo
            </Link>
          </div>
          {PWA_ENABLED ? (
            <div className="mt-6 flex justify-center">
              <InstallAppLink
                from="landing_final_cta"
                className="inline-flex min-h-[44px] items-center gap-2 text-sm font-medium text-white/85 underline-offset-4 hover:text-white hover:underline"
              />
            </div>
          ) : null}
          <div className="mt-10 flex flex-col items-center justify-center gap-3 text-sm text-white/80 sm:flex-row sm:gap-8">
            <div className="flex items-center gap-2">
              <CheckCircle2 className="h-4 w-4 text-brand-primary" />
              <span>No credit card required</span>
            </div>
            <div className="flex items-center gap-2">
              <Clock className="h-4 w-4 text-brand-primary" />
              <span>Setup in minutes</span>
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}

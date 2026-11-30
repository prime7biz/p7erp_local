import { useState } from "react";
import { Link } from "react-router-dom";
import {
  ArrowRight,
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Calendar,
  ClipboardList,
  Package,
  Users,
  Ship,
  FileText,
  ShieldCheck,
  BarChart3,
  Zap,
  Building2,
  Clock,
  FolderSearch,
  Truck,
  FileWarning,
  UserX,
} from "lucide-react";

const painPoints = [
  {
    icon: Clock,
    title: "Manual T&A Tracking",
    description: "Merchandisers spend hours updating Excel-based T&A calendars across dozens of orders, missing critical milestones and deadlines.",
  },
  {
    icon: FolderSearch,
    title: "PO Follow-up Chaos",
    description: "Purchase order status scattered across emails, WhatsApp, and spreadsheets. No single view of which POs are on track or delayed.",
  },
  {
    icon: Package,
    title: "Sample Management Delays",
    description: "Sample approvals stuck in email chains. No visibility into where each sample is in the approval cycle or why delays are occurring.",
  },
  {
    icon: Truck,
    title: "Shipment Milestone Tracking",
    description: "Shipment dates, booking confirmations, and vessel details tracked manually. Late shipments discovered too late to take corrective action.",
  },
  {
    icon: FileWarning,
    title: "LC Document Management",
    description: "Commercial documents like LCs, packing lists, and certificates scattered across folders. Missing documents cause shipment holds and bank discrepancies.",
  },
  {
    icon: UserX,
    title: "Compliance & Audit Gaps",
    description: "Buyer audit requirements, test reports, and compliance certificates managed informally. Failed audits result in order cancellations and lost business.",
  },
];

const features = [
  {
    icon: Calendar,
    title: "T&A Calendar Management",
    description: "Visual timeline with milestone templates, automated alerts, critical path tracking, and buyer-ready T&A status reports across all active orders.",
  },
  {
    icon: ClipboardList,
    title: "PO Tracking & Follow-up",
    description: "Centralized PO dashboard with real-time status updates from factories. Track quantities, deliveries, pricing, and amendments in one place.",
  },
  {
    icon: Package,
    title: "Sample Management",
    description: "End-to-end sample tracking from proto to TOP. Monitor submission dates, buyer feedback, approval status, and courier details with full audit trail.",
  },
  {
    icon: Users,
    title: "Supplier Management",
    description: "Maintain a comprehensive supplier database with performance scorecards, capacity tracking, compliance status, and order history for informed sourcing decisions.",
  },
  {
    icon: Ship,
    title: "Shipment Milestones",
    description: "Track booking confirmations, vessel details, ETD/ETA, container loading, and delivery status. Automated alerts for approaching and missed shipment dates.",
  },
  {
    icon: FileText,
    title: "Commercial LC Management",
    description: "Manage master LCs, back-to-back LCs, amendments, and utilization tracking. Document checklists ensure complete and compliant submissions to banks.",
  },
  {
    icon: ShieldCheck,
    title: "Approval Workflows",
    description: "Configurable multi-level approval chains for POs, samples, shipments, and commercial documents. Digital sign-offs with complete approval history.",
  },
  {
    icon: BarChart3,
    title: "Compliance & Reporting",
    description: "Buyer-specific compliance tracking, audit management, and automated reporting. Generate T&A status, order pipeline, and performance analytics on demand.",
  },
];

const processSteps = [
  { label: "Buyer PO Received", color: "bg-primary" },
  { label: "Factory Allocation", color: "bg-primary/90" },
  { label: "T&A Planning", color: "bg-primary/80" },
  { label: "Sample Coordination", color: "bg-primary/70" },
  { label: "Production Follow-up", color: "bg-primary/60" },
  { label: "QC & Inspection", color: "bg-primary/50" },
  { label: "Shipment Booking", color: "bg-primary/40" },
  { label: "LC Documentation", color: "bg-primary/30" },
  { label: "Delivery & Closure", color: "bg-primary/20" },
];

const faqs = [
  {
    q: "What is a buying house ERP and why do I need one?",
    a: "A buying house ERP is specialized software designed for garment buying offices that act as intermediaries between international buyers and local factories. It centralizes T&A tracking, PO management, sample coordination, shipment monitoring, and commercial documentation — replacing scattered Excel files and manual follow-ups with a single integrated platform.",
  },
  {
    q: "How does Prime7 ERP handle T&A (Time & Action) calendar management?",
    a: "Prime7 ERP provides a visual T&A calendar with customizable milestone templates per buyer and product type. You can set target dates, track actual completion, receive automated alerts for upcoming and overdue tasks, and generate buyer-ready T&A status reports. The system supports bulk updates across multiple POs and automatic critical path calculation.",
  },
  {
    q: "Can I track POs across multiple factories and suppliers?",
    a: "Yes, Prime7 ERP allows you to manage purchase orders across unlimited factories and suppliers. Each PO tracks order quantity, delivery dates, pricing, and status. You get a consolidated dashboard view showing all active POs by buyer, factory, or delivery date — with color-coded alerts for delayed or at-risk orders.",
  },
  {
    q: "How does sample management work in Prime7 ERP?",
    a: "The sample module tracks the entire sample lifecycle — from proto to fit, PP, size set, pre-production, and TOP samples. Each sample request records the type, submission date, buyer comments, approval status, and courier details. You can monitor approval cycles and identify bottlenecks causing delays in the critical path.",
  },
];

export function BuyingHouseErpPage() {
  const [openFaq, setOpenFaq] = useState<number | null>(null);

  return (
    <>
      {/* Hero */}
      <section className="relative bg-gradient-to-br from-[#1E293B] via-[#1E293B]/95 to-primary/90 py-20 lg:py-28 overflow-hidden">
        <div className="absolute top-10 -left-20 w-80 h-80 bg-primary/15 rounded-full blur-3xl pointer-events-none" />
        <div className="absolute bottom-20 -right-32 w-72 h-72 bg-primary/10 rounded-full blur-3xl pointer-events-none" />
        <div className="absolute top-[15%] left-[10%] w-2 h-2 bg-primary/30 rounded-full animate-pulse pointer-events-none" />
        <div className="absolute top-[60%] right-[25%] w-2 h-2 bg-primary/25 rounded-full animate-pulse pointer-events-none" />
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 relative">
          <div className="max-w-4xl mx-auto text-center">
            <div className="inline-flex items-center gap-2 bg-white/15 text-white px-4 py-1.5 rounded-full text-sm font-medium mb-6">
              <Building2 className="w-4 h-4" />
              Built for Garment Buying Houses
            </div>
            <h1 className="text-4xl md:text-5xl lg:text-6xl font-bold text-white mb-6 leading-tight">
              Streamline Your Buying House with
              <br />
              <span className="text-primary">Purpose-Built ERP Software</span>
            </h1>
            <p className="text-lg md:text-xl text-white max-w-3xl mx-auto mb-8">
              From PO receipt to shipment delivery — manage T&A calendars, track orders across multiple factories,
              coordinate samples, and handle LC documentation in one integrated platform.
            </p>
            <div className="flex flex-col sm:flex-row gap-4 justify-center">
              <Link to="/signup" className="inline-flex items-center justify-center gap-2 rounded-lg bg-primary px-8 py-3 text-base font-semibold text-white hover:bg-primary/90 transition-colors">
                Start Free Trial <ArrowRight className="w-4 h-4" />
              </Link>
              <Link to="/contact" className="inline-flex items-center justify-center gap-2 rounded-lg border border-white/50 text-white px-8 py-3 text-base font-semibold hover:bg-white/10 transition-colors">
                Request Demo
              </Link>
            </div>
          </div>
        </div>
      </section>

      {/* Global Buying House Operations Image Section */}
      <section className="relative py-16 lg:py-24 bg-gray-900 overflow-hidden">
        <div className="absolute top-10 -right-20 w-72 h-72 bg-primary/10 rounded-full blur-3xl pointer-events-none" />
        <div className="absolute bottom-10 -left-20 w-64 h-64 bg-primary/10 rounded-full blur-3xl pointer-events-none" />
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="text-center mb-10">
            <h2 className="text-3xl md:text-4xl font-semibold text-white mb-4">
              Global Buying House Operations
            </h2>
            <p className="text-lg text-white max-w-2xl mx-auto">
              Manage international trade operations across multiple countries, buyers, and factories from a single platform.
            </p>
          </div>
          <div className="relative rounded-2xl overflow-hidden shadow-xl max-w-5xl mx-auto">
            <picture>
              <source srcSet="/images/buying-house-global.webp" type="image/webp" />
              <img src="/images/buying-house-global.png" alt="Global Buying House Operations Diagram" width={1376} height={768} className="w-full h-auto" loading="lazy" />
            </picture>
            <div className="absolute inset-0 bg-gradient-to-t from-black/20 to-transparent pointer-events-none" />
          </div>
        </div>
      </section>

      {/* Pain Points */}
      <section className="relative py-16 lg:py-24 bg-surface-raised overflow-hidden">
        <div className="absolute inset-0 opacity-[0.03] pointer-events-none" style={{ backgroundImage: "radial-gradient(circle, #F97316 1px, transparent 1px)", backgroundSize: "24px 24px" }} />
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 relative">
          <div className="text-center mb-12">
            <div className="inline-flex items-center gap-2 bg-status-danger-subtle text-status-danger-foreground px-4 py-1.5 rounded-full text-sm font-medium mb-4">
              <AlertTriangle className="w-4 h-4" />
              Common Buying House Challenges
            </div>
            <h2 className="text-3xl md:text-4xl font-semibold text-text-primary mb-4">
              Challenges Every Buying House Faces
            </h2>
            <p className="text-lg text-text-secondary max-w-2xl mx-auto">
              If your merchandising team is drowning in spreadsheets and WhatsApp follow-ups, Prime7 ERP was built to solve exactly these problems. See also{" "}
              <Link to="/garment-merchandising-software" className="font-semibold text-primary hover:underline">
                garment merchandising and order management
              </Link>{" "}
              and{" "}
              <Link to="/back-to-back-lc-management-software" className="font-semibold text-primary hover:underline">
                back-to-back LC management
              </Link>
              .
            </p>
          </div>
          <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-6">
            {painPoints.map((point) => (
              <div key={point.title} className="bg-surface-raised rounded-xl border border-primary/20 p-6 hover:shadow-lg hover:border-primary/30 transition-all">
                <div className="inline-flex items-center justify-center w-12 h-12 bg-status-danger-subtle text-status-danger-foreground rounded-lg mb-4">
                  <point.icon className="w-6 h-6" />
                </div>
                <h3 className="text-lg font-semibold text-text-primary mb-2">{point.title}</h3>
                <p className="text-text-secondary text-sm">{point.description}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Key Features */}
      <section className="relative py-16 lg:py-24 bg-surface-subtle overflow-hidden">
        <div className="absolute top-20 -left-40 w-80 h-80 bg-primary/10 rounded-full blur-3xl pointer-events-none" />
        <div className="absolute bottom-10 -right-20 w-72 h-72 bg-primary/5 rounded-full blur-3xl pointer-events-none" />
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 relative">
          <div className="text-center mb-12">
            <div className="inline-flex items-center gap-2 bg-primary/10 text-primary px-4 py-1.5 rounded-full text-sm font-medium mb-4">
              <CheckCircle2 className="w-4 h-4" />
              Comprehensive Feature Set
            </div>
            <h2 className="text-3xl md:text-4xl font-semibold text-text-primary mb-4">
              Everything Your Buying House Needs
            </h2>
            <p className="text-lg text-text-secondary max-w-2xl mx-auto">
              Purpose-built modules for every aspect of buying house operations — from order receipt to shipment closure.
            </p>
          </div>
          <div className="grid md:grid-cols-2 lg:grid-cols-4 gap-6">
            {features.map((feature) => (
              <div key={feature.title} className="bg-surface-raised rounded-xl p-6 shadow-sm border border-primary/20 hover:shadow-md hover:border-primary/30 transition-all">
                <div className="inline-flex items-center justify-center w-12 h-12 bg-primary/10 text-primary rounded-lg mb-4">
                  <feature.icon className="w-6 h-6" />
                </div>
                <h3 className="text-lg font-semibold text-text-primary mb-2">{feature.title}</h3>
                <p className="text-text-secondary text-sm">{feature.description}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Process Workflow */}
      <section className="relative py-16 lg:py-24 bg-surface-raised overflow-hidden">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 relative">
          <div className="text-center mb-12">
            <h2 className="text-3xl md:text-4xl font-semibold text-text-primary mb-4">
              Buying House Order Lifecycle
            </h2>
            <p className="text-lg text-text-secondary max-w-2xl mx-auto">
              Prime7 ERP covers the complete buying house workflow — from receiving buyer POs to final delivery and closure.
            </p>
          </div>
          <div className="relative">
            <div className="hidden lg:flex items-center justify-between relative">
              <div className="absolute top-1/2 left-0 right-0 h-1 bg-gradient-to-r from-primary to-primary/30 -translate-y-1/2 z-0 rounded-full" />
              {processSteps.map((step, i) => (
                <div key={step.label} className="relative z-10 flex flex-col items-center">
                  <div className={`w-12 h-12 rounded-full ${step.color} text-white flex items-center justify-center text-sm font-bold shadow-lg`}>
                    {i + 1}
                  </div>
                  <p className="mt-3 text-xs font-medium text-text-secondary text-center max-w-[80px]">{step.label}</p>
                </div>
              ))}
            </div>
            <div className="lg:hidden space-y-3">
              {processSteps.map((step, i) => (
                <div key={step.label} className="flex items-center gap-4">
                  <div className={`w-10 h-10 rounded-full ${step.color} text-white flex items-center justify-center text-sm font-bold flex-shrink-0`}>
                    {i + 1}
                  </div>
                  <div className="flex-1 flex items-center gap-2">
                    <p className="text-sm font-medium text-text-primary">{step.label}</p>
                    {i < processSteps.length - 1 && <ChevronRight className="w-4 h-4 text-text-muted" />}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* FAQ */}
      <section className="py-16 lg:py-24 bg-surface-raised">
        <div className="max-w-3xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="text-center mb-12">
            <h2 className="text-3xl md:text-4xl font-semibold text-text-primary mb-4">
              Frequently Asked Questions
            </h2>
            <p className="text-lg text-text-secondary">
              Common questions from buying houses considering Prime7 ERP.
            </p>
          </div>
          <div className="space-y-3">
            {faqs.map((faq, i) => (
              <div key={i} className="border border-primary/20 rounded-xl overflow-hidden hover:border-primary/30 transition-colors">
                <button
                  type="button"
                  onClick={() => setOpenFaq(openFaq === i ? null : i)}
                  aria-expanded={openFaq === i}
                  className="w-full flex items-center justify-between p-5 text-left hover:bg-primary/5 transition-colors"
                >
                  <span className="font-medium text-text-primary pr-4">{faq.q}</span>
                  <ChevronDown className={`w-5 h-5 text-text-muted flex-shrink-0 transition-transform ${openFaq === i ? "rotate-180" : ""}`} />
                </button>
                <div hidden={openFaq !== i} className="px-5 pb-5 text-text-secondary text-sm leading-relaxed border-t border-border pt-4">
                  {faq.a}
                </div>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* CTA */}
      <section className="relative py-16 lg:py-24 bg-gray-900 overflow-hidden">
        <img src="/images/tech-pattern.svg" alt="" width={1920} height={1080} className="absolute inset-0 w-full h-full object-cover opacity-[0.05] pointer-events-none" loading="lazy" />
        <div className="absolute top-10 -left-20 w-72 h-72 bg-primary/15 rounded-full blur-3xl pointer-events-none" />
        <div className="absolute bottom-10 -right-20 w-64 h-64 bg-primary/10 rounded-full blur-3xl pointer-events-none" />
        <div className="max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 text-center relative z-10">
          <div className="inline-flex items-center gap-2 bg-white/15 text-white px-4 py-1.5 rounded-full text-sm font-medium mb-6">
            <Zap className="w-4 h-4" />
            Built for buying houses
          </div>
          <h2 className="text-3xl md:text-4xl font-bold text-white mb-4">
            Ready to Transform Your Buying House Operations?
          </h2>
          <p className="text-lg text-white max-w-2xl mx-auto mb-8">
            Manage T&A, POs, samples, and shipments in one platform. Start a free trial or see it with your own orders in a live demo.
          </p>
          <div className="flex flex-col sm:flex-row gap-4 justify-center">
            <Link to="/signup" className="inline-flex items-center justify-center gap-2 rounded-lg bg-primary text-white px-8 py-3 font-semibold hover:bg-primary/90 transition-colors">
              Start Free Trial <ArrowRight className="w-4 h-4" />
            </Link>
            <Link to="/book-demo" className="inline-flex items-center justify-center gap-2 rounded-lg border border-white/50 text-white px-8 py-3 font-semibold hover:bg-white/10 transition-colors">
              Book a Demo
            </Link>
          </div>
        </div>
      </section>
    </>
  );
}

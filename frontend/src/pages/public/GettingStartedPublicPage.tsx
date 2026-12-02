import { Link } from "react-router-dom";
import { ArrowRight, CheckCircle2 } from "lucide-react";

const steps = [
  {
    title: "Sign in with your company code",
    body: "Staff login needs Company Code + email/username + password. Customer and financier users use the same login page and choose their portal role.",
  },
  {
    title: "Create the masters you need first",
    body: "Typical first week: customers/buyers, vendors, warehouses, chart of accounts (or use the starter COA), items/materials, and styles with colorways and size scales.",
  },
  {
    title: "Follow the garment order spine",
    body: "Inquiry → Quotation → Order → Order BOM → TNA/follow-up → Purchase Order → GRN → line plan / cutting / sewing scan → QC → delivery challan → commercial invoice / LC & BTB.",
  },
  {
    title: "Switch on only what you need",
    body: "Advanced packs (Material Control hub, Manufacturing Intelligence, Inquiry Workbench, portals, BD HR enforcement) stay off until an admin enables them under Settings → Configuration after go-live review.",
  },
  {
    title: "Use Help inside the app",
    body: "After login, open Help & Tutorials from the header for screen-by-screen guides with screenshots. This public page is a short overview only.",
  },
];

export function GettingStartedPublicPage() {
  return (
    <>
      <section className="relative bg-gradient-to-br from-brand-primary/5 via-surface-raised to-surface-raised py-20 lg:py-28 overflow-hidden">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 text-center relative">
          <h1 className="font-display text-4xl sm:text-5xl font-semibold tracking-tight text-text-primary leading-tight">
            Getting <span className="text-brand-primary">started</span>
          </h1>
          <p className="mt-6 text-lg text-text-secondary max-w-3xl mx-auto leading-relaxed">
            A plain-language path for garment factories and buying houses evaluating or starting Prime7 ERP.
          </p>
          <div className="mt-8 flex flex-col justify-center gap-3 sm:flex-row">
            <Link
              to="/signup"
              className="inline-flex items-center justify-center gap-2 rounded-lg bg-brand-primary px-6 py-3 text-base font-semibold text-brand-primary-foreground hover:bg-brand-primary/90 transition-colors"
            >
              Start free trial <ArrowRight className="w-4 h-4" />
            </Link>
            <Link
              to="/book-demo"
              className="inline-flex items-center justify-center gap-2 rounded-lg border border-border px-6 py-3 text-base font-semibold text-text-primary hover:bg-surface-subtle transition-colors"
            >
              Book a demo
            </Link>
          </div>
        </div>
      </section>

      <section className="py-16 lg:py-24 bg-surface-raised">
        <div className="max-w-3xl mx-auto px-4 sm:px-6 lg:px-8 space-y-8">
          {steps.map((step, index) => (
            <div key={step.title} className="flex gap-4">
              <div className="flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-full bg-brand-primary/10 text-sm font-semibold text-brand-primary">
                {index + 1}
              </div>
              <div>
                <h2 className="text-xl font-semibold text-text-primary">{step.title}</h2>
                <p className="mt-2 text-sm text-text-secondary leading-relaxed">{step.body}</p>
              </div>
            </div>
          ))}
          <div className="rounded-xl border border-border bg-surface-subtle p-6">
            <h3 className="font-semibold text-text-primary mb-3">Also useful</h3>
            <ul className="space-y-2">
              {[
                { to: "/how-it-works", label: "How it works (setup & training)" },
                { to: "/integrations", label: "Integrations & API" },
                { to: "/security", label: "Security, roles & audit" },
                { to: "/changelog", label: "Product changelog" },
                { to: "/resources", label: "Resources & anonymized case studies" },
                { to: "/pricing", label: "Pricing & what is always on vs company switch" },
              ].map((item) => (
                <li key={item.to} className="flex items-center gap-2 text-sm">
                  <CheckCircle2 className="h-4 w-4 text-brand-primary flex-shrink-0" />
                  <Link to={item.to} className="text-brand-primary hover:underline">
                    {item.label}
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        </div>
      </section>
    </>
  );
}

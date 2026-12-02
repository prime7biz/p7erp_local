import { useState } from "react";
import { useTranslation } from "react-i18next";
import "@/i18n";
import { LanguageSwitcher } from "@/i18n/LanguageSwitcher";
import { localizePlan } from "@/lib/localizePlan";
import { useMarketingCurrency } from "@/hooks/useMarketingCurrency";
import { PRICING_PLANS } from "@/data/marketing/pricingPlans";
import { Link } from "react-router-dom";
import { ArrowRight, Check, X, ChevronDown, Star, Zap, Shield, Headphones, HelpCircle, Globe } from "lucide-react";

const exchangeRates: Record<string, number> = {
  BDT: 1, USD: 0.00833, GBP: 0.00667, EUR: 0.00767, AED: 0.0306, INR: 0.7,
};

function formatPrice(value: number, currency: string): string {
  if (currency === "BDT") return `BDT ${value.toLocaleString("en-BD")}`;
  if (currency === "USD") return `$ ${value.toLocaleString("en-US")}`;
  if (currency === "GBP") return `£ ${value.toLocaleString("en-GB")}`;
  if (currency === "EUR") return `€ ${value.toLocaleString("en-IE")}`;
  if (currency === "AED") return `AED ${value.toLocaleString("en-AE")}`;
  if (currency === "INR") return `₹ ${value.toLocaleString("en-IN")}`;
  return `${value}`;
}

type PlanCell = boolean | "switch";

const comparisonCategories: {
  name: string;
  features: { name: string; free: PlanCell; business: PlanCell; pro: PlanCell }[];
}[] = [
  {
    name: "Buying-house workspace",
    features: [
      { name: "Buyer, style, inquiry, quotation", free: true, business: true, pro: true },
      { name: "Buyer PDF print & order conversion", free: true, business: true, pro: true },
      { name: "Samples & per-order T&A", free: true, business: true, pro: true },
      { name: "Commercial / LC & BTB", free: false, business: true, pro: true },
      { name: "Trade cases & logistics", free: false, business: true, pro: true },
      { name: "Commission engine", free: false, business: false, pro: true },
      { name: "Buyer / supplier portals", free: false, business: false, pro: true },
    ],
  },
  {
    name: "Factory registration",
    features: [
      { name: "Woven / knit / sweater / composite / denim setup", free: false, business: false, pro: "switch" },
      { name: "Pending activation & negotiated seats", free: false, business: false, pro: "switch" },
    ],
  },
];

function CellValue({ value }: { value: PlanCell }) {
  if (value === "switch") {
    return <span className="text-[11px] font-medium text-status-warning-foreground bg-status-warning-subtle px-1.5 py-0.5 rounded">Switch</span>;
  }
  return value ? <Check className="w-5 h-5 text-primary mx-auto" /> : <X className="w-4 h-4 text-text-muted mx-auto" />;
}

const FAQ_KEYS = [0, 1, 2] as const;

export function PricingPage() {
  const { t } = useTranslation();
  const [openFaq, setOpenFaq] = useState<number | null>(null);
  const [currency, setCurrency] = useMarketingCurrency();

  const plans = PRICING_PLANS.map((rawPlan) => {
    const plan = localizePlan(rawPlan, t);
    const amount =
      currency === "USD"
        ? plan.priceUSD
        : currency === "BDT"
          ? plan.priceBDT
          : plan.priceBDT == null
            ? null
            : Math.round(plan.priceBDT * (exchangeRates[currency] ?? 1));
    return {
      ...plan,
      price: amount === null ? t("pricing.seeLocal") : amount === 0 ? formatPrice(0, currency === "USD" ? "USD" : currency) : formatPrice(amount, currency === "USD" ? "USD" : currency),
      period: amount === null || amount === 0 ? "" : t("pricing.perMonth"),
      features: [plan.users, ...plan.features],
    };
  });

  const currencies = [
    { code: "BDT", label: "BDT" },
    { code: "USD", label: "$ USD" },
    { code: "GBP", label: "£ GBP" },
    { code: "EUR", label: "€ EUR" },
    { code: "INR", label: "₹ INR" },
  ];

  return (
    <>
      {/* Hero */}
      <section className="relative bg-gradient-to-br from-primary/5 via-white to-white py-20 lg:py-28">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 text-center">
          <div className="inline-flex items-center gap-2 bg-primary/10 text-primary px-4 py-1.5 rounded-full text-sm font-medium mb-6">
            <Zap className="w-4 h-4" />
            {t("pricing.heroBadge")}
          </div>
          <h1 className="text-4xl md:text-5xl lg:text-6xl font-bold text-text-primary mb-6 leading-tight">
            Simple, Transparent
            <br />
            <span className="text-primary">Pricing</span>
          </h1>
          <p className="text-lg md:text-xl text-text-secondary max-w-3xl mx-auto mb-6 leading-relaxed">
            See local price after load. Bangladesh bank transfer (BDT) or worldwide USD checkout when configured.
          </p>
          <div className="inline-flex items-center gap-2">
            <Globe className="w-4 h-4 text-text-secondary" />
            <LanguageSwitcher className="mr-2" />
            <select
              value={currency}
              onChange={(e) => setCurrency(e.target.value)}
              className="appearance-none bg-white border border-border rounded-lg px-3 py-1.5 text-sm font-medium text-text-secondary cursor-pointer hover:bg-surface-subtle"
            >
              {currencies.map((c) => (
                <option key={c.code} value={c.code}>{c.label}</option>
              ))}
            </select>
          </div>
        </div>
      </section>

      {/* Pricing Cards */}
      <section className="py-16 lg:py-24 bg-white -mt-8" aria-labelledby="pricing-plans-heading">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <h2 id="pricing-plans-heading" className="sr-only">{t("pricing.plansHeading")}</h2>
          <div className="grid md:grid-cols-2 lg:grid-cols-4 gap-6 lg:gap-8 max-w-6xl mx-auto">
            {plans.map((plan) => (
              <div
                key={plan.name}
                className={`relative rounded-xl border ${
                  plan.popular ? "border-primary shadow-xl shadow-primary/10 scale-[1.02] lg:scale-105" : "border-border shadow-sm"
                } bg-white overflow-hidden flex flex-col`}
              >
                {plan.popular && (
                  <div className="bg-primary text-white text-center py-2 text-sm font-semibold flex items-center justify-center gap-1.5">
                    <Star className="w-4 h-4 fill-current" /> {t("pricing.popular")}
                  </div>
                )}
                <div className="p-6 lg:p-8 flex-1 flex flex-col">
                  <h3 className="text-xl font-bold text-text-primary mb-1">{plan.name}</h3>
                  <p className="text-sm text-text-secondary mb-6">{plan.description}</p>
                  <div className="mb-6">
                    <span className="text-4xl font-bold text-text-primary">{plan.price}</span>
                    <span className="text-text-muted text-sm">{plan.period}</span>
                  </div>
                  <ul className="space-y-3 mb-8 flex-1">
                    {plan.features.map((f) => (
                      <li key={f} className="flex items-start gap-2.5">
                        <Check className="w-4 h-4 text-primary mt-0.5 flex-shrink-0" />
                        <span className="text-sm text-text-secondary">{f}</span>
                      </li>
                    ))}
                  </ul>
                  <Link
                    to={plan.href}
                    className={`block w-full text-center rounded-lg py-3 font-semibold transition-colors ${plan.popular ? "bg-primary text-white hover:bg-primary/90" : "border border-border text-text-secondary hover:border-primary hover:text-primary hover:bg-primary/5"}`}
                  >
                    {plan.cta} <ArrowRight className="inline w-4 h-4 ml-1" />
                  </Link>
                </div>
              </div>
            ))}
          </div>
          <p className="text-center text-sm text-text-secondary mt-8">
            All plans include HTTPS encryption, role-based access and our published 99.5% monthly uptime target. See{" "}
            <Link to="/legal/sla" className="text-primary hover:underline">
              SLA
            </Link>
            ,{" "}
            <Link to="/security" className="text-primary hover:underline">
              Security
            </Link>
            , and{" "}
            <Link to="/integrations" className="text-primary hover:underline">
              Integrations &amp; API
            </Link>
            .
          </p>
        </div>
      </section>

      {/* Comparison Table */}
      <section className="py-16 lg:py-24 bg-surface-subtle">
        <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="text-center mb-12">
            <h2 className="text-3xl md:text-4xl font-semibold text-text-primary mb-4">Compare Plans in Detail</h2>
            <p className="text-lg text-text-secondary">
              Always-on modules vs packs enabled per company after go-live review. &quot;Switch&quot; means available, not
              automatic.
            </p>
          </div>
          <div className="bg-white rounded-xl border border-border overflow-hidden shadow-sm">
            <div className="overflow-x-auto">
              <div className="min-w-[680px]">
                <div className="grid grid-cols-4 border-b border-border bg-surface-subtle">
                  <div className="p-4 lg:p-6"><span className="text-sm font-medium text-text-muted">Features</span></div>
                  <div className="p-4 lg:p-6 text-center border-l border-border"><span className="text-sm font-bold text-text-primary">Free</span></div>
                  <div className="p-4 lg:p-6 text-center border-l border-border bg-primary/5"><span className="text-sm font-bold text-primary">Business</span></div>
                  <div className="p-4 lg:p-6 text-center border-l border-border"><span className="text-sm font-bold text-text-primary">Pro</span></div>
                </div>
                {comparisonCategories.map((category) => (
                  <div key={category.name}>
                    <div className="grid grid-cols-4 bg-surface-subtle/50 border-b border-border-subtle">
                      <div className="col-span-4 p-3 lg:px-6">
                        <span className="text-xs font-semibold text-text-muted uppercase tracking-wider">{category.name}</span>
                      </div>
                    </div>
                    {category.features.map((feature, i) => (
                      <div key={feature.name} className={`grid grid-cols-4 ${i < category.features.length - 1 ? "border-b border-border-subtle" : ""}`}>
                        <div className="p-3 lg:px-6 lg:py-3.5 flex items-center"><span className="text-sm text-text-secondary">{feature.name}</span></div>
                        <div className="p-3 lg:px-6 lg:py-3.5 flex justify-center border-l border-border-subtle"><CellValue value={feature.free} /></div>
                        <div className="p-3 lg:px-6 lg:py-3.5 flex justify-center border-l border-border-subtle bg-primary/[0.02]"><CellValue value={feature.business} /></div>
                        <div className="p-3 lg:px-6 lg:py-3.5 flex justify-center border-l border-border-subtle"><CellValue value={feature.pro} /></div>
                      </div>
                    ))}
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Go-live methodology */}
      <section className="py-16 lg:py-20 bg-white">
        <div className="max-w-3xl mx-auto px-4 sm:px-6 lg:px-8 text-center">
          <h2 className="text-3xl font-semibold text-text-primary mb-4">2–4 week go-live methodology</h2>
          <p className="text-text-secondary leading-relaxed mb-6">
            Typical cutover for a single factory or buying house: week 1 masters and opening balances, week 2 parallel
            run on orders/stock/vouchers, week 3 training and UAT sign-off, week 4 go-live with hypercare. Timelines
            depend on data quality and which advanced packs you enable. Read{" "}
            <Link to="/getting-started" className="text-primary hover:underline">
              Getting started
            </Link>
            ,{" "}
            <Link to="/how-it-works" className="text-primary hover:underline">
              How it works
            </Link>
            , and{" "}
            <Link to="/trust-center" className="text-primary hover:underline">
              Trust Center
            </Link>
            .
          </p>
        </div>
      </section>

      {/* Guarantees */}
      <section className="py-16 lg:py-24 bg-white border-b border-primary/20">
        <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="grid sm:grid-cols-3 gap-8">
            <div className="flex items-center gap-4">
              <div className="w-12 h-12 bg-primary/10 text-primary rounded-xl flex items-center justify-center flex-shrink-0"><Shield className="w-6 h-6" /></div>
              <div>
                <h3 className="font-semibold text-text-primary">30-Day Money Back</h3>
                <p className="text-sm text-text-muted">Full refund, no questions asked</p>
              </div>
            </div>
            <div className="flex items-center gap-4">
              <div className="w-12 h-12 bg-primary/10 text-primary rounded-xl flex items-center justify-center flex-shrink-0"><Headphones className="w-6 h-6" /></div>
              <div>
                <h3 className="font-semibold text-text-primary">Free Onboarding</h3>
                <p className="text-sm text-text-muted">Setup help & team training included</p>
              </div>
            </div>
            <div className="flex items-center gap-4">
              <div className="w-12 h-12 bg-primary/10 text-primary rounded-xl flex items-center justify-center flex-shrink-0"><HelpCircle className="w-6 h-6" /></div>
              <div>
                <h3 className="font-semibold text-text-primary">Migration Support</h3>
                <p className="text-sm text-text-muted">We help move your data from Excel/Tally</p>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* FAQ */}
      <section className="py-16 lg:py-24 bg-white">
        <div className="max-w-3xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="text-center mb-12">
            <h2 className="text-3xl md:text-4xl font-semibold text-text-primary mb-4">{t("pricing.faqTitle")}</h2>
            <p className="text-lg text-text-secondary">{t("pricing.faqSubtitle")}</p>
          </div>
          <div className="space-y-3">
            {FAQ_KEYS.map((i) => (
              <div key={i} className="border border-primary/20 rounded-xl overflow-hidden hover:border-primary/30 transition-colors">
                <button
                  type="button"
                  onClick={() => setOpenFaq(openFaq === i ? null : i)}
                  className="w-full flex items-center justify-between p-5 text-left hover:bg-primary/5 transition-colors"
                >
                  <span className="font-medium text-text-primary pr-4">{t(`pricing.faq.q${i}`)}</span>
                  <ChevronDown className={`w-5 h-5 text-text-muted flex-shrink-0 transition-transform ${openFaq === i ? "rotate-180" : ""}`} />
                </button>
                {openFaq === i && (
                  <div className="px-5 pb-5 text-text-secondary text-sm leading-relaxed border-t border-border-subtle pt-4">{t(`pricing.faq.a${i}`)}</div>
                )}
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* CTA */}
      <section className="py-16 lg:py-24 bg-primary">
        <div className="max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 text-center">
          <h2 className="text-3xl md:text-4xl font-bold text-white mb-4">Start Your Free Trial Today</h2>
          <p className="text-lg text-white/90 mb-8 max-w-2xl mx-auto leading-relaxed">
            No credit card required. Get full access for 14 days.
          </p>
          <div className="flex flex-col sm:flex-row gap-4 justify-center">
            <Link to="/signup" className="inline-flex items-center justify-center gap-2 rounded-lg bg-white text-primary px-8 py-3 text-base font-semibold hover:bg-surface-subtle transition-colors">
              Start Free <ArrowRight className="w-4 h-4" />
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

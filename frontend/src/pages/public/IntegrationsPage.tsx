import { Link } from "react-router-dom";
import {
  ArrowRight,
  Barcode,
  CheckCircle2,
  Fingerprint,
  Globe2,
  Mail,
  QrCode,
  ShieldCheck,
  Webhook,
  XCircle,
} from "lucide-react";

const webhookEvents = [
  { event: "order.confirmed", meaning: "Sales order moved to confirmed" },
  { event: "bom.frozen", meaning: "Order BOM freeze completed" },
  { event: "po.issued", meaning: "Purchase order issued to vendor" },
  { event: "grn.posted", meaning: "Goods receipt posted into stock" },
  { event: "shipment.dispatched", meaning: "Delivery challan posted (goods dispatched)" },
  { event: "voucher.posted", meaning: "Finance voucher posted to books" },
];

const available = [
  {
    icon: Globe2,
    title: "REST API (staff JWT)",
    body: "Staff routes under /api/v1 require a company-code login JWT. Core areas include auth, merchandising (styles, order BOMs), inquiries, quotations, orders, commercial LC/BTB, inventory, production cutting/scan, finance vouchers, and HR attendance. A curated OpenAPI discovery document is published at /.well-known/openapi.json.",
  },
  {
    icon: QrCode,
    title: "Document QR verification",
    body: "Printed vouchers, challans, gate passes and related documents can carry a verification id. Anyone with the printed QR can open the public verify page without a staff login.",
  },
  {
    icon: Barcode,
    title: "Shop-floor barcode scan",
    body: "Cutting bundles print Code128 barcodes. The scan station records bundle × operation scans for sewing and piece-rate payroll hooks.",
  },
  {
    icon: Fingerprint,
    title: "Attendance devices (ZKTeco / ADMS)",
    body: "Devices can push punches with an X-Device-Key, or via the /iclock ADMS endpoints (serial + allowed IPs, rate-limited). PIN maps to employee code when configured.",
  },
  {
    icon: Mail,
    title: "Email (SMTP)",
    body: "Transactional email for invites, password reset, welcome, and selected alerts. Configure SMTP on the server; not a full marketing automation suite.",
  },
  {
    icon: ShieldCheck,
    title: "Customer & financier portals",
    body: "Separate external JWT sessions for buyers and financiers (order visibility, approvals, shipments, financial summary when enabled). Admin toggles live under Settings → External Access.",
  },
  {
    icon: Webhook,
    title: "Outbound webhooks (optional)",
    body: "Company switch outbound_webhooks_v1 (off by default). Register HTTPS endpoints under Settings → Outbound webhooks. Each delivery is HMAC-SHA256 signed (header X-Prime7-Signature: sha256=…). Retries need the Celery worker running in production (same worker service as other background jobs).",
  },
];

const notAvailable = [
  "Native X12 / EDIFACT retailer EDI (850 / 810 / 856 ASN packs)",
  "Shopify, Magento, or marketplace connectors out of the box",
  "JOOR / NuORDER wholesale fashion portals",
  "QuickBooks or Xero sync (finance runs inside Prime7)",
  "Gerber / Lectra / Optitex CAD file import or nesting engines",
  "RFID or WhatsApp Business API messaging bus",
];

const openApiGroups = [
  { name: "Auth", paths: "/api/v1/auth/login, /resolve-tenant, /me, /logout" },
  { name: "Merchandising", paths: "/api/v1/merch/styles, /api/v1/merch/order-boms/*" },
  { name: "Commercial", paths: "/api/v1/commercial/* (PI, MSC/LC, BTB)" },
  { name: "Inventory", paths: "/api/v1/inventory/* (items, PO, GRN, stock)" },
  { name: "Production", paths: "/api/v1/production/cutting/*, /production/scan/*" },
  { name: "Finance", paths: "/api/v1/finance/vouchers/*" },
  { name: "HR", paths: "/api/v1/hr/*, attendance devices" },
  { name: "Public verify", paths: "/api/v1/public/verify/document/{id}, /iclock/*" },
];

export function IntegrationsPage() {
  return (
    <>
      <section className="relative bg-gradient-to-br from-brand-primary/5 via-surface-raised to-surface-raised py-20 lg:py-28 overflow-hidden">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 text-center relative">
          <h1 className="font-display text-4xl sm:text-5xl font-semibold tracking-tight text-text-primary leading-tight">
            Integrations &amp; <span className="text-brand-primary">API</span>
          </h1>
          <p className="mt-6 text-lg text-text-secondary max-w-3xl mx-auto leading-relaxed">
            How Prime7 ERP connects to devices, email, portals, and your own systems — with honest boundaries.
            We do not invent EDI or Shopify logos we have not built.
          </p>
          <div className="mt-8 flex flex-col justify-center gap-3 sm:flex-row">
            <a
              href="/.well-known/openapi.json"
              className="inline-flex items-center justify-center gap-2 rounded-lg bg-brand-primary px-6 py-3 text-base font-semibold text-brand-primary-foreground hover:bg-brand-primary/90 transition-colors"
            >
              OpenAPI discovery JSON <ArrowRight className="w-4 h-4" />
            </a>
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
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <h2 className="text-3xl font-semibold text-text-primary mb-10 text-center">Available today</h2>
          <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-6">
            {available.map((item) => (
              <div key={item.title} className="rounded-xl border border-border bg-surface-raised p-6 shadow-sm">
                <div className="inline-flex rounded-lg bg-brand-primary/10 p-3 text-brand-primary">
                  <item.icon className="w-6 h-6" />
                </div>
                <h3 className="mt-4 font-semibold text-text-primary">{item.title}</h3>
                <p className="mt-2 text-sm text-text-secondary leading-relaxed">{item.body}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      <section className="py-16 lg:py-24 bg-surface-subtle">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <h2 className="text-3xl font-semibold text-text-primary mb-4 text-center">Outbound webhook event catalog</h2>
          <p className="text-center text-text-secondary max-w-2xl mx-auto mb-8 text-sm">
            Allowlist these event names when registering an endpoint. Not every event is emitted from every screen yet —
            BOM freeze is wired today; others share the same delivery pipeline as callers are added.
          </p>
          <div className="overflow-x-auto rounded-xl border border-border bg-surface-raised mb-16">
            <table className="min-w-full text-sm">
              <thead className="bg-surface-subtle text-left text-text-secondary">
                <tr>
                  <th className="px-4 py-3 font-medium">Event</th>
                  <th className="px-4 py-3 font-medium">Meaning</th>
                </tr>
              </thead>
              <tbody>
                {webhookEvents.map((row) => (
                  <tr key={row.event} className="border-t border-border">
                    <td className="px-4 py-3 font-mono text-xs text-text-primary whitespace-nowrap">{row.event}</td>
                    <td className="px-4 py-3 text-text-secondary">{row.meaning}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <h2 className="text-3xl font-semibold text-text-primary mb-4 text-center">Optional Material Control hub</h2>
          <p className="text-center text-text-secondary max-w-2xl mx-auto mb-6 text-sm">
            Style-first raw material control for garment factories — switched on per company after go-live review (
            <code className="font-mono text-xs">material_control_hub_v1</code>
            ), off by default.
          </p>
          <ul className="mx-auto mb-16 grid max-w-3xl gap-3 text-sm text-text-secondary sm:grid-cols-2">
            {[
              "Roll / shade band tracking and allocation to styles and orders",
              "Style control sheet with inbound, leftover, and chain-health readouts",
              "Landed cost allocation onto GRN FIFO layers (freight / duty)",
              "Bond / claim / RTV and watchlist workflows behind nested phase switches",
            ].map((item) => (
              <li key={item} className="flex gap-2 rounded-lg border border-border bg-surface-raised px-3 py-2">
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-brand-primary" aria-hidden />
                <span>{item}</span>
              </li>
            ))}
          </ul>

          <h2 className="text-3xl font-semibold text-text-primary mb-4 text-center">API surface (curated)</h2>
          <p className="text-center text-text-secondary max-w-2xl mx-auto mb-10 text-sm">
            Interactive Swagger UI is available in local/dev environments only. Production publishes a curated
            discovery document so analysts and partners can verify core routes without exposing admin internals.
          </p>
          <div className="overflow-x-auto rounded-xl border border-border bg-surface-raised">
            <table className="min-w-full text-sm">
              <thead className="bg-surface-subtle text-left text-text-secondary">
                <tr>
                  <th className="px-4 py-3 font-medium">Area</th>
                  <th className="px-4 py-3 font-medium">Example paths</th>
                </tr>
              </thead>
              <tbody>
                {openApiGroups.map((row) => (
                  <tr key={row.name} className="border-t border-border">
                    <td className="px-4 py-3 font-medium text-text-primary whitespace-nowrap">{row.name}</td>
                    <td className="px-4 py-3 text-text-secondary font-mono text-xs">{row.paths}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </section>

      <section className="py-16 lg:py-24 bg-surface-raised">
        <div className="max-w-3xl mx-auto px-4 sm:px-6 lg:px-8">
          <h2 className="text-3xl font-semibold text-text-primary mb-6 text-center">Not available as native product connectors</h2>
          <ul className="space-y-3">
            {notAvailable.map((line) => (
              <li key={line} className="flex items-start gap-2 text-text-secondary">
                <XCircle className="w-5 h-5 text-status-danger-foreground flex-shrink-0 mt-0.5" />
                <span>{line}</span>
              </li>
            ))}
          </ul>
          <p className="mt-8 text-sm text-text-secondary leading-relaxed">
            Enterprise plans can scope <strong className="font-semibold text-text-primary">custom connectors</strong>{" "}
            after a written integration brief. Until then, prefer the REST API, portals, document QR, and device push
            paths above.
          </p>
          <ul className="mt-6 space-y-2">
            {[
              "Authenticate with company code + username/email + password → JWT",
              "Every staff query is scoped to your tenant_id",
              "Posted vouchers are never edited in place; corrections are reversals",
            ].map((line) => (
              <li key={line} className="flex items-start gap-2 text-sm text-text-secondary">
                <CheckCircle2 className="w-4 h-4 text-brand-primary flex-shrink-0 mt-0.5" />
                {line}
              </li>
            ))}
          </ul>
          <div className="mt-10 flex flex-wrap justify-center gap-3">
            <Link
              to="/security"
              className="inline-flex items-center justify-center gap-2 rounded-lg border border-border px-5 py-2.5 text-sm font-semibold text-text-primary hover:bg-surface-subtle"
            >
              Security &amp; RBAC
            </Link>
            <Link
              to="/changelog"
              className="inline-flex items-center justify-center gap-2 rounded-lg border border-border px-5 py-2.5 text-sm font-semibold text-text-primary hover:bg-surface-subtle"
            >
              Changelog
            </Link>
            <Link
              to="/legal/sla"
              className="inline-flex items-center justify-center gap-2 rounded-lg border border-border px-5 py-2.5 text-sm font-semibold text-text-primary hover:bg-surface-subtle"
            >
              SLA
            </Link>
          </div>
        </div>
      </section>
    </>
  );
}

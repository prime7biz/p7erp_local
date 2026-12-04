import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { jobWorkApi, type JobWorkContractPrint } from "@/api/jobWork";
import { SecureImage } from "@/components/SecureImage";
import { logApiError } from "@/utils/logApiError";
import "@/styles/quotation-print.css";

function formatMoney(value: string | number | null | undefined): string {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed.toFixed(2) : "0.00";
}

function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? value : d.toLocaleDateString();
}

export function JobWorkContractPrintPage() {
  const { jobId } = useParams<{ jobId: string }>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [data, setData] = useState<JobWorkContractPrint | null>(null);

  useEffect(() => {
    const id = jobId ? Number(jobId) : 0;
    if (!Number.isFinite(id) || id <= 0) {
      setError("Invalid job work contract id.");
      setLoading(false);
      return;
    }
    jobWorkApi
      .getContractPrint(id)
      .then(setData)
      .catch((e) => {
        logApiError("JobWorkContractPrintPage.load", e);
        setError(e instanceof Error ? e.message : "Failed to load contract print.");
      })
      .finally(() => setLoading(false));
  }, [jobId]);

  if (loading) {
    return (
      <div className="flex min-h-[40vh] flex-col items-center justify-center gap-3 p-6 text-text-secondary">
        <div className="h-8 w-8 animate-spin rounded-full border-2 border-border border-t-primary" />
        <span className="text-sm">Preparing print template…</span>
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="min-h-[40vh] space-y-3 p-6">
        <div className="rounded-xl border border-status-danger/20 bg-status-danger-subtle px-4 py-3 text-sm text-status-danger-foreground">
          {error || "Contract not found."}
        </div>
        <Link
          to="/app/production/job-work"
          className="inline-block rounded-lg border border-border bg-surface-raised px-3 py-1.5 text-sm text-text-secondary hover:bg-surface-subtle"
        >
          Back to job work
        </Link>
      </div>
    );
  }

  const contract = data.contract;
  const our = data.our_company;
  const principal = data.principal_company;
  const isDraft = (contract.status || "").toUpperCase() === "DRAFT";
  const processes = [
    contract.do_cutting ? "Cutting" : null,
    contract.do_sewing ? "Sewing" : null,
    contract.do_finishing ? "Finishing" : null,
  ].filter(Boolean);

  return (
    <div className="qp-root">
      <div className="qp-toolbar no-print">
        <div className="qp-toolbar-left">
          <span className="font-medium text-text-secondary">Inbound Job Work — Contract print</span>
        </div>
        <div className="qp-toolbar-actions flex gap-2">
          <Link
            to={`/app/production/job-work/${contract.id}`}
            className="rounded-lg border border-border bg-surface-raised px-4 py-2 text-sm font-medium text-text-secondary hover:bg-surface-subtle"
          >
            Back to contract
          </Link>
          <button
            type="button"
            onClick={() => window.print()}
            className="rounded-lg border border-primary bg-primary px-4 py-2 text-sm font-semibold text-primary-foreground hover:bg-primary/90"
          >
            Print / Save PDF
          </button>
        </div>
      </div>

      <article className="qp-sheet">
        {isDraft ? (
          <div className="mb-4 rounded border border-amber-300 bg-amber-50 px-3 py-2 text-center text-sm font-semibold text-amber-900">
            DRAFT — not yet confirmed
          </div>
        ) : null}

        <header className="qp-header">
          <div className="qp-header-left">
            <div className="qp-logo-wrap">
              {our.logo ? (
                <SecureImage url={our.logo} alt={`${our.name || "Company"} logo`} className="qp-logo" />
              ) : (
                <div className="qp-logo-fallback">{(our.name || "C").slice(0, 1).toUpperCase()}</div>
              )}
            </div>
            <div>
              <h1 className="text-lg font-bold">{our.name || "Our factory"}</h1>
              {our.address ? <p className="text-xs text-gray-600">{our.address}</p> : null}
              {our.phone ? <p className="text-xs text-gray-600">{our.phone}</p> : null}
            </div>
          </div>
          <div className="text-right">
            <p className="text-xs uppercase tracking-wide text-gray-500">Document</p>
            <h2 className="text-base font-semibold">Inbound Job Work (CMT) Contract Agreement</h2>
            <p className="text-sm">
              {contract.contract_no} · {formatDate(contract.contract_date)}
            </p>
          </div>
        </header>

        <section className="mt-4 grid gap-4 border-y border-gray-200 py-3 text-sm md:grid-cols-2">
          <div>
            <p className="text-xs font-semibold uppercase text-gray-500">Our factory (Contractor)</p>
            <p className="font-medium">{our.name}</p>
            {our.company_code ? <p className="text-xs text-gray-600">Code {our.company_code}</p> : null}
          </div>
          <div>
            <p className="text-xs font-semibold uppercase text-gray-500">Principal company (Customer)</p>
            <p className="font-medium">{principal.legal_entity_name || principal.name}</p>
            {principal.code ? <p className="text-xs text-gray-600">Code {principal.code}</p> : null}
            {principal.address ? <p className="text-xs text-gray-600">{principal.address}</p> : null}
            {principal.phone ? <p className="text-xs text-gray-600">{principal.phone}</p> : null}
          </div>
        </section>

        {data.final_buyer ? (
          <p className="mt-2 text-sm">
            Final buyer: <strong>{data.final_buyer.name}</strong>
            {data.final_buyer.code ? ` (${data.final_buyer.code})` : ""}
          </p>
        ) : null}

        <section className="mt-4 text-sm">
          <h3 className="font-semibold">Scope of work</h3>
          <p className="mt-1">Processes: {processes.join(", ") || "—"}</p>
          <p>
            CM rate: {formatMoney(contract.cm_rate)} {contract.currency}
            {contract.vat_rate_pct && Number(contract.vat_rate_pct) > 0 ? ` · VAT ${contract.vat_rate_pct}%` : ""}
          </p>
          {contract.payment_terms ? <p>Payment terms: {contract.payment_terms}</p> : null}
          <p>
            Contract date {formatDate(contract.contract_date)} · Due {formatDate(contract.due_date)}
          </p>
        </section>

        <section className="mt-4">
          <h3 className="text-sm font-semibold">Deliverables</h3>
          <table className="mt-2 w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b">
                <th className="py-1">Style</th>
                <th className="py-1">Color</th>
                <th className="py-1">Size</th>
                <th className="py-1">Ordered qty</th>
              </tr>
            </thead>
            <tbody>
              {contract.deliverables.map((d) => (
                <tr key={d.id} className="border-b border-gray-100">
                  <td className="py-1">{d.style_ref || "—"}</td>
                  <td className="py-1">{d.color || "—"}</td>
                  <td className="py-1">{d.size || "—"}</td>
                  <td className="py-1">{d.qty_ordered}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-2 text-xs text-gray-600">
            {data.estimated_cm.label}: net {formatMoney(data.estimated_cm.net_amount)} · VAT{" "}
            {formatMoney(data.estimated_cm.vat_amount)} · gross {formatMoney(data.estimated_cm.gross_amount)}{" "}
            {data.estimated_cm.currency}
          </p>
        </section>

        <section className="mt-4">
          <h3 className="text-sm font-semibold">Free-issue materials (zero value)</h3>
          <p className="text-xs text-gray-600">Customer materials — custody only; no stock valuation or inventory GL.</p>
          <table className="mt-2 w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b">
                <th className="py-1">Item</th>
                <th className="py-1">Per pc</th>
                <th className="py-1">Planned qty</th>
              </tr>
            </thead>
            <tbody>
              {contract.materials.map((m) => (
                <tr key={m.id} className="border-b border-gray-100">
                  <td className="py-1">
                    {[m.item_code, m.item_name].filter(Boolean).join(" · ") || `#${m.item_id}`}
                  </td>
                  <td className="py-1">{m.consumption_per_unit}</td>
                  <td className="py-1">{m.qty_planned}</td>
                </tr>
              ))}
              {contract.materials.length === 0 ? (
                <tr>
                  <td colSpan={3} className="py-2 text-gray-500">
                    None listed
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </section>

        {contract.terms_and_conditions?.length ? (
          <section className="mt-4">
            <h3 className="text-sm font-semibold">Terms &amp; conditions</h3>
            <ol className="mt-2 list-decimal space-y-1 pl-5 text-xs">
              {contract.terms_and_conditions.map((t, i) => (
                <li key={i}>{t}</li>
              ))}
            </ol>
          </section>
        ) : null}

        <section className="mt-8 grid gap-6 border-t border-gray-200 pt-6 text-xs md:grid-cols-2">
          <div className="min-h-[120px] border border-dashed border-gray-300 p-3">
            <p className="font-semibold">Our factory — authorized signatory</p>
            <p className="mt-2">{contract.our_signatory_name || "Name: ________________"}</p>
            <p>{contract.our_signatory_designation || "Designation: ________________"}</p>
            <p className="mt-6">Signature / Official seal</p>
            <p className="mt-8">Date: {formatDate(contract.contract_signed_date)}</p>
          </div>
          <div className="min-h-[120px] border border-dashed border-gray-300 p-3">
            <p className="font-semibold">Principal company — authorized signatory</p>
            <p className="mt-2">{contract.principal_signatory_name || "Name: ________________"}</p>
            <p>{contract.principal_signatory_designation || "Designation: ________________"}</p>
            <p className="mt-6">Signature / Official seal</p>
            <p className="mt-8">Date: ______________</p>
          </div>
          <div className="min-h-[80px] border border-dashed border-gray-300 p-3">
            <p className="font-semibold">Witness 1</p>
            <p className="mt-6">Name / Signature</p>
          </div>
          <div className="min-h-[80px] border border-dashed border-gray-300 p-3">
            <p className="font-semibold">Witness 2</p>
            <p className="mt-6">Name / Signature</p>
          </div>
        </section>

        {data.note ? <p className="mt-4 text-[11px] text-gray-500">{data.note}</p> : null}
      </article>
    </div>
  );
}

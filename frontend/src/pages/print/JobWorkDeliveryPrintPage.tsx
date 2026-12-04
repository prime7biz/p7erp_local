import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { jobWorkApi, type JobWorkDeliveryPrint } from "@/api/jobWork";
import { SecureImage } from "@/components/SecureImage";
import { logApiError } from "@/utils/logApiError";
import "@/styles/quotation-print.css";

function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? value : d.toLocaleDateString();
}

export function JobWorkDeliveryPrintPage() {
  const { jobId, deliveryId } = useParams<{ jobId: string; deliveryId: string }>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [data, setData] = useState<JobWorkDeliveryPrint | null>(null);

  useEffect(() => {
    const cid = jobId ? Number(jobId) : 0;
    const did = deliveryId ? Number(deliveryId) : 0;
    if (!Number.isFinite(cid) || cid <= 0 || !Number.isFinite(did) || did <= 0) {
      setError("Invalid delivery print link.");
      setLoading(false);
      return;
    }
    jobWorkApi
      .getDeliveryPrint(cid, did)
      .then(setData)
      .catch((e) => {
        logApiError("JobWorkDeliveryPrintPage.load", e);
        setError(e instanceof Error ? e.message : "Failed to load delivery print.");
      })
      .finally(() => setLoading(false));
  }, [jobId, deliveryId]);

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
          {error || "Delivery not found."}
        </div>
        <Link
          to={jobId ? `/app/production/job-work/${jobId}` : "/app/production/job-work"}
          className="inline-block rounded-lg border border-border bg-surface-raised px-3 py-1.5 text-sm text-text-secondary hover:bg-surface-subtle"
        >
          Back to contract
        </Link>
      </div>
    );
  }

  const delivery = data.delivery;
  const our = data.our_company;
  const principal = data.principal_company;

  return (
    <div className="qp-root">
      <div className="qp-toolbar no-print">
        <div className="qp-toolbar-left">
          <span className="font-medium text-text-secondary">Job Work Delivery Note — Print</span>
        </div>
        <div className="qp-toolbar-actions flex gap-2">
          <Link
            to={`/app/production/job-work/${jobId}`}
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
            <h2 className="text-base font-semibold">Job Work Delivery Note</h2>
            <p className="text-sm">{delivery.delivery_no}</p>
            <p className="text-xs text-gray-600">Contract {data.contract_no}</p>
            <p className="text-xs text-gray-600">Date {formatDate(delivery.delivery_date)}</p>
          </div>
        </header>

        <section className="mt-4 grid gap-4 border-y border-gray-200 py-3 text-sm md:grid-cols-2">
          <div>
            <p className="text-xs font-semibold uppercase text-gray-500">Dispatched by (Our factory)</p>
            <p className="font-medium">{our.name}</p>
          </div>
          <div>
            <p className="text-xs font-semibold uppercase text-gray-500">Received by (Principal)</p>
            <p className="font-medium">{principal.legal_entity_name || principal.name || "—"}</p>
            {principal.address ? <p className="text-xs text-gray-600">{principal.address}</p> : null}
            {principal.phone ? <p className="text-xs text-gray-600">{principal.phone}</p> : null}
          </div>
        </section>

        {delivery.reference_doc ? (
          <p className="mt-2 text-sm">Reference: {delivery.reference_doc}</p>
        ) : null}
        {delivery.notes ? <p className="mt-1 text-sm text-gray-700">{delivery.notes}</p> : null}

        <table className="mt-4 w-full border-collapse text-left text-xs">
          <thead>
            <tr className="border-b">
              <th className="py-1">Style</th>
              <th className="py-1">Color</th>
              <th className="py-1">Size</th>
              <th className="py-1">Delivered</th>
              <th className="py-1">Rejected</th>
              <th className="py-1">Accepted</th>
            </tr>
          </thead>
          <tbody>
            {delivery.lines.map((line) => {
              const accepted = Math.max(0, Number(line.qty_delivered || 0) - Number(line.qty_rejected || 0));
              return (
                <tr key={line.id} className="border-b border-gray-100">
                  <td className="py-1">{line.style_ref || "—"}</td>
                  <td className="py-1">{line.color || "—"}</td>
                  <td className="py-1">{line.size || "—"}</td>
                  <td className="py-1">{line.qty_delivered}</td>
                  <td className="py-1">{line.qty_rejected}</td>
                  <td className="py-1">{Number.isFinite(accepted) ? String(accepted) : "—"}</td>
                </tr>
              );
            })}
          </tbody>
          <tfoot>
            <tr className="border-t font-medium">
              <td className="py-2" colSpan={3}>
                Totals
              </td>
              <td className="py-2">{delivery.qty_delivered}</td>
              <td className="py-2">{delivery.qty_rejected}</td>
              <td className="py-2">{delivery.qty_accepted}</td>
            </tr>
          </tfoot>
        </table>

        <p className="mt-4 rounded border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-950">
          Customer Job Work Delivery — No Stock / COGS Posting
        </p>

        <section className="mt-8 grid gap-6 md:grid-cols-2">
          <div className="min-h-[110px] border border-dashed border-gray-300 p-3 text-xs">
            <p className="font-semibold">Dispatched by (Our factory)</p>
            <p className="mt-8">Name / Signature / Date</p>
          </div>
          <div className="min-h-[110px] border border-dashed border-gray-300 p-3 text-xs">
            <p className="font-semibold">Received &amp; verified by (Principal company)</p>
            <p className="mt-8">Name / Signature / Date</p>
          </div>
        </section>

        {data.note ? <p className="mt-4 text-[11px] text-gray-500">{data.note}</p> : null}
      </article>
    </div>
  );
}

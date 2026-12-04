import { useMemo, useState } from "react";
import type { JobWorkContractDetail, JobWorkDelivery } from "@/api/jobWork";
import { jobWorkApi } from "@/api/jobWork";
import { RowActionsMenu } from "@/components/app/RowActionsMenu";

type Mode = "production" | "delivery";

type Props = {
  mode: Mode;
  detail: JobWorkContractDetail;
  deliveries: JobWorkDelivery[];
  prodQty: Record<number, string>;
  delQty: Record<number, string>;
  rejQty: Record<number, string>;
  saving: boolean;
  onProdQty: (id: number, qty: string) => void;
  onDelQty: (id: number, qty: string) => void;
  onRejQty: (id: number, qty: string) => void;
  onAction: (fn: () => Promise<unknown>, ok: string) => Promise<void>;
};

function remainingToDeliver(ordered: string, delivered: string): string {
  const o = Number(ordered);
  const d = Number(delivered);
  if (!Number.isFinite(o) || !Number.isFinite(d)) return "0";
  const rem = o - d;
  return rem > 0 ? String(rem) : "0";
}

function acceptedPreview(delivered: string, rejected: string): string {
  const d = Number(delivered || "0");
  const r = Number(rejected || "0");
  if (!Number.isFinite(d) || !Number.isFinite(r)) return "—";
  return String(Math.max(0, d - r));
}

/** Produced qty (Phase 1 manual) and job-work delivery notes (no stock / COGS). */
export function JobWorkDeliverablesPanel({
  mode,
  detail,
  deliveries,
  prodQty,
  delQty,
  rejQty,
  saving,
  onProdQty,
  onDelQty,
  onRejQty,
  onAction,
}: Props) {
  const [deliveryDate, setDeliveryDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [referenceDoc, setReferenceDoc] = useState("");
  const [notes, setNotes] = useState("");
  const [openActionsId, setOpenActionsId] = useState<number | string | null>(null);

  const canOperate = detail.status !== "DRAFT" && detail.status !== "CLOSED";

  const totalsHint = useMemo(
    () =>
      detail.deliverables.map((d) => ({
        id: d.id,
        remaining: remainingToDeliver(d.qty_ordered, d.qty_delivered),
      })),
    [detail.deliverables],
  );

  if (mode === "production") {
    return (
      <div className="space-y-3 rounded-xl border border-gray-200 bg-white p-4">
        {detail.deliverables.map((d) => (
          <div key={d.id} className="flex flex-wrap items-end gap-2 border-b border-gray-100 pb-3 text-sm">
            <div className="min-w-[180px]">
              <p className="font-medium">
                {[d.style_ref, d.color, d.size].filter(Boolean).join(" / ") || `Line #${d.id}`}
              </p>
              <p className="text-xs text-gray-500">
                Ordered {d.qty_ordered} · Delivered {d.qty_delivered}
              </p>
            </div>
            <label>
              Produced
              <input
                value={prodQty[d.id] ?? d.qty_produced}
                onChange={(e) => onProdQty(d.id, e.target.value)}
                className="ml-2 rounded-lg border border-gray-300 px-2 py-1"
              />
            </label>
          </div>
        ))}
        {canOperate ? (
          <button
            type="button"
            disabled={saving}
            className="rounded-lg bg-brand-primary px-3 py-2 text-sm text-white"
            onClick={() =>
              void onAction(
                () =>
                  jobWorkApi.produce(
                    detail.id,
                    detail.deliverables.map((d) => ({
                      deliverable_id: d.id,
                      qty_produced: prodQty[d.id] ?? d.qty_produced,
                    })),
                  ),
                "Production saved",
              )
            }
          >
            Save produced qty
          </button>
        ) : null}
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {canOperate ? (
        <div className="rounded-xl border border-gray-200 bg-white p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <p className="text-sm font-medium">Record delivery (accepted = delivered − rejected)</p>
            <button
              type="button"
              className="rounded-lg border px-2.5 py-1 text-xs"
              onClick={() => {
                for (const row of totalsHint) {
                  if (row.remaining !== "0") onDelQty(row.id, row.remaining);
                }
              }}
            >
              Fill remaining
            </button>
          </div>
          <div className="mb-3 grid gap-2 md:grid-cols-3">
            <label className="text-sm">
              Delivery date
              <input
                type="date"
                className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-2"
                value={deliveryDate}
                onChange={(e) => setDeliveryDate(e.target.value)}
              />
            </label>
            <label className="text-sm">
              Reference doc (gate / challan / vehicle)
              <input
                className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-2"
                value={referenceDoc}
                onChange={(e) => setReferenceDoc(e.target.value)}
              />
            </label>
            <label className="text-sm">
              Notes
              <input
                className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-2"
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
              />
            </label>
          </div>
          {detail.deliverables.map((d) => {
            const rem = remainingToDeliver(d.qty_ordered, d.qty_delivered);
            const del = delQty[d.id] ?? "";
            const rej = rejQty[d.id] ?? "0";
            return (
              <div key={d.id} className="mb-2 flex flex-wrap items-center gap-2 text-sm">
                <span className="min-w-[140px]">
                  {[d.style_ref, d.color, d.size].filter(Boolean).join(" / ") || `#${d.id}`}
                </span>
                <span className="text-xs text-gray-500">
                  Ordered {d.qty_ordered} · Delivered {d.qty_delivered} · Remaining {rem}
                </span>
                <input
                  value={del}
                  onChange={(e) => onDelQty(d.id, e.target.value)}
                  placeholder="Delivered"
                  className="w-28 rounded-lg border border-gray-300 px-2 py-1"
                />
                <input
                  value={rej}
                  onChange={(e) => onRejQty(d.id, e.target.value)}
                  placeholder="Rejected"
                  className="w-28 rounded-lg border border-gray-300 px-2 py-1"
                />
                <span className="text-xs text-gray-600">Accepted preview {acceptedPreview(del, rej)}</span>
              </div>
            );
          })}
          <button
            type="button"
            disabled={saving}
            className="mt-2 rounded-lg bg-brand-primary px-3 py-2 text-sm text-white"
            onClick={() =>
              void onAction(
                () =>
                  jobWorkApi.createDelivery(detail.id, {
                    delivery_date: deliveryDate || undefined,
                    reference_doc: referenceDoc || undefined,
                    notes: notes || undefined,
                    lines: detail.deliverables
                      .filter((d) => (delQty[d.id] || "0") !== "0" && (delQty[d.id] || "").trim() !== "")
                      .map((d) => ({
                        deliverable_id: d.id,
                        qty_delivered: delQty[d.id] || "0",
                        qty_rejected: rejQty[d.id] || "0",
                      })),
                  }),
                "Delivery recorded",
              )
            }
          >
            Save delivery note
          </button>
        </div>
      ) : null}

      <div className="overflow-x-auto rounded-xl border border-gray-200 bg-white">
        <table className="min-w-full text-left text-sm">
          <thead className="bg-gray-50 text-xs uppercase text-gray-500">
            <tr>
              <th className="px-3 py-2">Delivery</th>
              <th className="px-3 py-2">Date</th>
              <th className="px-3 py-2">Ref</th>
              <th className="px-3 py-2">Delivered</th>
              <th className="px-3 py-2">Rejected</th>
              <th className="px-3 py-2">Accepted</th>
              <th className="px-3 py-2">Lines</th>
              <th className="px-3 py-2">Actions</th>
            </tr>
          </thead>
          <tbody>
            {deliveries.length === 0 ? (
              <tr>
                <td colSpan={8} className="px-3 py-3 text-gray-500">
                  None yet
                </td>
              </tr>
            ) : null}
            {deliveries.map((d) => (
              <tr key={d.id} className="border-t">
                <td className="px-3 py-2">{d.delivery_no}</td>
                <td className="px-3 py-2">{d.delivery_date}</td>
                <td className="px-3 py-2">{d.reference_doc || "—"}</td>
                <td className="px-3 py-2">{d.qty_delivered}</td>
                <td className="px-3 py-2">{d.qty_rejected}</td>
                <td className="px-3 py-2 font-medium">{d.qty_accepted}</td>
                <td className="px-3 py-2 text-xs text-gray-600">
                  {d.lines
                    .map((l) => [l.style_ref, l.color, l.size].filter(Boolean).join("/") || `#${l.id}`)
                    .slice(0, 3)
                    .join(", ")}
                  {d.lines.length > 3 ? ` +${d.lines.length - 3}` : ""}
                </td>
                <td className="px-3 py-2">
                  <RowActionsMenu
                    rowId={d.id}
                    openId={openActionsId}
                    onOpenChange={setOpenActionsId}
                    items={[
                      {
                        key: "print",
                        label: "Print delivery note",
                        href: `/app/production/job-work/${detail.id}/deliveries/${d.id}/print`,
                      },
                    ]}
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

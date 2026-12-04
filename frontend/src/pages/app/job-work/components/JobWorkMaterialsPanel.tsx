import { useCallback, useEffect, useState } from "react";
import {
  jobWorkApi,
  type JobWorkContractDetail,
  type JobWorkMaterial,
  type JobWorkMaterialLedgerRow,
} from "@/api/jobWork";
import { RemoteSearchSelect } from "@/components/app/RemoteSearchSelect";
import { logApiError } from "@/utils/logApiError";
import { fetchJobWorkItemPage, hydrateJobWorkItem } from "./jobWorkLookups";

type Props = {
  detail: JobWorkContractDetail;
  matLineId: number;
  matQty: string;
  saving: boolean;
  onMatLineId: (id: number) => void;
  onMatQty: (qty: string) => void;
  onAction: (fn: () => Promise<unknown>, ok: string) => Promise<void>;
  onDetailRefresh: () => Promise<void>;
};

function materialLabel(m: JobWorkMaterial): string {
  const name = [m.item_code, m.item_name].filter(Boolean).join(" · ");
  return name || `Item #${m.item_id}`;
}

function softVariance(m: JobWorkMaterial): string | null {
  const planned = Number(m.qty_planned);
  const received = Number(m.qty_received);
  if (!Number.isFinite(planned) || !Number.isFinite(received)) return null;
  const diff = received - planned;
  if (Math.abs(diff) < 1e-9) return null;
  return diff > 0 ? `+${diff}` : String(diff);
}

function remainingPlanned(m: JobWorkMaterial): string {
  const planned = Number(m.qty_planned);
  const received = Number(m.qty_received);
  if (!Number.isFinite(planned) || !Number.isFinite(received)) return "0";
  const rem = planned - received;
  return rem > 0 ? String(rem) : "0";
}

/** Zero-value customer materials: receive / consume / return (no inventory GL). */
export function JobWorkMaterialsPanel({
  detail,
  matLineId,
  matQty,
  saving,
  onMatLineId,
  onMatQty,
  onAction,
  onDetailRefresh,
}: Props) {
  const isDraft = detail.status === "DRAFT";
  const canMove = detail.status !== "DRAFT" && detail.status !== "CLOSED";

  type DraftMat = {
    item_id: number;
    style_id: number | null;
    colorway_id: number | null;
    consumption_per_unit: string;
    qty_planned: string;
    notes: string;
  };

  const [draftRows, setDraftRows] = useState<DraftMat[]>(() =>
    detail.materials.map((m) => ({
      item_id: m.item_id,
      style_id: m.style_id ?? null,
      colorway_id: m.colorway_id ?? null,
      consumption_per_unit: m.consumption_per_unit,
      qty_planned: m.qty_planned,
      notes: m.notes ?? "",
    })),
  );
  const [receiveDoc, setReceiveDoc] = useState("");
  const [receiveDate, setReceiveDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [receiveNote, setReceiveNote] = useState("");
  const [receiveQtys, setReceiveQtys] = useState<Record<number, string>>({});

  const [ledger, setLedger] = useState<JobWorkMaterialLedgerRow[]>([]);
  const [ledgerTotal, setLedgerTotal] = useState(0);
  const [ledgerOffset, setLedgerOffset] = useState(0);
  const ledgerLimit = 50;
  const [ledgerLoading, setLedgerLoading] = useState(false);

  useEffect(() => {
    setDraftRows(
      detail.materials.map((m) => ({
        item_id: m.item_id,
        style_id: m.style_id ?? null,
        colorway_id: m.colorway_id ?? null,
        consumption_per_unit: m.consumption_per_unit,
        qty_planned: m.qty_planned,
        notes: m.notes ?? "",
      })),
    );
  }, [detail.materials]);

  const loadLedger = useCallback(
    async (offset = 0) => {
      setLedgerLoading(true);
      try {
        const res = await jobWorkApi.listMaterialLedger(detail.id, { limit: ledgerLimit, offset });
        setLedger(res.rows);
        setLedgerTotal(res.total ?? res.rows.length);
        setLedgerOffset(offset);
      } catch (e) {
        logApiError("JobWorkMaterialsPanel.ledger", e);
      } finally {
        setLedgerLoading(false);
      }
    },
    [detail.id],
  );

  useEffect(() => {
    if (!isDraft) void loadLedger(0);
  }, [isDraft, loadLedger, detail.updated_at]);

  function fillRemaining() {
    const next: Record<number, string> = {};
    for (const m of detail.materials) {
      const rem = remainingPlanned(m);
      if (rem !== "0") next[m.id] = rem;
    }
    setReceiveQtys(next);
  }

  return (
    <div className="space-y-4">
      <div className="overflow-x-auto rounded-xl border border-gray-200 bg-white">
        <table className="min-w-full text-left text-sm">
          <thead className="bg-gray-50 text-xs uppercase text-gray-500">
            <tr>
              <th className="px-3 py-2">Item</th>
              <th className="px-3 py-2">Per pc</th>
              <th className="px-3 py-2">Planned</th>
              <th className="px-3 py-2">Received</th>
              <th className="px-3 py-2">Consumed</th>
              <th className="px-3 py-2">Returned</th>
              <th className="px-3 py-2">Remaining</th>
              <th className="px-3 py-2">Variance</th>
            </tr>
          </thead>
          <tbody>
            {detail.materials.map((m) => {
              const variance = softVariance(m);
              const over = variance && Number(variance) > 0;
              return (
                <tr key={m.id} className="border-t">
                  <td className="px-3 py-2">{materialLabel(m)}</td>
                  <td className="px-3 py-2">{m.consumption_per_unit}</td>
                  <td className="px-3 py-2">{m.qty_planned}</td>
                  <td className="px-3 py-2">{m.qty_received}</td>
                  <td className="px-3 py-2">{m.qty_consumed}</td>
                  <td className="px-3 py-2">{m.qty_returned}</td>
                  <td className="px-3 py-2 font-medium">{m.qty_remaining}</td>
                  <td className={`px-3 py-2 text-xs ${over ? "text-amber-700" : "text-gray-500"}`}>
                    {variance ?? "—"}
                    {over ? " (over receive)" : ""}
                  </td>
                </tr>
              );
            })}
            {detail.materials.length === 0 ? (
              <tr>
                <td colSpan={8} className="px-3 py-3 text-gray-500">
                  No materials yet.
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>

      {isDraft ? (
        <div className="space-y-3 rounded-xl border border-gray-200 bg-white p-4">
          <p className="text-sm font-medium">Edit planned materials (Draft only)</p>
          {draftRows.map((row, index) => (
            <div key={index} className="grid gap-2 border-b border-gray-100 pb-3 md:grid-cols-4">
              <div className="md:col-span-2">
                <RemoteSearchSelect
                  value={row.item_id || null}
                  onChange={(v) => {
                    setDraftRows((prev) =>
                      prev.map((r, i) => (i === index ? { ...r, item_id: Number(v || 0) } : r)),
                    );
                  }}
                  fetchPage={fetchJobWorkItemPage}
                  hydrateById={hydrateJobWorkItem}
                  placeholder="Item"
                  menuPortal
                />
              </div>
              <input
                className="rounded-lg border border-gray-300 px-2 py-2 text-sm"
                value={row.consumption_per_unit}
                onChange={(e) => {
                  const value = e.target.value;
                  setDraftRows((prev) =>
                    prev.map((r, i) => (i === index ? { ...r, consumption_per_unit: value } : r)),
                  );
                }}
                placeholder="Consumption / pc"
              />
              <input
                className="rounded-lg border border-gray-300 px-2 py-2 text-sm"
                value={row.qty_planned}
                onChange={(e) => {
                  const value = e.target.value;
                  setDraftRows((prev) =>
                    prev.map((r, i) => (i === index ? { ...r, qty_planned: value } : r)),
                  );
                }}
                placeholder="Planned qty"
              />
            </div>
          ))}
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className="rounded-lg border px-3 py-1.5 text-xs"
              onClick={() =>
                setDraftRows([...draftRows, { item_id: 0, style_id: null, colorway_id: null, consumption_per_unit: "0", qty_planned: "0", notes: "" }])
              }
            >
              Add line
            </button>
            <button
              type="button"
              disabled={saving}
              className="rounded-lg bg-brand-primary px-3 py-1.5 text-sm text-white disabled:opacity-60"
              onClick={() =>
                void onAction(async () => {
                  await jobWorkApi.updateContract(detail.id, {
                    materials: draftRows
                      .filter((r) => r.item_id > 0)
                      .map((r) => ({
                        item_id: r.item_id,
                        style_id: r.style_id,
                        colorway_id: r.colorway_id,
                        consumption_per_unit: r.consumption_per_unit || "0",
                        qty_planned: r.qty_planned || "0",
                        notes: r.notes || null,
                      })),
                  });
                  await onDetailRefresh();
                }, "Materials saved")
              }
            >
              Save planned materials
            </button>
          </div>
        </div>
      ) : null}

      {canMove ? (
        <div className="space-y-3 rounded-xl border border-gray-200 bg-white p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-sm font-medium">Receive materials sheet</p>
            <button type="button" className="rounded-lg border px-2.5 py-1 text-xs" onClick={fillRemaining}>
              Fill remaining planned
            </button>
          </div>
          <div className="grid gap-2 md:grid-cols-3">
            <label className="text-sm">
              Doc no
              <input
                className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-2"
                value={receiveDoc}
                onChange={(e) => setReceiveDoc(e.target.value)}
                maxLength={64}
              />
            </label>
            <label className="text-sm">
              Date
              <input
                type="date"
                className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-2"
                value={receiveDate}
                onChange={(e) => setReceiveDate(e.target.value)}
              />
            </label>
            <label className="text-sm">
              Note
              <input
                className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-2"
                value={receiveNote}
                onChange={(e) => setReceiveNote(e.target.value)}
                maxLength={1000}
              />
            </label>
          </div>
          {detail.materials.map((m) => (
            <div key={m.id} className="flex flex-wrap items-center gap-2 text-sm">
              <span className="min-w-[180px]">{materialLabel(m)}</span>
              <span className="text-xs text-gray-500">Remaining planned {remainingPlanned(m)}</span>
              <input
                className="w-28 rounded-lg border border-gray-300 px-2 py-1"
                value={receiveQtys[m.id] ?? ""}
                onChange={(e) => setReceiveQtys((p) => ({ ...p, [m.id]: e.target.value }))}
                placeholder="Qty"
              />
            </div>
          ))}
          <button
            type="button"
            disabled={saving}
            className="rounded-lg bg-brand-primary px-3 py-2 text-sm text-white disabled:opacity-60"
            onClick={() => {
              const lines = detail.materials
                .map((m) => ({ material_id: m.id, qty: (receiveQtys[m.id] || "").trim() }))
                .filter((l) => l.qty && l.qty !== "0");
              if (!lines.length) return;
              void onAction(
                () =>
                  jobWorkApi.receiveMaterialsBatch(detail.id, {
                    doc_no: receiveDoc || null,
                    movement_date: receiveDate || null,
                    note: receiveNote || null,
                    lines,
                  }),
                "Materials received",
              ).then(() => {
                setReceiveQtys({});
                void loadLedger(0);
              });
            }}
          >
            Receive batch
          </button>

          <div className="mt-4 flex flex-wrap items-end gap-2 border-t pt-4">
            <label className="text-sm">
              Material line
              <select
                value={matLineId}
                onChange={(e) => onMatLineId(Number(e.target.value))}
                className="mt-1 block rounded-lg border border-gray-300 px-2 py-2"
              >
                {detail.materials.map((m) => (
                  <option key={m.id} value={m.id}>
                    {materialLabel(m)}
                  </option>
                ))}
              </select>
            </label>
            <label className="text-sm">
              Qty
              <input
                value={matQty}
                onChange={(e) => onMatQty(e.target.value)}
                className="mt-1 block rounded-lg border border-gray-300 px-2 py-2"
              />
            </label>
            <button
              type="button"
              disabled={saving}
              className="rounded-lg border px-3 py-2 text-sm"
              onClick={() =>
                void onAction(
                  () => jobWorkApi.consumeMaterial(detail.id, { material_id: matLineId, qty: matQty }),
                  "Consumed",
                ).then(() => loadLedger(0))
              }
            >
              Consume
            </button>
            <button
              type="button"
              disabled={saving}
              className="rounded-lg border px-3 py-2 text-sm"
              onClick={() =>
                void onAction(
                  () => jobWorkApi.returnMaterial(detail.id, { material_id: matLineId, qty: matQty }),
                  "Returned",
                ).then(() => loadLedger(0))
              }
            >
              Return unused
            </button>
          </div>
        </div>
      ) : null}

      {!isDraft ? (
        <div className="rounded-xl border border-gray-200 bg-white p-4">
          <div className="mb-2 flex items-center justify-between gap-2">
            <p className="text-sm font-medium">Material movement ledger</p>
            <span className="text-xs text-gray-500">
              {ledgerTotal} row{ledgerTotal === 1 ? "" : "s"}
            </span>
          </div>
          {ledgerLoading ? <p className="text-sm text-gray-500">Loading…</p> : null}
          <div className="overflow-x-auto">
            <table className="min-w-full text-left text-sm">
              <thead className="bg-gray-50 text-xs uppercase text-gray-500">
                <tr>
                  <th className="px-2 py-2">Date</th>
                  <th className="px-2 py-2">Kind</th>
                  <th className="px-2 py-2">Material</th>
                  <th className="px-2 py-2">Qty</th>
                  <th className="px-2 py-2">Doc</th>
                  <th className="px-2 py-2">Note</th>
                </tr>
              </thead>
              <tbody>
                {ledger.map((row) => {
                  const mat = detail.materials.find((m) => m.id === row.material_id);
                  return (
                    <tr key={row.id} className="border-t">
                      <td className="px-2 py-1.5">{row.movement_date}</td>
                      <td className="px-2 py-1.5">{row.movement_kind}</td>
                      <td className="px-2 py-1.5">{mat ? materialLabel(mat) : `#${row.material_id}`}</td>
                      <td className="px-2 py-1.5">{row.qty}</td>
                      <td className="px-2 py-1.5">{row.doc_no || "—"}</td>
                      <td className="px-2 py-1.5">{row.note || "—"}</td>
                    </tr>
                  );
                })}
                {!ledgerLoading && ledger.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="px-2 py-3 text-gray-500">
                      No movements yet.
                    </td>
                  </tr>
                ) : null}
              </tbody>
            </table>
          </div>
          {ledgerTotal > ledgerLimit ? (
            <div className="mt-2 flex gap-2">
              <button
                type="button"
                className="rounded border px-2 py-1 text-xs disabled:opacity-50"
                disabled={ledgerOffset <= 0 || ledgerLoading}
                onClick={() => void loadLedger(Math.max(0, ledgerOffset - ledgerLimit))}
              >
                Previous
              </button>
              <button
                type="button"
                className="rounded border px-2 py-1 text-xs disabled:opacity-50"
                disabled={ledgerOffset + ledgerLimit >= ledgerTotal || ledgerLoading}
                onClick={() => void loadLedger(ledgerOffset + ledgerLimit)}
              >
                Next
              </button>
            </div>
          ) : null}
        </div>
      ) : null}

      <p className="text-xs text-gray-500">
        Customer materials stay on this ledger only — no inventory valuation or GL.
      </p>
    </div>
  );
}

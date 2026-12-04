import { RemoteSearchSelect } from "@/components/app/RemoteSearchSelect";
import type { JobWorkMaterialIn } from "@/api/jobWork";
import { fetchJobWorkItemPage, hydrateJobWorkItem } from "./jobWorkLookups";

const CTL = "w-full rounded-lg border border-gray-300 px-2 py-1.5 text-sm";

type Props = {
  rows: JobWorkMaterialIn[];
  onChange: (rows: JobWorkMaterialIn[]) => void;
  disabled?: boolean;
};

export function JobWorkMaterialsEditor({ rows, onChange, disabled }: Props) {
  function update(index: number, patch: Partial<JobWorkMaterialIn>) {
    const next = rows.map((r, i) => (i === index ? { ...r, ...patch } : r));
    onChange(next);
  }

  function addRow() {
    onChange([...rows, { item_id: 0, consumption_per_unit: "0", qty_planned: "0", notes: "" }]);
  }

  function removeRow(index: number) {
    onChange(rows.filter((_, i) => i !== index));
  }

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-gray-900">Planned materials (free-issue)</h3>
          <p className="text-xs text-gray-500">Customer materials — zero value. Qty stays on the job-work ledger only (no stock / GL).</p>
        </div>
        {!disabled ? (
          <button type="button" onClick={addRow} className="rounded-lg border border-gray-300 px-2.5 py-1 text-xs text-gray-700 hover:bg-gray-50">
            Add material
          </button>
        ) : null}
      </div>
      <div className="overflow-x-auto rounded-xl border border-gray-200">
        <table className="min-w-full text-left text-sm">
          <thead className="bg-gray-50 text-xs uppercase text-gray-500">
            <tr>
              <th className="px-2 py-2">Item *</th>
              <th className="px-2 py-2">Consumption / pc</th>
              <th className="px-2 py-2">Planned qty</th>
              <th className="px-2 py-2">Notes</th>
              <th className="px-2 py-2">Actions</th>
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 ? (
              <tr>
                <td colSpan={5} className="px-3 py-3 text-sm text-gray-500">
                  Optional — add free-issue fabric / trim lines, or leave empty and add later while Draft.
                </td>
              </tr>
            ) : null}
            {rows.map((row, index) => (
              <tr key={index} className="border-t border-gray-100 align-top">
                <td className="min-w-[220px] px-2 py-2">
                  <RemoteSearchSelect
                    value={row.item_id || null}
                    onChange={(v) => update(index, { item_id: Number(v || 0) })}
                    fetchPage={fetchJobWorkItemPage}
                    hydrateById={hydrateJobWorkItem}
                    placeholder="Search item"
                    menuPortal
                    disabled={disabled}
                    className={!row.item_id ? "border-amber-400 bg-amber-50" : undefined}
                  />
                </td>
                <td className="px-2 py-2">
                  <input
                    className={CTL}
                    disabled={disabled}
                    value={row.consumption_per_unit ?? "0"}
                    onChange={(e) => update(index, { consumption_per_unit: e.target.value })}
                  />
                </td>
                <td className="px-2 py-2">
                  <input
                    className={CTL}
                    disabled={disabled}
                    value={row.qty_planned ?? "0"}
                    onChange={(e) => update(index, { qty_planned: e.target.value })}
                  />
                </td>
                <td className="px-2 py-2">
                  <input className={CTL} disabled={disabled} value={row.notes ?? ""} onChange={(e) => update(index, { notes: e.target.value })} />
                </td>
                <td className="px-2 py-2">
                  {!disabled ? (
                    <button
                      type="button"
                      className="rounded-md px-2 py-1.5 text-xs text-red-600 hover:bg-red-50"
                      onClick={() => removeRow(index)}
                    >
                      Remove
                    </button>
                  ) : null}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

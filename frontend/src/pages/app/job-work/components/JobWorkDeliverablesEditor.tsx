import { RemoteSearchSelect } from "@/components/app/RemoteSearchSelect";
import type { JobWorkDeliverableIn } from "@/api/jobWork";
import { fetchJobWorkStylePage, hydrateJobWorkStyle } from "./jobWorkLookups";

const CTL = "w-full rounded-lg border border-gray-300 px-2 py-1.5 text-sm";

type Props = {
  rows: JobWorkDeliverableIn[];
  onChange: (rows: JobWorkDeliverableIn[]) => void;
  requireStyle?: boolean;
  disabled?: boolean;
};

export function JobWorkDeliverablesEditor({ rows, onChange, requireStyle = false, disabled }: Props) {
  function update(index: number, patch: Partial<JobWorkDeliverableIn>) {
    const next = rows.map((r, i) => (i === index ? { ...r, ...patch } : r));
    onChange(next);
  }

  function addRow() {
    onChange([...rows, { style_ref: "", color: "", size: "", qty_ordered: "0", notes: "" }]);
  }

  function removeRow(index: number) {
    if (rows.length <= 1) {
      onChange([{ style_ref: "", color: "", size: "", qty_ordered: "0", notes: "" }]);
      return;
    }
    onChange(rows.filter((_, i) => i !== index));
  }

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-gray-900">Deliverables (ordered qty)</h3>
        {!disabled ? (
          <button type="button" onClick={addRow} className="rounded-lg border border-gray-300 px-2.5 py-1 text-xs text-gray-700 hover:bg-gray-50">
            Add line
          </button>
        ) : null}
      </div>
      <div className="overflow-x-auto rounded-xl border border-gray-200">
        <table className="min-w-full text-left text-sm">
          <thead className="bg-gray-50 text-xs uppercase text-gray-500">
            <tr>
              <th className="px-2 py-2">Style ref</th>
              <th className="px-2 py-2">Style{requireStyle ? " *" : ""}</th>
              <th className="px-2 py-2">Color</th>
              <th className="px-2 py-2">Size</th>
              <th className="px-2 py-2">Ordered qty</th>
              <th className="px-2 py-2">Notes</th>
              <th className="px-2 py-2">Actions</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row, index) => (
              <tr key={index} className="border-t border-gray-100 align-top">
                <td className="px-2 py-2">
                  <input
                    className={CTL}
                    disabled={disabled}
                    value={row.style_ref ?? ""}
                    onChange={(e) => update(index, { style_ref: e.target.value })}
                    placeholder="Style ref"
                  />
                </td>
                <td className="min-w-[200px] px-2 py-2">
                  <RemoteSearchSelect
                    value={row.style_id ?? null}
                    onChange={(v) => update(index, { style_id: v ? Number(v) : null })}
                    fetchPage={fetchJobWorkStylePage}
                    hydrateById={hydrateJobWorkStyle}
                    placeholder="Search style"
                    menuPortal
                    disabled={disabled}
                    className={requireStyle && !row.style_id ? "border-amber-400 bg-amber-50" : undefined}
                  />
                </td>
                <td className="px-2 py-2">
                  <input className={CTL} disabled={disabled} value={row.color ?? ""} onChange={(e) => update(index, { color: e.target.value })} />
                </td>
                <td className="px-2 py-2">
                  <input className={CTL} disabled={disabled} value={row.size ?? ""} onChange={(e) => update(index, { size: e.target.value })} />
                </td>
                <td className="px-2 py-2">
                  <input
                    className={CTL}
                    disabled={disabled}
                    value={row.qty_ordered ?? "0"}
                    onChange={(e) => update(index, { qty_ordered: e.target.value })}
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

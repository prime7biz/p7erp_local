import { useEffect, useState } from "react";
import { api } from "@/api/client";
import { logApiError } from "@/utils/logApiError";

type SuggestLine = {
  source_line_id: number;
  item_id: number | null;
  item_code?: string | null;
  item_name?: string | null;
  description?: string | null;
  uom?: string | null;
  category?: string | null;
  bom_net_consumption_per_unit: number;
  wastage_pct: number;
  process_loss_pct: number;
  bom_expected_unit_price: number;
};

type Suggestion = {
  bom_id: number;
  bom_code?: string | null;
  style_code?: string | null;
  style_name?: string | null;
  department?: string | null;
  status?: string | null;
  line_count: number;
  lines: SuggestLine[];
};

export function BomSimilarSuggestModal({
  bomId,
  open,
  onClose,
  onApplyLine,
}: {
  bomId: number;
  open: boolean;
  onClose: () => void;
  onApplyLine: (line: SuggestLine) => Promise<void>;
}) {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [summary, setSummary] = useState("");
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]);
  const [activeBomId, setActiveBomId] = useState<number | null>(null);
  const [applied, setApplied] = useState<Record<number, boolean>>({});
  const [applying, setApplying] = useState<number | null>(null);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setLoading(true);
    setError("");
    setApplied({});
    setActiveBomId(null);
    void (async () => {
      try {
        const res = await api.getSimilarStyleBomSuggestions(bomId, 5);
        if (cancelled) return;
        setSummary(res.summary || "");
        setSuggestions(res.suggestions || []);
        setActiveBomId(res.suggestions?.[0]?.bom_id ?? null);
      } catch (e) {
        logApiError("BomSimilarSuggestModal.load", e);
        if (!cancelled) setError(e instanceof Error ? e.message : "Could not load suggestions");
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [open, bomId]);

  if (!open) return null;

  const active = suggestions.find((s) => s.bom_id === activeBomId) ?? null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <div className="flex max-h-[90vh] w-full max-w-3xl flex-col overflow-hidden rounded-xl border border-border bg-surface-raised shadow-xl">
        <div className="flex items-center justify-between border-b border-border px-4 py-3">
          <div>
            <h2 className="text-base font-semibold text-text-primary">Suggest from similar style BOM</h2>
            <p className="text-xs text-text-muted">
              Read-only preview. Apply copies a line into this DRAFT BOM — nothing is auto-saved beyond that add.
            </p>
          </div>
          <button
            type="button"
            className="rounded-lg border border-border px-2 py-1 text-xs"
            onClick={onClose}
          >
            Close
          </button>
        </div>

        <div className="flex-1 space-y-3 overflow-y-auto p-4">
          {loading ? <p className="text-sm text-text-muted">Loading similar BOMs…</p> : null}
          {error ? (
            <div className="rounded-lg border border-status-danger/20 bg-status-danger-subtle px-3 py-2 text-sm text-status-danger-foreground">
              {error}
            </div>
          ) : null}
          {!loading && !error ? (
            <p className="text-sm text-text-secondary">{summary || "No suggestions."}</p>
          ) : null}

          {suggestions.length > 0 ? (
            <div className="flex flex-wrap gap-2">
              {suggestions.map((s) => (
                <button
                  key={s.bom_id}
                  type="button"
                  className={`rounded-lg border px-2.5 py-1 text-xs ${
                    activeBomId === s.bom_id
                      ? "border-brand-primary bg-brand-primary/10 text-brand-primary"
                      : "border-border text-text-secondary hover:bg-surface-subtle"
                  }`}
                  onClick={() => setActiveBomId(s.bom_id)}
                >
                  {s.style_code || s.bom_code || `BOM #${s.bom_id}`} · {s.line_count} lines
                </button>
              ))}
            </div>
          ) : null}

          {active ? (
            <div className="overflow-x-auto rounded-lg border border-border">
              <table className="min-w-full text-left text-xs">
                <thead className="bg-surface-subtle text-text-muted">
                  <tr>
                    <th className="px-2 py-1.5 font-medium">Item</th>
                    <th className="px-2 py-1.5 font-medium">Net / unit</th>
                    <th className="px-2 py-1.5 font-medium">Wastage %</th>
                    <th className="px-2 py-1.5 font-medium">Price</th>
                    <th className="px-2 py-1.5 font-medium">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {active.lines.map((ln) => {
                    const label =
                      ln.item_code || ln.item_name || ln.description || `Line #${ln.source_line_id}`;
                    const done = applied[ln.source_line_id];
                    return (
                      <tr key={ln.source_line_id} className="border-t border-border">
                        <td className="px-2 py-1.5 text-text-primary">
                          <div className="font-medium">{label}</div>
                          <div className="text-text-muted">
                            {ln.category || "MATERIAL"}
                            {ln.uom ? ` · ${ln.uom}` : ""}
                          </div>
                        </td>
                        <td className="px-2 py-1.5">{ln.bom_net_consumption_per_unit}</td>
                        <td className="px-2 py-1.5">{ln.wastage_pct}</td>
                        <td className="px-2 py-1.5">{ln.bom_expected_unit_price}</td>
                        <td className="px-2 py-1.5">
                          <button
                            type="button"
                            disabled={done || applying === ln.source_line_id || !ln.item_id}
                            className="rounded border border-border-strong px-2 py-1 text-xs disabled:opacity-50"
                            title={!ln.item_id ? "Source line has no item — cannot apply" : undefined}
                            onClick={() => {
                              void (async () => {
                                setApplying(ln.source_line_id);
                                try {
                                  await onApplyLine(ln);
                                  setApplied((prev) => ({ ...prev, [ln.source_line_id]: true }));
                                } catch (e) {
                                  logApiError("BomSimilarSuggestModal.apply", e);
                                  setError(e instanceof Error ? e.message : "Apply failed");
                                } finally {
                                  setApplying(null);
                                }
                              })();
                            }}
                          >
                            {done ? "Applied" : applying === ln.source_line_id ? "Applying…" : "Apply line"}
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}

import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { api } from "@/api/client";
import type { CommercialDriftExplainResponse } from "@/api/models";
import { logApiError } from "@/utils/logApiError";

/**
 * Wave 1A: commercial drift explain on Merch Control Tower.
 * Read-only list of order-vs-quotation snapshot differences + rules (or optional AI) summary.
 */
export function CommercialDriftExplainPanel() {
  const [data, setData] = useState<CommercialDriftExplainResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [wording, setWording] = useState(false);
  const [error, setError] = useState("");
  const [expandedId, setExpandedId] = useState<number | null>(null);

  const load = useCallback(async (worded = false) => {
    if (worded) setWording(true);
    else setLoading(true);
    setError("");
    try {
      const res = await api.getMerchCommercialDriftExplain(worded);
      setData(res);
    } catch (e) {
      logApiError("CommercialDriftExplainPanel.load", e);
      setError(e instanceof Error ? e.message : "Failed to load commercial drift");
    } finally {
      setLoading(false);
      setWording(false);
    }
  }, []);

  useEffect(() => {
    void load(false);
  }, [load]);

  if (loading && !data) {
    return (
      <section className="rounded-xl border border-border bg-surface-raised p-4" aria-label="Commercial drift">
        <p className="text-sm text-text-muted">Loading commercial drift…</p>
      </section>
    );
  }

  if (error && !data) {
    return (
      <section className="rounded-xl border border-border bg-surface-raised p-4" aria-label="Commercial drift">
        <p className="text-sm text-status-danger-foreground">{error}</p>
      </section>
    );
  }

  if (!data) return null;

  return (
    <section className="rounded-xl border border-border bg-surface-raised p-4 space-y-3" aria-label="Commercial drift">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="text-base font-semibold text-text-primary">Commercial drift explain</h2>
          <p className="mt-1 text-xs text-text-secondary">
            Orders where the live quotation no longer matches the frozen conversion snapshot. Advisory only — nothing
            is changed automatically.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void load(false)}
            disabled={loading || wording}
            className="rounded-lg border border-border-strong px-2.5 py-1 text-xs text-text-primary hover:bg-surface-subtle disabled:opacity-50"
          >
            Refresh
          </button>
          <button
            type="button"
            onClick={() => void load(true)}
            disabled={loading || wording || data.order_count === 0}
            className="rounded-lg border border-border-strong px-2.5 py-1 text-xs text-text-primary hover:bg-surface-subtle disabled:opacity-50"
            title="Optional AI wording from count facts only; falls back to rules if unavailable"
          >
            {wording ? "Writing…" : "Plain-language explain"}
          </button>
        </div>
      </div>

      <div className="rounded-lg border border-border bg-surface-subtle/50 px-3 py-2 text-sm text-text-primary">
        <p>{data.explain}</p>
        <p className="mt-1 text-[11px] text-text-muted">
          Source: {data.source === "ai" ? "AI wording (numbers checked)" : "Rules"} · scanned up to {data.scan_cap}{" "}
          recent orders · {data.order_count} with drift · {data.discrepancy_count} line(s)
        </p>
      </div>

      {data.order_count === 0 ? (
        <p className="text-sm text-text-secondary">No drifted orders in this scan.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="min-w-full text-sm">
            <thead className="bg-surface-subtle text-left text-text-secondary">
              <tr>
                <th className="px-3 py-2">Order</th>
                <th className="px-3 py-2">Quotation</th>
                <th className="px-3 py-2">Codes</th>
                <th className="px-3 py-2 text-right">Details</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((item) => {
                const open = expandedId === item.order_id;
                return (
                  <tr key={item.order_id} className="border-t border-border align-top">
                    <td className="px-3 py-2 font-medium text-text-primary">
                      <Link className="hover:underline" to={`/app/orders/${item.order_id}`}>
                        {item.order_code}
                      </Link>
                    </td>
                    <td className="px-3 py-2 text-text-secondary">
                      {item.quotation_id != null ? (
                        <Link className="hover:underline" to={`/app/quotations/${item.quotation_id}`}>
                          {item.quotation_code ?? `#${item.quotation_id}`}
                        </Link>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td className="px-3 py-2 text-text-secondary">
                      <span className="text-xs">{item.codes.join(", ")}</span>
                    </td>
                    <td className="px-3 py-2 text-right">
                      <button
                        type="button"
                        className="text-xs text-status-info-foreground hover:underline"
                        onClick={() => setExpandedId(open ? null : item.order_id)}
                      >
                        {open ? "Hide" : "Show"}
                      </button>
                      {open ? (
                        <ul className="mt-2 space-y-1 text-left text-xs text-text-secondary">
                          {item.discrepancies.map((d) => (
                            <li key={d.code + d.message.slice(0, 24)}>
                              <span className="font-medium text-text-primary">{d.code}</span>: {d.message}
                            </li>
                          ))}
                        </ul>
                      ) : null}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

import { useCallback, useEffect, useMemo, useState } from "react";
import { api, type DeadStockActionsReport, type StockAgingReport } from "@/api/client";
import { AppPageHeader } from "@/components/app/AppPageHeader";
import { useLatestRequest } from "@/hooks/useLatestRequest";
import { logApiError } from "@/utils/logApiError";

export function StockAgingPage() {
  const [report, setReport] = useState<StockAgingReport | null>(null);
  const [bucket, setBucket] = useState("");
  const [error, setError] = useState("");
  const [deadStock, setDeadStock] = useState<DeadStockActionsReport | null>(null);

  const latest = useLatestRequest();

  useEffect(() => {
    let cancelled = false;
    api
      .getDeadStockActions()
      .then((res) => {
        if (!cancelled) setDeadStock(res);
      })
      .catch((e) => {
        logApiError("StockAgingPage.deadStock", e);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const load = useCallback(async () => {
    const token = latest.begin();
    setError("");
    try {
      const res = await api.getStockAgingReport({ bucket: bucket || undefined });
      if (!latest.isCurrent(token)) return;
      setReport(res);
    } catch (e) {
      logApiError("StockAgingPage.load", e);
      if (!latest.isCurrent(token)) return;
      setError((e as Error).message);
    }
  }, [latest, bucket]);

  useEffect(() => {
    void load();
  }, [load]);

  const maxVal = useMemo(() => {
    const vals = (report?.buckets || []).map((b) => Number(b.value) || 0);
    return Math.max(...vals, 1);
  }, [report]);

  return (
    <div className="space-y-4 p-4 md:p-6">
      <AppPageHeader
        title="Stock Aging"
        description="Batch age buckets by receipt date — highlight slow-moving value at risk"
      />
      {error ? (
        <p className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>
      ) : null}
      {report?.alert ? (
        <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">
          {report.alert}
        </p>
      ) : null}

      <div className="flex flex-wrap items-end gap-3 rounded-lg border border-gray-200 bg-white p-4">
        <label className="text-sm">
          Bucket
          <select
            className="mt-1 block rounded-lg border border-gray-300 px-2 py-1.5"
            value={bucket}
            onChange={(e) => setBucket(e.target.value)}
          >
            <option value="">All</option>
            {["0-30", "31-60", "61-90", "91-180", "181-365", "365+"].map((b) => (
              <option key={b} value={b}>
                {b}
              </option>
            ))}
          </select>
        </label>
        <button
          type="button"
          onClick={() => void load()}
          className="rounded-lg bg-slate-800 px-4 py-2 text-sm text-white hover:bg-slate-700"
        >
          Refresh
        </button>
      </div>

      {report ? (
        <div className="rounded-lg border border-gray-200 bg-white p-4">
          <h2 className="text-sm font-semibold">Value by aging bucket</h2>
          <div className="mt-3 space-y-2">
            {report.buckets.map((b) => {
              const w = Math.round((100 * (Number(b.value) || 0)) / maxVal);
              return (
                <div key={b.bucket} className="flex items-center gap-3 text-sm">
                  <span className="w-20 text-gray-600">{b.bucket}</span>
                  <div className="h-4 flex-1 rounded bg-gray-100">
                    <div className="h-4 rounded bg-slate-700" style={{ width: `${w}%` }} />
                  </div>
                  <span className="w-28 text-right tabular-nums">{b.value}</span>
                </div>
              );
            })}
          </div>
          <p className="mt-3 text-xs text-gray-500">
            Slow-moving (&gt;180d): {report.slow_moving_value_180_plus} · Total: {report.total_value}
          </p>
        </div>
      ) : null}

      {deadStock?.enabled ? (
        <div className="rounded-lg border border-gray-200 bg-white p-4" data-testid="dead-stock-actions">
          <h2 className="text-sm font-semibold">Dead-stock actions (suggestions only)</h2>
          <p className="mt-1 text-xs text-gray-500">
            Batches at least {deadStock.aging_days ?? 90} days old, with no issue for {deadStock.idle_days ?? 90} days
            (or never issued), and not already needed by an open order. Nothing changes here: decide and act in the
            usual screens.
          </p>
          <div className="mt-3 flex flex-wrap gap-2 text-sm">
            {deadStock.by_action.map((a) => (
              <span
                key={a.action_code}
                className={
                  a.severity === "high"
                    ? "rounded-full border border-red-200 bg-red-50 px-3 py-1 text-red-800"
                    : "rounded-full border border-amber-200 bg-amber-50 px-3 py-1 text-amber-900"
                }
              >
                {a.label}: {a.row_count} batch{a.row_count === 1 ? "" : "es"} · {a.value}
              </span>
            ))}
          </div>
          {deadStock.row_count === 0 ? (
            <p className="mt-3 text-sm text-gray-500">No dead-stock batches right now.</p>
          ) : (
            <div className="mt-3 overflow-x-auto">
              <table className="min-w-full text-left text-sm">
                <thead className="border-b bg-gray-50 text-xs text-gray-500">
                  <tr>
                    <th className="px-3 py-2">Item</th>
                    <th className="px-3 py-2">Batch</th>
                    <th className="px-3 py-2 text-right">Days</th>
                    <th className="px-3 py-2 text-right">Value</th>
                    <th className="px-3 py-2 text-right">Open demand</th>
                    <th className="px-3 py-2">Last issued</th>
                    <th className="px-3 py-2">Suggested action</th>
                  </tr>
                </thead>
                <tbody>
                  {deadStock.rows.map((r) => (
                    <tr key={r.batch_id} className="border-b border-gray-100">
                      <td className="px-3 py-2">
                        {r.item_code} — {r.item_name}
                      </td>
                      <td className="px-3 py-2">{r.batch_number}</td>
                      <td className="px-3 py-2 text-right">{r.days_in_stock}</td>
                      <td className="px-3 py-2 text-right">{r.value}</td>
                      <td className="px-3 py-2 text-right" title="Open hard order demand for this item (all batches)">
                        {r.open_hard_demand_qty}
                      </td>
                      <td className="px-3 py-2">
                        {r.never_issued ? "Never issued" : `${r.last_outflow_date} (${r.days_since_outflow} days ago)`}
                      </td>
                      <td className="px-3 py-2">{r.action_label}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {deadStock.truncated ? (
                <p className="mt-2 text-xs text-gray-500">Showing the 500 largest rows only.</p>
              ) : null}
            </div>
          )}
        </div>
      ) : null}

      <div className="overflow-x-auto rounded-lg border border-gray-200 bg-white">
        <table className="min-w-full text-left text-sm">
          <thead className="border-b bg-gray-50 text-xs text-gray-500">
            <tr>
              <th className="px-3 py-2">Item</th>
              <th className="px-3 py-2">Batch</th>
              <th className="px-3 py-2">Receipt</th>
              <th className="px-3 py-2 text-right">Days</th>
              <th className="px-3 py-2 text-right">Qty</th>
              <th className="px-3 py-2 text-right">Value</th>
              <th className="px-3 py-2">Bucket</th>
            </tr>
          </thead>
          <tbody>
            {(report?.lines || []).length === 0 ? (
              <tr>
                <td colSpan={7} className="px-3 py-6 text-center text-gray-500">
                  No open batches to age.
                </td>
              </tr>
            ) : (
              (report?.lines || []).map((r) => (
                <tr key={r.batch_id} className="border-b border-gray-100">
                  <td className="px-3 py-2">
                    {r.item_code} — {r.item_name}
                  </td>
                  <td className="px-3 py-2">{r.batch_number}</td>
                  <td className="px-3 py-2">{r.receipt_date}</td>
                  <td className="px-3 py-2 text-right">{r.days_in_stock}</td>
                  <td className="px-3 py-2 text-right">{r.qty}</td>
                  <td className="px-3 py-2 text-right">{r.value}</td>
                  <td className="px-3 py-2">{r.bucket}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

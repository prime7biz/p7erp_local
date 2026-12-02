import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, type BuyerArScorecardResponse } from "@/api/client";
import { AppPageHeader } from "@/components/app/AppPageHeader";
import { useLatestRequest } from "@/hooks/useLatestRequest";
import { todayLocalISO } from "@/lib/dates";
import { logApiError } from "@/utils/logApiError";

export function BuyerArScorecardPage() {
  const [asOf, setAsOf] = useState(todayLocalISO());
  const [data, setData] = useState<BuyerArScorecardResponse | null>(null);
  const [error, setError] = useState("");

  const latest = useLatestRequest();

  const load = useCallback(async () => {
    const token = latest.begin();
    setError("");
    try {
      const res = await api.getBuyerArScorecard({ as_of_date: asOf });
      if (!latest.isCurrent(token)) return;
      setData(res);
    } catch (e) {
      logApiError("BuyerArScorecardPage.load", e);
      if (!latest.isCurrent(token)) return;
      setError((e as Error).message);
      setData(null);
    }
  }, [latest, asOf]);

  useEffect(() => {
    void load();
  }, [load]);

  const rows = data?.rows ?? [];

  return (
    <div className="space-y-4 p-4 md:p-6">
      <AppPageHeader
        title="Buyer AR Scorecard"
        description="Open receivable aging by buyer (overdue share and days outstanding). This is not classic sales-turnover DSO. Only bills linked to a customer in base currency are counted."
      />
      {error ? (
        <p className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>
      ) : null}
      {data?.note ? <p className="text-xs text-gray-500">{data.note}</p> : null}

      <div className="flex flex-wrap items-end gap-3 rounded-lg border border-gray-200 bg-white p-4">
        <label className="text-sm">
          As of
          <input
            type="date"
            className="mt-1 block rounded-lg border border-gray-300 px-2 py-1.5"
            value={asOf}
            onChange={(e) => setAsOf(e.target.value)}
          />
        </label>
        <button
          type="button"
          onClick={() => void load()}
          className="rounded-lg bg-slate-800 px-4 py-2 text-sm text-white hover:bg-slate-700"
        >
          Refresh
        </button>
        <Link to="/app/accounts/reports/ar-ap-aging" className="text-sm text-slate-700 underline">
          AR/AP Aging
        </Link>
      </div>

      <div className="overflow-x-auto rounded-lg border border-gray-200 bg-white">
        <table className="min-w-full text-left text-sm">
          <thead className="border-b bg-gray-50 text-xs text-gray-500">
            <tr>
              <th className="px-3 py-2">Buyer</th>
              <th className="px-3 py-2">Band</th>
              <th className="px-3 py-2 text-right">Open AR</th>
              <th className="px-3 py-2 text-right">Overdue AR</th>
              <th className="px-3 py-2 text-right">Overdue %</th>
              <th className="px-3 py-2 text-right">Avg days</th>
              <th className="px-3 py-2 text-right">Bills</th>
              <th className="px-3 py-2">Terms</th>
              <th className="px-3 py-2 text-right">Credit util %</th>
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 ? (
              <tr>
                <td colSpan={9} className="px-3 py-6 text-center text-gray-500">
                  No linked open receivable bills for this as-of date (or the feature flag is off).
                </td>
              </tr>
            ) : (
              rows.map((r) => (
                <tr key={r.customer_id} className="border-b border-gray-100">
                  <td className="px-3 py-2 font-medium">
                    <Link className="underline" to={`/app/customers/${r.customer_id}`}>
                      {r.customer_name ?? `#${r.customer_id}`}
                    </Link>
                  </td>
                  <td className="px-3 py-2 text-xs text-gray-700">{r.score_band}</td>
                  <td className="px-3 py-2 text-right">{r.open_ar}</td>
                  <td className="px-3 py-2 text-right">{r.overdue_ar}</td>
                  <td className="px-3 py-2 text-right">{r.overdue_pct}%</td>
                  <td className="px-3 py-2 text-right">{r.avg_days_outstanding}</td>
                  <td className="px-3 py-2 text-right">
                    {r.overdue_bill_count}/{r.open_bill_count}
                  </td>
                  <td className="px-3 py-2 text-xs text-gray-600">{r.payment_terms ?? "—"}</td>
                  <td className="px-3 py-2 text-right">
                    {r.credit_utilisation_pct == null ? "—" : `${r.credit_utilisation_pct}%`}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

/**
 * HR → Manpower → Crew gap: planned vs present + advisory OT hours (P2-7).
 * Needs tenant flag crew_gap_ot_v1. Hours only — never shows OT money.
 */
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { productionManpowerApi, type CrewGapOtResponse } from "@/api/hrManpower";
import { HrPageHeader } from "@/components/hr/HrPageHeader";
import { todayLocalISO } from "@/lib/dates";
import { logApiError } from "@/utils/logApiError";

export function HrManpowerCrewGapPage() {
  const [asOf, setAsOf] = useState(todayLocalISO());
  const [data, setData] = useState<CrewGapOtResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const res = await productionManpowerApi.crewGapOt({ production_date: asOf });
      setData(res);
    } catch (e) {
      logApiError("HrManpowerCrewGapPage.load", e);
      setError(e instanceof Error ? e.message : "Could not load crew gap.");
      setData(null);
    } finally {
      setLoading(false);
    }
  }, [asOf]);

  useEffect(() => {
    void load();
  }, [load]);

  const rows = data?.rows ?? [];

  return (
    <div className="space-y-4">
      <HrPageHeader
        title="Crew gap & OT advisory"
        description="Compares planned vs present on the daily crew sheet. Advisory OT hours = shortfall × shift hours (not a payroll instruction). Recorded OT is approved hours only — amounts stay hidden."
      />

      <div className="flex flex-wrap items-end gap-3 text-sm">
        <label className="flex flex-col gap-1">
          <span className="text-text-secondary">Date</span>
          <input
            type="date"
            className="rounded border border-border bg-surface px-2 py-1"
            value={asOf}
            onChange={(e) => setAsOf(e.target.value)}
          />
        </label>
        <button
          type="button"
          className="rounded bg-slate-800 px-3 py-1.5 text-white hover:bg-slate-700"
          onClick={() => void load()}
        >
          Refresh
        </button>
        <Link className="text-primary underline" to="/app/production/crew-daily">
          Daily crew sheet
        </Link>
        <Link className="text-primary underline" to="/app/hr/manpower?tab=floor">
          Floor plan
        </Link>
      </div>

      {error ? <p className="text-sm text-danger">{error}</p> : null}
      {loading ? <p className="text-sm text-text-secondary">Loading…</p> : null}
      {data?.note ? <p className="text-xs text-text-muted">{data.note}</p> : null}

      {data ? (
        <div className="grid gap-3 sm:grid-cols-3 text-sm">
          <div className="rounded border border-border bg-surface p-3">
            <div className="text-text-secondary">Shortfall heads</div>
            <div className="text-lg font-semibold">{data.total_shortfall_heads}</div>
          </div>
          <div className="rounded border border-border bg-surface p-3">
            <div className="text-text-secondary">Advisory OT hours</div>
            <div className="text-lg font-semibold">{data.total_advisory_ot_hours}</div>
          </div>
          <div className="rounded border border-border bg-surface p-3">
            <div className="text-text-secondary">Approved OT hours (day)</div>
            <div className="text-lg font-semibold">{data.recorded_approved_ot_hours}</div>
          </div>
        </div>
      ) : null}

      <div className="overflow-x-auto">
        <table className="min-w-full text-sm">
          <thead>
            <tr className="border-b border-border text-left text-text-secondary">
              <th className="py-2 pr-3">Line</th>
              <th className="py-2 pr-3">Role</th>
              <th className="py-2 pr-3">Band</th>
              <th className="py-2 pr-3 text-right">Planned</th>
              <th className="py-2 pr-3 text-right">Present</th>
              <th className="py-2 pr-3 text-right">Shortfall</th>
              <th className="py-2 pr-3 text-right">Shift hrs</th>
              <th className="py-2 pr-3 text-right">Advisory OT</th>
            </tr>
          </thead>
          <tbody>
            {!loading && rows.length === 0 ? (
              <tr>
                <td colSpan={8} className="py-6 text-center text-text-secondary">
                  No daily crew rows for this date (or the feature flag is off).
                </td>
              </tr>
            ) : (
              rows.map((r) => (
                <tr key={`${r.sewing_line_id}-${r.shift_id}-${r.crew_role_id}`} className="border-b border-border/60">
                  <td className="py-2 pr-3 font-medium">
                    {r.line_code} {r.line_name}
                  </td>
                  <td className="py-2 pr-3">{r.role_name}</td>
                  <td className="py-2 pr-3 text-xs">{r.score_band}</td>
                  <td className="py-2 pr-3 text-right">{r.planned_count}</td>
                  <td className="py-2 pr-3 text-right">{r.actual_present}</td>
                  <td className="py-2 pr-3 text-right">{r.shortfall}</td>
                  <td className="py-2 pr-3 text-right">{r.shift_hours}</td>
                  <td className="py-2 pr-3 text-right">{r.advisory_ot_hours}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

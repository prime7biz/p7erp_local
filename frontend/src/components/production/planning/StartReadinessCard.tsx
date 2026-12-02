/**
 * P1-5: material shortage vs line-plan start (flag `start_readiness_alerts_enabled`, default OFF).
 * Read-only card on Production Planning → Pipeline. Quantities come from GET /inventory/start-readiness.
 */
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Loader2, RefreshCw } from "lucide-react";
import { api } from "@/api/client";
import { useAuth } from "@/context/AuthContext";
import { logApiError } from "@/utils/logApiError";
import {
  isStartReadinessEnabled,
  summarizeStartReadiness,
  topAtRiskPlans,
  type StartReadinessReport,
} from "./startReadinessLogic";

export function StartReadinessCard() {
  const enabled = isStartReadinessEnabled(useAuth().me?.feature_flags as Record<string, unknown> | undefined);
  const [data, setData] = useState<StartReadinessReport | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const load = () => {
    if (!enabled) return;
    setLoading(true);
    setError("");
    api
      .getStartReadiness(14)
      .then((r) => setData(r))
      .catch((e) => {
        logApiError("StartReadinessCard.load", e);
        setError(e instanceof Error ? e.message : "Could not load start readiness");
        setData(null);
      })
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    load();
    // Flag / tenant change remounts via auth; intentional one-shot on mount when enabled.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled]);

  if (!enabled) return null;

  const summary = summarizeStartReadiness(data);
  const atRisk = topAtRiskPlans(data?.line_plans ?? [], 5);

  return (
    <div className="rounded-xl border border-border bg-surface-raised p-4" data-testid="start-readiness-card">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-text-primary">Material start readiness</h3>
          <p className="text-xs text-text-muted">
            Line plans starting in the next {data?.window_days ?? 14} days — on-hand, holds and open PO ETA (read-only).
          </p>
        </div>
        <button
          type="button"
          onClick={() => load()}
          disabled={loading}
          className="inline-flex items-center gap-1 rounded-lg border border-border px-2.5 py-1 text-xs text-text-secondary hover:bg-surface-subtle disabled:opacity-50"
        >
          {loading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
          Refresh
        </button>
      </div>

      {error ? (
        <p className="text-sm text-status-danger-foreground" role="alert">
          {error}
        </p>
      ) : (
        <p className="text-sm text-text-secondary">{loading && !data ? "Checking materials…" : summary.headline}</p>
      )}

      {summary.atRisk > 0 ? (
        <ul className="mt-3 space-y-1.5 text-xs">
          {atRisk.map((row) => (
            <li
              key={row.config_id}
              className="flex flex-wrap items-baseline justify-between gap-2 rounded border border-status-warning/30 bg-status-warning-subtle px-2 py-1.5 text-status-warning-foreground"
            >
              <span>
                <span className="font-medium">{row.order_code}</span>
                <span className="text-text-muted"> · {row.line_code}</span>
                <span className="text-text-muted"> · starts in {row.days_to_start}d</span>
              </span>
              <Link className="underline" to={`/app/production/planning?order_id=${row.order_id}`}>
                Open order
              </Link>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

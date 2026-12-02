/**
 * P1-4: EWMA completion / delay forecast (flag `completion_forecast_v1`, default OFF).
 * Read-only card on Production Planning → Pipeline. GET /production/forecast/line-plans.
 */
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Loader2, RefreshCw } from "lucide-react";
import { api } from "@/api/client";
import { useAuth } from "@/context/AuthContext";
import { logApiError } from "@/utils/logApiError";
import {
  delayLabel,
  isCompletionForecastEnabled,
  summarizeCompletionForecast,
  topWatchPlans,
  type CompletionForecastList,
} from "./completionForecastLogic";

export function CompletionForecastCard() {
  const enabled = isCompletionForecastEnabled(useAuth().me?.feature_flags as Record<string, unknown> | undefined);
  const [data, setData] = useState<CompletionForecastList | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const load = () => {
    if (!enabled) return;
    setLoading(true);
    setError("");
    api
      .getCompletionForecastLinePlans("in_progress")
      .then((r) => setData(r))
      .catch((e) => {
        logApiError("CompletionForecastCard.load", e);
        setError(e instanceof Error ? e.message : "Could not load completion forecast");
        setData(null);
      })
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled]);

  if (!enabled) return null;

  const summary = summarizeCompletionForecast(data);
  const watch = topWatchPlans(data?.items ?? [], 5);

  return (
    <div className="rounded-xl border border-border bg-surface-raised p-4" data-testid="completion-forecast-card">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-text-primary">Completion forecast</h3>
          <p className="text-xs text-text-muted">
            EWMA of actual daily output for in-progress line plans (read-only
            {data?.model_version ? ` · ${data.model_version}` : ""}).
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
        <p className="text-sm text-text-secondary">{loading && !data ? "Forecasting…" : summary.headline}</p>
      )}

      {watch.length > 0 ? (
        <ul className="mt-3 space-y-1.5 text-xs">
          {watch.map((row) => {
            const late = delayLabel(row.delay_vs_plan_days);
            const tone =
              (row.delay_vs_plan_days ?? 0) > 0
                ? "border-status-danger/30 bg-status-danger-subtle text-status-danger-foreground"
                : row.status === "INSUFFICIENT_DATA"
                  ? "border-border bg-surface-subtle text-text-secondary"
                  : "border-status-warning/30 bg-status-warning-subtle text-status-warning-foreground";
            return (
              <li
                key={row.line_style_config_id}
                className={`flex flex-wrap items-baseline justify-between gap-2 rounded border px-2 py-1.5 ${tone}`}
              >
                <span>
                  <span className="font-medium">Plan #{row.line_style_config_id}</span>
                  {row.order_id != null ? <span className="text-text-muted"> · order {row.order_id}</span> : null}
                  {row.forecast_end_date ? <span className="text-text-muted"> · end {row.forecast_end_date}</span> : null}
                  {late ? <span> · {late}</span> : null}
                  {row.status === "INSUFFICIENT_DATA" ? <span> · need more output days</span> : null}
                </span>
                {row.order_id != null ? (
                  <Link className="underline" to={`/app/production/planning?order_id=${row.order_id}`}>
                    Open order
                  </Link>
                ) : null}
              </li>
            );
          })}
        </ul>
      ) : null}
    </div>
  );
}

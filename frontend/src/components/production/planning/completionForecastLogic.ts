/** Pure helpers for the Production Planning completion-forecast card (flag `completion_forecast_v1`). */

export interface CompletionForecastLineItem {
  line_style_config_id: number;
  order_id: number | null;
  line_id?: number;
  remaining_qty?: number;
  daily_rate?: number | null;
  forecast_end_date?: string | null;
  planned_end_date?: string | null;
  delay_vs_plan_days?: number | null;
  confidence?: string | null;
  status: string;
  reason?: string | null;
}

export interface CompletionForecastList {
  model_version?: string;
  as_of?: string;
  truncated?: boolean;
  items: CompletionForecastLineItem[];
}

export function isCompletionForecastEnabled(featureFlags: Record<string, unknown> | null | undefined): boolean {
  return featureFlags?.completion_forecast_v1 === true;
}

export function summarizeCompletionForecast(list: CompletionForecastList | null | undefined): {
  total: number;
  forecasted: number;
  lateVsPlan: number;
  insufficient: number;
  headline: string;
} {
  const items = list?.items ?? [];
  let forecasted = 0;
  let lateVsPlan = 0;
  let insufficient = 0;
  for (const it of items) {
    const st = (it.status || "").toUpperCase();
    if (st === "INSUFFICIENT_DATA") insufficient += 1;
    else if (st === "FORECAST") {
      forecasted += 1;
      if ((it.delay_vs_plan_days ?? 0) > 0) lateVsPlan += 1;
    }
  }
  const total = items.length;
  let headline = "No in-progress line plans to forecast.";
  if (total > 0 && lateVsPlan > 0) {
    headline = `${lateVsPlan} of ${total} in-progress plan(s) are late vs their planned end (EWMA from actual output).`;
  } else if (total > 0 && insufficient === total) {
    headline = `${total} in-progress plan(s) need more daily output history (at least 3 production days) before a date is shown.`;
  } else if (total > 0) {
    headline = `${forecasted} plan(s) have a forecast end date; ${insufficient} still need more output history.`;
  }
  return { total, forecasted, lateVsPlan, insufficient, headline };
}

/** Late vs plan first, then soonest forecast end; skip closed/complete. */
export function topWatchPlans(items: CompletionForecastLineItem[], limit = 5): CompletionForecastLineItem[] {
  const watch = items.filter((it) => {
    const st = (it.status || "").toUpperCase();
    return st === "FORECAST" || st === "INSUFFICIENT_DATA" || st === "BEYOND_HORIZON";
  });
  watch.sort((a, b) => {
    const aLate = a.delay_vs_plan_days ?? 0;
    const bLate = b.delay_vs_plan_days ?? 0;
    if (bLate !== aLate) return bLate - aLate;
    const aEnd = a.forecast_end_date || "9999-12-31";
    const bEnd = b.forecast_end_date || "9999-12-31";
    if (aEnd !== bEnd) return aEnd < bEnd ? -1 : 1;
    return a.line_style_config_id - b.line_style_config_id;
  });
  return watch.slice(0, Math.max(0, limit));
}

export function delayLabel(days: number | null | undefined): string | null {
  if (days == null || days === 0) return null;
  if (days > 0) return `${days}d late vs plan`;
  return `${Math.abs(days)}d ahead of plan`;
}

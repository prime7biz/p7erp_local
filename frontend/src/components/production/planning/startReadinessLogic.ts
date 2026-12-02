/** Pure helpers for the Production Planning start-readiness card (flag `start_readiness_alerts_enabled`). */

export type StartReadinessStatus = "READY" | "AT_RISK" | "NOT_ASSESSED" | string;

export interface StartReadinessLinePlan {
  config_id: number;
  line_code: string;
  line_name: string;
  order_id: number;
  order_code: string;
  start_date: string;
  days_to_start: number;
  status: StartReadinessStatus;
  reason?: string | null;
  short_items?: { item_code: string; item_name: string; shortfall: string }[];
}

export interface StartReadinessReport {
  enabled: boolean;
  window_days?: number;
  today?: string | null;
  line_plans: StartReadinessLinePlan[];
}

export function isStartReadinessEnabled(featureFlags: Record<string, unknown> | null | undefined): boolean {
  return featureFlags?.start_readiness_alerts_enabled === true;
}

export function summarizeStartReadiness(report: StartReadinessReport | null | undefined): {
  atRisk: number;
  ready: number;
  notAssessed: number;
  total: number;
  headline: string;
} {
  const plans = report?.line_plans ?? [];
  let atRisk = 0;
  let ready = 0;
  let notAssessed = 0;
  for (const p of plans) {
    const st = (p.status || "").toUpperCase();
    if (st === "AT_RISK") atRisk += 1;
    else if (st === "READY") ready += 1;
    else notAssessed += 1;
  }
  const total = plans.length;
  let headline = "No line plans in the look-ahead window.";
  if (!report?.enabled) {
    headline = "Start readiness is switched off for this company.";
  } else if (total > 0 && atRisk > 0) {
    headline = `${atRisk} of ${total} line plan(s) are short of materials before start.`;
  } else if (total > 0) {
    headline = `${ready} line plan(s) look ready for materials in the window.`;
  }
  return { atRisk, ready, notAssessed, total, headline };
}

/** Soonest at-risk rows first (fewest days_to_start), capped for the card list. */
export function topAtRiskPlans(plans: StartReadinessLinePlan[], limit = 5): StartReadinessLinePlan[] {
  return plans
    .filter((p) => (p.status || "").toUpperCase() === "AT_RISK")
    .slice()
    .sort((a, b) => a.days_to_start - b.days_to_start || a.config_id - b.config_id)
    .slice(0, Math.max(0, limit));
}

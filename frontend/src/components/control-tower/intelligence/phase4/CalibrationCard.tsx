import { useEffect, useState } from "react";
import { api } from "@/api/client";
import { useAuth } from "@/context/AuthContext";
import { useMfgCalibration } from "@/hooks/useMfgPredictive";
import { logApiError } from "@/utils/logApiError";

import { formatDate, formatDecimal, formatPercent } from "../formatDecimal";
import { Chip, PanelCard, Stat } from "../IntelligenceUi";
import { NoticeBox } from "../phase2/Phase2Ui";
import { ratioToPercentText } from "../phase3/phase3Logic";
import { warningLabel } from "../reasonLabels";
import { loadErrorText } from "./phase4Logic";

function share(v: string | null): string {
  const p = ratioToPercentText(v);
  return p == null ? "—" : formatPercent(p, 0);
}

type PredictionAccuracy = Awaited<ReturnType<typeof api.aiGetPredictionAccuracy>>;

/** How well past forecasts matched what really shipped. Shown only; nothing is recalibrated automatically. */
export function CalibrationCard() {
  const { me } = useAuth();
  const predictionLogOn = me?.feature_flags?.ai_prediction_log_v1 === true;
  const res = useMfgCalibration(true);
  const [predAcc, setPredAcc] = useState<PredictionAccuracy | null>(null);
  const c = res.data;
  const insufficient = c != null && c.status !== "OK";

  useEffect(() => {
    if (!predictionLogOn) {
      setPredAcc(null);
      return;
    }
    let cancelled = false;
    void api
      .aiGetPredictionAccuracy({ capability: "mfg_delivery_forecast" })
      .then((row) => {
        if (!cancelled) setPredAcc(row);
      })
      .catch((err) => {
        logApiError("CalibrationCard.predictionAccuracy", err);
        if (!cancelled) setPredAcc(null);
      });
    return () => {
      cancelled = true;
    };
  }, [predictionLogOn]);

  return (
    <PanelCard
      testId="mfg-calibration"
      title="Forecast accuracy (calibration)"
      subtitle="Past forecasts compared with the real ex-factory date of finished orders (28, 14 and 7 days before the target)."
      loading={res.loading}
      error={res.error ? loadErrorText(res.errorStatus, res.error, "Calibration") : ""}
    >
      {c ? (
        <>
          <div className="flex flex-wrap gap-1">
            <Chip tone={c.calibrated ? "good" : "warn"}>{c.calibrated ? "Calibrated" : "Uncalibrated"}</Chip>
            <Chip>Model {c.model_version}</Chip>
          </div>
          {predAcc?.enabled ? (
            <div className="grid grid-cols-2 gap-2 lg:grid-cols-4" data-testid="prediction-log-mae">
              <Stat label="Logged forecasts" value={predAcc.prediction_count} />
              <Stat label="With outcomes" value={predAcc.outcome_count} />
              <Stat
                label="MAE (days)"
                value={predAcc.mae_days == null ? "—" : formatDecimal(String(predAcc.mae_days), 2)}
                hint="Average |actual − predicted| days from the prediction log (p50, else target)."
              />
              <Stat
                label="On-time rate"
                value={predAcc.on_time_pct == null ? "—" : `${formatDecimal(String(predAcc.on_time_pct), 1)}%`}
              />
            </div>
          ) : null}
          {insufficient ? (
            <NoticeBox tone="warn">
              Not enough finished orders yet: <strong>{c.n}</strong> of the <strong>{c.min_outcomes}</strong> needed have been compared. Until then
              every probability is labelled <em>uncalibrated</em>. {c.n_pending} forecast(s) are still waiting for the order to ship.
            </NoticeBox>
          ) : null}
          {!insufficient ? (
            <>
              <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">
                <Stat label="Orders compared" value={c.n} />
                <Stat label="Brier score" value={formatDecimal(c.brier, 3)} hint="0 = perfect, 0.25 = no better than a coin toss. Lower is better." />
                <Stat label="Finished by safe date (P80)" value={share(c.coverage.p80.share)} hint="Should be close to 80 %." />
                <Stat label="Finished by worst case (P90)" value={share(c.coverage.p90.share)} hint="Should be close to 90 %." />
              </div>
              {c.bins.length ? (
                <div className="overflow-x-auto">
                  <table className="min-w-full text-xs" aria-label="Calibration bins">
                    <thead>
                      <tr className="border-b border-border text-left text-text-muted">
                        <th className="px-2 py-1 font-medium">Forecast probability</th>
                        <th className="px-2 py-1 text-right font-medium">Orders</th>
                        <th className="px-2 py-1 text-right font-medium">Average forecast</th>
                        <th className="px-2 py-1 text-right font-medium">Really on time</th>
                      </tr>
                    </thead>
                    <tbody>
                      {c.bins.map((b) => (
                        <tr key={`${b.lower}-${b.upper}`} className="border-b border-border/60">
                          <td className="px-2 py-1">
                            {share(b.lower)} – {share(b.upper)}
                          </td>
                          <td className="px-2 py-1 text-right">{b.n}</td>
                          <td className="px-2 py-1 text-right">{share(b.mean_probability)}</td>
                          <td className="px-2 py-1 text-right">{share(b.hit_rate)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : null}
              {c.lead_buckets.length ? (
                <p className="text-[11px] text-text-muted">
                  By lead time:{" "}
                  {c.lead_buckets.map((l) => `${l.lead_days} days before: ${l.n} order(s), Brier ${formatDecimal(l.brier, 3)}`).join(" · ")}
                </p>
              ) : null}
            </>
          ) : null}
          {c.notices.map((n) => (
            <p key={n} className="text-[11px] text-text-muted">
              {warningLabel(n)}
            </p>
          ))}
          <p className="text-[11px] text-text-muted">
            As of {formatDate(c.as_of)} · {c.n_snapshots_considered} forecast(s) considered, {c.n_excluded} left out. Results are shown only; the model is
            never recalibrated automatically.
          </p>
        </>
      ) : null}
    </PanelCard>
  );
}

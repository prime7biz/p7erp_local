/**
 * P1-6 daily executive brief (flag `daily_executive_brief_v1`, default OFF).
 * Deterministic counts + optional guarded LLM rewrite (`daily_brief_llm_v1`). Auto-loads the template.
 */
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { RefreshCw, Sparkles } from "lucide-react";
import { api } from "@/api/client";
import { Card } from "@/components/ui/card";
import { useAuth } from "@/context/AuthContext";
import { logApiError } from "@/utils/logApiError";
import {
  briefSourceLabel,
  isDailyBriefLlmEnabled,
  isDailyExecutiveBriefEnabled,
  type DailyBriefBullet,
  type DailyBriefResponse,
} from "./dailyBriefLogic";

export function DailyExecutiveBriefCard() {
  const flags = useAuth().me?.feature_flags as Record<string, unknown> | undefined;
  const enabled = isDailyExecutiveBriefEnabled(flags);
  const llmOn = isDailyBriefLlmEnabled(flags);
  const [data, setData] = useState<DailyBriefResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(
    (rewrite: boolean) => {
      if (!enabled) return;
      setLoading(true);
      setError("");
      api
        .getDailyExecutiveBrief(rewrite && llmOn)
        .then((r) => {
          if (r.enabled === false) {
            setData({ enabled: false });
            return;
          }
          setData(r);
        })
        .catch((e) => {
          logApiError("DailyExecutiveBriefCard.load", e);
          setError(e instanceof Error ? e.message : "Could not load daily brief");
          setData(null);
        })
        .finally(() => setLoading(false));
    },
    [enabled, llmOn],
  );

  useEffect(() => {
    load(false);
  }, [load]);

  if (!enabled) return null;

  const bullets: DailyBriefBullet[] = data?.bullets ?? [];
  const narrative = data?.narrative ?? "";

  return (
    <Card variant="default" className="h-full p-4" data-testid="daily-executive-brief-card">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Sparkles className="h-4 w-4 text-brand-primary" aria-hidden />
          <span className="text-sm font-semibold text-text-primary">Daily executive brief</span>
        </div>
        <div className="flex flex-wrap gap-1.5">
          {llmOn ? (
            <button
              type="button"
              onClick={() => load(true)}
              disabled={loading}
              className="inline-flex h-9 items-center gap-1 rounded-lg border border-border px-2.5 text-xs font-semibold text-text-secondary hover:bg-state-hover disabled:opacity-50"
            >
              Rewrite with AI
            </button>
          ) : null}
          <button
            type="button"
            onClick={() => load(false)}
            disabled={loading}
            aria-label="Refresh daily executive brief"
            className="inline-flex h-9 items-center gap-1 rounded-lg border border-border px-2.5 text-xs font-semibold text-text-secondary hover:bg-state-hover disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} aria-hidden />
            Refresh
          </button>
        </div>
      </div>

      {error ? (
        <p className="text-xs text-status-danger-foreground" role="alert">
          {error}
        </p>
      ) : loading && !data ? (
        <p className="text-xs text-text-muted">Loading today’s counts…</p>
      ) : (
        <>
          {bullets.length > 0 ? (
            <ul className="space-y-1.5 text-sm text-text-secondary">
              {bullets.map((b) => (
                <li key={`${b.link}:${b.text}`} className="flex flex-wrap items-baseline justify-between gap-2">
                  <span>{b.text}</span>
                  <Link to={b.link} className="text-xs font-semibold text-brand-primary hover:underline">
                    Open
                  </Link>
                </li>
              ))}
            </ul>
          ) : narrative ? (
            <pre className="whitespace-pre-wrap font-sans text-sm text-text-secondary">{narrative}</pre>
          ) : (
            <p className="text-xs text-text-muted">No brief yet.</p>
          )}
          <p className="mt-2 text-[10px] text-text-muted">
            {briefSourceLabel(data?.narrative_source, data?.llm_rejected, data?.llm_error)}
            {data?.generated_at ? ` · ${new Date(data.generated_at).toLocaleString()}` : ""}
          </p>
          {data?.disclaimer ? <p className="mt-1 text-[10px] text-text-muted">{data.disclaimer}</p> : null}
        </>
      )}
    </Card>
  );
}

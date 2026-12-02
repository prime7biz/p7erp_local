import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { CheckCircle2, RefreshCw, XCircle } from "lucide-react";
import { api } from "@/api/client";
import type { AiUnifiedApprovalItem } from "@/api/models";
import { AiStateNotice } from "@/pages/app/ai/components/AiStateNotice";

type ViewMode = "pending" | "all";

export function AiUnifiedApprovalsInbox() {
  const [searchParams] = useSearchParams();
  const highlight = searchParams.get("highlight") || "";
  const [view, setView] = useState<ViewMode>("pending");
  const [items, setItems] = useState<AiUnifiedApprovalItem[]>([]);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [enabled, setEnabled] = useState(true);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.aiListUnifiedApprovals({ status: view, limit: 50 });
      setEnabled(res.enabled);
      setItems(res.items);
      setCounts(res.counts || {});
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load approvals.");
    } finally {
      setLoading(false);
    }
  }, [view]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    if (!highlight.startsWith("artifact-")) return;
    const el = document.getElementById(`unified-approval-${highlight}`);
    el?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [highlight, items]);

  const decide = async (row: AiUnifiedApprovalItem, decision: "approve" | "reject") => {
    const key = `${row.source}:${row.id}`;
    let confirmationToken: string | null = null;
    if (decision === "approve" && row.source === "action_run") {
      const hint = row.confirmation_token_hint ? ` (hint ${row.confirmation_token_hint})` : "";
      const entered = window.prompt(
        `Enter the confirmation token for this draft action${hint}. The token was shown once when the draft was proposed.`,
      );
      if (entered == null) return;
      confirmationToken = entered.trim();
      if (!confirmationToken) {
        setError("Confirmation token is required to approve a draft action.");
        return;
      }
    }
    if (decision === "reject" && row.source === "action_run") {
      const ok = window.confirm("Cancel this draft action? Nothing will be saved in the ERP.");
      if (!ok) return;
    }
    setBusyId(key);
    setError(null);
    try {
      await api.aiDecideUnifiedApproval(row.source, row.id, decision, {
        exception_key: row.exception_key ?? null,
        confirmation_token: confirmationToken,
      });
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Decision failed.");
    } finally {
      setBusyId(null);
    }
  };

  if (!enabled) {
    return (
      <AiStateNotice message="Unified AI approvals are off. An admin can enable them in Settings → Configuration → More features." />
    );
  }

  const totalPending =
    (counts.artifact || 0) +
    (counts.governance || 0) +
    (counts.action_run || 0) +
    (counts.governed_ai || 0);

  return (
    <div className="rounded-xl border border-border bg-surface-raised">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-2.5">
        <div>
          <h2 className="text-sm font-semibold text-text-primary">
            {view === "pending" ? "Pending AI approvals" : "AI approvals history"}
          </h2>
          <p className="text-xs text-text-muted">
            One list for draft artifacts, governance proposals, and draft actions. Your draft actions can be confirmed
            here with the one-time token, or cancelled.
          </p>
          <div className="mt-2 flex flex-wrap gap-1.5 text-[11px]">
            <span className="rounded-full bg-surface-subtle px-2 py-0.5 text-text-secondary">
              Artifacts {counts.artifact ?? 0}
            </span>
            <span className="rounded-full bg-surface-subtle px-2 py-0.5 text-text-secondary">
              Governance {counts.governance ?? 0}
            </span>
            <span className="rounded-full bg-surface-subtle px-2 py-0.5 text-text-secondary">
              Draft actions {counts.action_run ?? 0}
            </span>
            {view === "pending" ? (
              <span className="rounded-full bg-status-warning-subtle px-2 py-0.5 text-status-warning-foreground">
                Total {totalPending}
              </span>
            ) : null}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <div className="inline-flex rounded-lg border border-border p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setView("pending")}
              className={`rounded-md px-2.5 py-1 ${view === "pending" ? "bg-surface-subtle font-semibold text-text-primary" : "text-text-secondary"}`}
            >
              Pending
            </button>
            <button
              type="button"
              onClick={() => setView("all")}
              className={`rounded-md px-2.5 py-1 ${view === "all" ? "bg-surface-subtle font-semibold text-text-primary" : "text-text-secondary"}`}
            >
              History
            </button>
          </div>
          <button
            type="button"
            onClick={() => void refresh()}
            disabled={loading}
            className="inline-flex items-center gap-1 rounded-lg border border-border px-2.5 py-1 text-xs text-text-secondary hover:bg-surface-subtle disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      </div>

      {error ? <AiStateNotice type="error" message={error} /> : null}

      {loading && items.length === 0 ? (
        <p className="px-4 py-6 text-sm text-text-muted">Loading...</p>
      ) : items.length === 0 ? (
        <p className="px-4 py-6 text-sm text-text-muted">
          {view === "pending" ? "No pending AI approvals." : "No approval history yet."}
        </p>
      ) : (
        <ul className="divide-y divide-border">
          {items.map((row) => {
            const key = `${row.source}:${row.id}`;
            const rowHighlight =
              row.source === "artifact" ? `artifact-${row.id}` : String(row.id);
            const isHighlighted = highlight === rowHighlight || highlight === `artifact-${row.id}`;
            const busy = busyId === key;
            const showActions = view === "pending" && (row.can_approve || row.can_reject);
            return (
              <li
                key={key}
                id={row.source === "artifact" ? `unified-approval-artifact-${row.id}` : `unified-approval-${row.id}`}
                className={`px-4 py-3 ${isHighlighted ? "bg-status-info-subtle/40" : ""}`}
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="rounded-full bg-surface-subtle px-2 py-0.5 text-[10px] uppercase tracking-wide text-text-secondary">
                        {row.source}
                      </span>
                      <span className="rounded-full bg-surface-subtle px-2 py-0.5 text-[10px] text-text-secondary">
                        {row.status}
                      </span>
                      {row.risk_level ? (
                        <span className="text-[10px] text-text-muted">Risk {row.risk_level}</span>
                      ) : null}
                    </div>
                    <p className="text-sm font-semibold text-text-primary">{row.title}</p>
                    {row.summary ? <p className="text-xs text-text-muted">{row.summary}</p> : null}
                    <Link to={row.href} className="text-xs text-brand-primary hover:underline">
                      Open related tab
                    </Link>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {showActions && row.can_approve ? (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void decide(row, "approve")}
                        className="inline-flex items-center gap-1 rounded-lg border border-border px-2.5 py-1 text-xs text-text-primary hover:bg-surface-subtle disabled:opacity-50"
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        Approve
                      </button>
                    ) : null}
                    {showActions && row.can_reject ? (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void decide(row, "reject")}
                        className="inline-flex items-center gap-1 rounded-lg border border-border px-2.5 py-1 text-xs text-status-danger-foreground hover:bg-surface-subtle disabled:opacity-50"
                      >
                        <XCircle className="h-3.5 w-3.5" />
                        Reject
                      </button>
                    ) : null}
                    {view === "pending" && row.source === "action_run" && !row.can_approve && !row.can_reject ? (
                      <span className="text-[11px] text-text-muted">Only the proposer can confirm</span>
                    ) : null}
                    {view === "pending" && row.source !== "action_run" && !row.can_approve && !row.can_reject ? (
                      <span className="text-[11px] text-text-muted">No action available</span>
                    ) : null}
                    {showActions && row.can_approve && row.source === "action_run" ? (
                      <span className="basis-full text-[10px] text-text-muted">
                        Approve asks for the one-time token{row.confirmation_token_hint ? ` (${row.confirmation_token_hint})` : ""}.
                      </span>
                    ) : null}
                  </div>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

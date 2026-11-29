/**
 * Bulk "Apply new wage schedule": preview who moves to which grade from the schedule's start date, then confirm.
 * Pay never goes down (the server keeps the higher of current and new basic). Re-sending the same request
 * or clicking twice creates no duplicates: the server skips anyone already on the grade.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import { hrBangladeshApi, type WageApplyPreview, type WageApplyResult } from "@/api/hrBangladesh";
import { Banner, Card, Field, Messages, btnPrimary, btnSecondary, inputCls } from "@/components/hr/bd/BdUi";
import { money, useAction, useLoad } from "@/components/hr/bd/bdHooks";

function newRequestId(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) {
    return `wsa-${crypto.randomUUID().replace(/-/g, "").slice(0, 24)}`;
  }
  return `wsa-${Date.now().toString(36)}${Math.random().toString(36).slice(2, 10)}`;
}

export function WageBulkApplyCard() {
  const sets = useLoad(() => hrBangladeshApi.bdRuleSets(), []);
  const approved = useMemo(
    () => (sets.data ?? []).filter((s) => s.status === "APPROVED").sort((a, b) => b.effective_from.localeCompare(a.effective_from)),
    [sets.data],
  );
  const [scheduleId, setScheduleId] = useState<number | null>(null);
  const [preview, setPreview] = useState<WageApplyPreview | null>(null);
  const [include, setInclude] = useState<Record<number, boolean>>({});
  const [grade, setGrade] = useState<Record<number, string>>({});
  const [result, setResult] = useState<WageApplyResult | null>(null);
  const [confirmProblems, setConfirmProblems] = useState<string[]>([]);
  const requestId = useRef(newRequestId());
  const { busy, error, notice, run } = useAction();

  useEffect(() => {
    const first = approved[0];
    if (scheduleId === null && first) setScheduleId(first.id);
  }, [approved, scheduleId]);

  const loadPreview = () => {
    if (scheduleId === null) return;
    setResult(null);
    setConfirmProblems([]);
    void run(async () => {
      const p = await hrBangladeshApi.bdWageApplyPreview(scheduleId);
      setPreview(p);
      setInclude(Object.fromEntries(p.rows.map((r) => [r.employee_id, r.suggested_action === "APPLY"])));
      setGrade(Object.fromEntries(p.rows.map((r) => [r.employee_id, r.target_wage_rate_id ? String(r.target_wage_rate_id) : ""])));
    });
  };

  const chosen = preview ? preview.rows.filter((r) => include[r.employee_id]) : [];

  const confirm = () => {
    if (!preview || scheduleId === null) return;
    const missing = chosen.filter((r) => !grade[r.employee_id]);
    if (missing.length) {
      setConfirmProblems([`Choose a grade for: ${missing.map((r) => r.employee_code).join(", ")}`]);
      return;
    }
    if (chosen.length === 0) {
      setConfirmProblems(["Tick at least one employee to move."]);
      return;
    }
    if (!window.confirm(`Move ${chosen.length} employee(s) to the new schedule from ${preview.effective_from}?`)) return;
    setConfirmProblems([]);
    const items = preview.rows.map((r) =>
      include[r.employee_id]
        ? { employee_id: r.employee_id, action: "APPLY" as const, wage_rate_id: Number(grade[r.employee_id]) }
        : { employee_id: r.employee_id, action: "SKIP" as const },
    );
    void run(async () => {
      const res = await hrBangladeshApi.bdWageApply(scheduleId, { request_id: requestId.current, items });
      setResult(res);
      requestId.current = newRequestId();
      const p = await hrBangladeshApi.bdWageApplyPreview(scheduleId);
      setPreview(p);
      setInclude(Object.fromEntries(p.rows.map((r) => [r.employee_id, r.suggested_action === "APPLY"])));
      setGrade(Object.fromEntries(p.rows.map((r) => [r.employee_id, r.target_wage_rate_id ? String(r.target_wage_rate_id) : ""])));
    }, "Employees moved to the new schedule.");
  };

  if (approved.length === 0) {
    return (
      <Card title="Move employees to a new wage schedule" description="Available once a new schedule is approved.">
        <Banner kind="info">No approved schedule yet. Approve a new version above first.</Banner>
      </Card>
    );
  }

  return (
    <Card
      title="Move employees to a new wage schedule"
      description="Preview first. Each employee moves from the schedule's start date. The new basic is never lower than the current basic, so no one's pay goes down."
    >
      <Messages error={error} notice={notice} />
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="Schedule" htmlFor="bd-wa-schedule">
          <select
            id="bd-wa-schedule"
            className={inputCls}
            value={scheduleId ?? ""}
            disabled={busy}
            onChange={(e) => {
              setScheduleId(Number(e.target.value));
              setPreview(null);
              setResult(null);
            }}
          >
            {approved.map((s) => (
              <option key={s.id} value={s.id}>
                From {s.effective_from} ({s.catalog_version})
              </option>
            ))}
          </select>
        </Field>
        <div className="flex items-end">
          <button type="button" className={btnSecondary} disabled={busy || scheduleId === null} onClick={loadPreview}>
            {preview ? "Refresh preview" : "Preview who moves"}
          </button>
        </div>
      </div>

      {preview ? (
        <>
          {preview.truncated ? (
            <Banner kind="warning">Showing the first {preview.limit.toLocaleString()} of {preview.total_active.toLocaleString()} active employees.</Banner>
          ) : null}
          <p className="mt-3 text-sm text-text-secondary">
            Ready to move: <strong>{preview.counts.APPLY ?? 0}</strong> · Not moved: <strong>{preview.counts.SKIP ?? 0}</strong> · Start date{" "}
            <strong>{preview.effective_from}</strong>
          </p>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full min-w-[60rem] text-left text-sm">
              <thead className="text-xs text-text-muted">
                <tr>
                  <th className="py-1.5 pr-2 font-medium">Move</th>
                  <th className="py-1.5 pr-2 font-medium">Employee</th>
                  <th className="py-1.5 pr-2 font-medium">Current grade</th>
                  <th className="py-1.5 pr-2 text-right font-medium">Current basic</th>
                  <th className="py-1.5 pr-2 font-medium">New grade</th>
                  <th className="py-1.5 pr-2 text-right font-medium">New basic</th>
                  <th className="py-1.5 pr-2 text-right font-medium">New gross</th>
                  <th className="py-1.5 font-medium">Note</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-subtle text-text-secondary">
                {preview.rows.map((r) => (
                  <tr key={r.employee_id}>
                    <td className="py-1.5 pr-2">
                      <input
                        type="checkbox"
                        aria-label={`Move ${r.employee_code}`}
                        checked={!!include[r.employee_id]}
                        disabled={busy || !grade[r.employee_id]}
                        onChange={(e) => setInclude((prev) => ({ ...prev, [r.employee_id]: e.target.checked }))}
                      />
                    </td>
                    <td className="py-1.5 pr-2 text-text-primary">
                      {r.employee_code} · {r.name}
                    </td>
                    <td className="py-1.5 pr-2">{r.current_grade ?? "None"}</td>
                    <td className="py-1.5 pr-2 text-right tabular-nums">{money(r.current_basic)}</td>
                    <td className="py-1.5 pr-2">
                      <select
                        aria-label={`New grade for ${r.employee_code}`}
                        className="rounded border border-border-strong px-2 py-1 text-sm"
                        value={grade[r.employee_id] ?? ""}
                        disabled={busy}
                        onChange={(e) => setGrade((prev) => ({ ...prev, [r.employee_id]: e.target.value }))}
                      >
                        <option value="">Choose</option>
                        {preview.grades.map((g) => (
                          <option key={g.id} value={g.id}>
                            {g.rate_code}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td className="py-1.5 pr-2 text-right tabular-nums">{r.new_basic ? money(r.new_basic) : "—"}</td>
                    <td className="py-1.5 pr-2 text-right tabular-nums">{r.new_gross ? money(r.new_gross) : "—"}</td>
                    <td className="py-1.5 text-xs">
                      {r.above_new_minimum ? <span className="mr-1 rounded bg-status-success-subtle px-1.5 py-0.5 text-status-success-foreground">Above new minimum</span> : null}
                      <span>{r.reason ?? ""}</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {confirmProblems.length > 0 ? (
            <div className="mt-3 rounded-lg border border-status-danger/20 bg-status-danger-subtle p-3 text-sm text-status-danger-foreground" role="alert">
              {confirmProblems.map((p) => (
                <p key={p}>{p}</p>
              ))}
            </div>
          ) : null}

          <div className="mt-3 flex flex-wrap items-center gap-3">
            <button type="button" className={btnPrimary} disabled={busy || chosen.length === 0} onClick={confirm}>
              Move {chosen.length} employee(s)
            </button>
            {result ? (
              <span className="text-sm text-text-secondary">
                Moved {result.applied.length}, already on this schedule or skipped {result.skipped.length}.
                {result.stale_payroll_runs > 0 ? ` ${result.stale_payroll_runs} draft payroll line(s) must be recalculated.` : ""}
              </span>
            ) : null}
          </div>
        </>
      ) : null}
    </Card>
  );
}

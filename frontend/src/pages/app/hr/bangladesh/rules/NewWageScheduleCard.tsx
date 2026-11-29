/**
 * Create / edit / approve a NEW effective-dated wage schedule from the circular (hr.payroll.manage to draft,
 * manager/admin to approve). Figures are typed by HR. Only the grade codes are copied from the approved schedule.
 */
import { useEffect, useMemo, useState } from "react";
import { hrBangladeshApi, type BdRuleSet } from "@/api/hrBangladesh";
import { Banner, Card, Field, Messages, btnPrimary, btnSecondary, inputCls } from "@/components/hr/bd/BdUi";
import { money, todayIso, useAction, useLoad } from "@/components/hr/bd/bdHooks";
import { draftRowsFrom, firstOfNextMonth, validateDraft, rowTotal, type DraftRow } from "./wageScheduleLogic";

const FIGURE_FIELDS = [
  { key: "basic", label: "Basic" },
  { key: "house_rent", label: "House rent" },
  { key: "medical", label: "Medical" },
  { key: "transport", label: "Transport" },
  { key: "food", label: "Food" },
] as const;

export function NewWageScheduleCard() {
  const sets = useLoad(() => hrBangladeshApi.bdRuleSets(), []);
  const approved = useMemo(
    () => (sets.data ?? []).filter((s) => s.status === "APPROVED").sort((a, b) => b.effective_from.localeCompare(a.effective_from)),
    [sets.data],
  );
  const latest = approved[0];
  const drafts = useMemo(() => (sets.data ?? []).filter((s) => s.status === "DRAFT"), [sets.data]);
  const source = useLoad(async () => (latest ? (await hrBangladeshApi.bdRuleSet(latest.id)).rates ?? [] : []), [latest?.id]);
  const sourceCodes = useMemo(() => (source.data ?? []).map((r) => r.rate_code).sort(), [source.data]);

  const [editingId, setEditingId] = useState<number | null>(null);
  const [effectiveFrom, setEffectiveFrom] = useState(() => firstOfNextMonth(todayIso()));
  const [circular, setCircular] = useState("");
  const [rows, setRows] = useState<DraftRow[]>([]);
  const [problems, setProblems] = useState<string[]>([]);
  const { busy, error, notice, run } = useAction();

  // A new form starts from the approved grades (codes and figures as the starting point only; HR overwrites them).
  useEffect(() => {
    if (editingId === null && source.data && source.data.length > 0) setRows(draftRowsFrom(source.data));
  }, [source.data, editingId]);

  const startNew = () => {
    setEditingId(null);
    setEffectiveFrom(firstOfNextMonth(todayIso()));
    setCircular("");
    setProblems([]);
    if (source.data) setRows(draftRowsFrom(source.data));
  };

  const editDraft = (draft: BdRuleSet) =>
    void run(async () => {
      const full = await hrBangladeshApi.bdRuleSet(draft.id);
      setEditingId(draft.id);
      setEffectiveFrom(draft.effective_from);
      setCircular(String(full.source_refs?.circular_reference ?? ""));
      setRows(draftRowsFrom(full.rates ?? []));
      setProblems([]);
    });

  const setFigure = (index: number, key: keyof DraftRow, value: string) =>
    setRows((prev) => prev.map((r, i) => (i === index ? { ...r, [key]: value } : r)));

  const save = () => {
    const found = validateDraft(rows, sourceCodes, effectiveFrom, circular);
    setProblems(found);
    if (found.length) return;
    const payloadRows = rows.map((r) => ({
      rate_code: r.rate_code,
      basic: r.basic,
      house_rent: r.house_rent,
      medical: r.medical,
      transport: r.transport,
      food: r.food,
      gross: r.gross,
    }));
    void run(async () => {
      if (editingId !== null) {
        await hrBangladeshApi.bdUpdateWageScheduleDraft(editingId, { circular_reference: circular.trim(), rates: payloadRows });
      } else {
        const created = await hrBangladeshApi.bdCreateWageSchedule({
          effective_from: effectiveFrom,
          circular_reference: circular.trim(),
          rates: payloadRows,
        });
        setEditingId(created.id);
      }
      await sets.reload();
    }, "Draft saved. Approve it once the circular is confirmed.");
  };

  const approve = (draft: BdRuleSet) => {
    if (!window.confirm(`Approve the schedule from ${draft.effective_from}? The schedule before it ends the day before.`)) return;
    void run(async () => {
      await hrBangladeshApi.bdApproveRuleSet(draft.id);
      if (editingId === draft.id) setEditingId(null);
      await sets.reload();
      await source.reload();
    }, "Schedule approved. The old grades stay in force until the effective date.");
  };

  const readOnly = busy;

  return (
    <Card
      title="New wage schedule (from the circular)"
      description="Type the figures printed in the circular or gazette. Nothing is pre-filled from outside sources. Old grades stay in force until the effective date, and the schedule applies only after approval."
    >
      <Messages error={error || sets.error || source.error} notice={notice} />
      {!latest ? <Banner kind="warning">Approve the official schedule first. The new version is copied from it.</Banner> : null}
      {editingId !== null ? (
        <Banner kind="info">Editing draft #{editingId}. Save changes or start a new schedule.</Banner>
      ) : null}

      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Effective from (1st of a month)" htmlFor="bd-ws-from">
          <input
            id="bd-ws-from"
            type="date"
            className={inputCls}
            value={effectiveFrom}
            disabled={readOnly}
            onChange={(e) => setEffectiveFrom(e.target.value)}
          />
        </Field>
        <Field label="Circular or gazette reference" htmlFor="bd-ws-circular">
          <input
            id="bd-ws-circular"
            type="text"
            className={inputCls}
            maxLength={200}
            placeholder="e.g. Ministry circular number and date"
            value={circular}
            disabled={readOnly}
            onChange={(e) => setCircular(e.target.value)}
          />
        </Field>
      </div>

      {rows.length > 0 ? (
        <div className="mt-3 overflow-x-auto">
          <table className="w-full min-w-[56rem] text-left text-sm">
            <thead className="text-xs text-text-muted">
              <tr>
                <th className="py-1.5 pr-2 font-medium">Grade</th>
                {FIGURE_FIELDS.map((f) => (
                  <th key={f.key} className="py-1.5 pr-2 font-medium">
                    {f.label}
                  </th>
                ))}
                <th className="py-1.5 pr-2 font-medium">Gross (circular)</th>
                <th className="py-1.5 font-medium">Adds up to</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border-subtle">
              {rows.map((r, i) => {
                const total = rowTotal(r);
                const gross = Number(r.gross);
                const ok = total !== null && Number.isFinite(gross) && Math.abs(total - gross) < 0.005;
                return (
                  <tr key={r.rate_code}>
                    <td className="py-1.5 pr-2 font-semibold text-text-primary">{r.rate_code}</td>
                    {FIGURE_FIELDS.map((f) => (
                      <td key={f.key} className="py-1.5 pr-2">
                        <input
                          aria-label={`${r.rate_code} ${f.label}`}
                          className={inputCls}
                          inputMode="decimal"
                          value={r[f.key]}
                          disabled={readOnly}
                          onChange={(e) => setFigure(i, f.key, e.target.value)}
                        />
                      </td>
                    ))}
                    <td className="py-1.5 pr-2">
                      <input
                        aria-label={`${r.rate_code} Gross`}
                        className={inputCls}
                        inputMode="decimal"
                        value={r.gross}
                        disabled={readOnly}
                        onChange={(e) => setFigure(i, "gross", e.target.value)}
                      />
                    </td>
                    <td className={`py-1.5 text-xs ${ok ? "text-status-success-foreground" : "text-status-danger-foreground"}`}>
                      {total === null ? "Enter every figure" : ok ? money(total) : `${money(total)} (does not match gross)`}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : null}

      {problems.length > 0 ? (
        <div className="mt-3 rounded-lg border border-status-danger/20 bg-status-danger-subtle p-3 text-sm text-status-danger-foreground" role="alert">
          <p className="font-medium">Fix these before saving:</p>
          <ul className="mt-1 list-disc pl-5">
            {problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </div>
      ) : null}

      <div className="mt-3 flex flex-wrap gap-2">
        <button type="button" className={btnPrimary} disabled={readOnly || rows.length === 0} onClick={save}>
          {editingId !== null ? "Save draft changes" : "Save as draft"}
        </button>
        <button type="button" className={btnSecondary} disabled={readOnly || !source.data} onClick={startNew}>
          Start a new schedule from the approved one
        </button>
      </div>

      <div className="mt-5">
        <h3 className="text-sm font-semibold text-text-primary">Drafts waiting for approval</h3>
        {drafts.length === 0 ? (
          <p className="mt-1 text-sm text-text-muted">No drafts.</p>
        ) : (
          <ul className="mt-2 divide-y divide-border-subtle">
            {drafts.map((d) => (
              <li key={d.id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
                <span className="text-text-secondary">
                  Starts {d.effective_from} · {String(d.source_refs?.circular_reference ?? "no circular reference")}
                </span>
                <span className="flex gap-2">
                  <button type="button" className={btnSecondary} disabled={readOnly} onClick={() => editDraft(d)}>
                    Edit
                  </button>
                  <button type="button" className={btnPrimary} disabled={readOnly} onClick={() => approve(d)}>
                    Approve
                  </button>
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}

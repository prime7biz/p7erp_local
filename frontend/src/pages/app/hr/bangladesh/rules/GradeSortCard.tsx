/** Step 0: set current Gazette wage grades for existing workers. Suggestions come from job titles; HR confirms each row. */
import { useRef, useState } from "react";
import { hrBangladeshApi, type GradeSortAction, type GradeSortItemInput, type GradeSortPreview, type GradeSortRow } from "@/api/hrBangladesh";
import { KitTable } from "@/components/hr/bd/BdKitTable";
import { Badge, Banner, Card, Messages, btnPrimary, btnSecondary } from "@/components/hr/bd/BdUi";
import { money, useAction, useLoad } from "@/components/hr/bd/bdHooks";

const KEEP = "KEEP";
const MGMT = "MANAGEMENT_EXEMPT";
const SKIP = "SKIP";

/** Choice values are strings so one native select can hold grades and special actions. */
function defaultChoice(row: GradeSortRow): string {
  if (row.suggested_action === "HAS_GRADE") return KEEP;
  if (row.suggested_action === "MANAGEMENT_EXEMPT") return MGMT;
  if (row.suggested_action === "GRADE" && row.suggested_wage_rate_id) return `GRADE:${row.suggested_wage_rate_id}`;
  return SKIP;
}

function newRequestId(): string {
  return `gs-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

const TONE: Record<GradeSortAction, "green" | "amber" | "gray" | "blue"> = {
  HAS_GRADE: "green",
  GRADE: "blue",
  MANAGEMENT_EXEMPT: "gray",
  SKIP: "amber",
};
const LABEL: Record<GradeSortAction, string> = {
  HAS_GRADE: "Grade set",
  GRADE: "Suggested grade",
  MANAGEMENT_EXEMPT: "Management (exempt)",
  SKIP: "HR to choose",
};

export function GradeSortCard() {
  const preview = useLoad(() => hrBangladeshApi.bdGradeSortPreview(2000), []);
  const { busy, error, notice, run, setNotice } = useAction();
  const [overrides, setOverrides] = useState<Record<number, string>>({});
  const [onlyNeedsAction, setOnlyNeedsAction] = useState(true);
  const requestId = useRef<string>(newRequestId());

  const data: GradeSortPreview | null = preview.data;
  const choiceOf = (row: GradeSortRow) => overrides[row.employee_id] ?? defaultChoice(row);

  const rows = (data?.rows ?? []).filter((r) => !onlyNeedsAction || r.suggested_action !== "HAS_GRADE");

  const pending: GradeSortItemInput[] = [];
  for (const row of data?.rows ?? []) {
    if (row.suggested_action === "HAS_GRADE") continue;
    const choice = choiceOf(row);
    if (choice === MGMT) pending.push({ employee_id: row.employee_id, action: "MANAGEMENT_EXEMPT" });
    else if (choice.startsWith("GRADE:")) pending.push({ employee_id: row.employee_id, action: "GRADE", wage_rate_id: Number(choice.slice(6)) });
  }

  const optionsFor = (row: GradeSortRow) => {
    const opts: { value: string; label: string }[] = [];
    if (row.suggested_action === "HAS_GRADE") opts.push({ value: KEEP, label: `Keep ${row.current_grade ?? "current grade"}` });
    for (const g of data?.grades ?? []) {
      opts.push({ value: `GRADE:${g.id}`, label: `${g.rate_code} (gross ${money(g.gross)})` });
    }
    opts.push({ value: MGMT, label: "Management (exempt, no grade)" });
    opts.push({ value: SKIP, label: "Leave for later" });
    return opts;
  };

  const save = () =>
    void run(async () => {
      const result = await hrBangladeshApi.bdGradeSortApply({ request_id: requestId.current, items: pending });
      setNotice(
        `Saved: ${result.assigned.length} grade(s) assigned, ${result.management_exempt.length} set as management, ${result.skipped.length} already set (skipped).`,
      );
      setOverrides({});
      requestId.current = newRequestId();
      await preview.reload();
    });

  return (
    <Card
      title="Set current grades for workers"
      description="Suggested from each job title. Review each row, then save. Rows that already have a grade are not changed."
      actions={
        <>
          <label className="flex items-center gap-2 text-sm text-text-secondary">
            <input type="checkbox" checked={onlyNeedsAction} onChange={(e) => setOnlyNeedsAction(e.target.checked)} /> Only rows needing action
          </label>
          <button type="button" className={btnSecondary} onClick={() => void preview.reload()} disabled={busy}>
            Refresh
          </button>
        </>
      }
    >
      <Messages error={error || preview.error} notice={notice} />
      {data?.truncated ? (
        <Banner kind="warning">
          Only {data.rows.length} of {data.total_active} active employees are shown. Save these first, then refresh.
        </Banner>
      ) : null}
      {data && data.rule_set_id === null ? (
        <Banner kind="warning">Approve a Bangladesh rule set first; grades come from the approved Gazette schedule.</Banner>
      ) : null}
      {data ? (
        <div className="flex flex-wrap gap-2 text-sm">
          <Badge tone="green">Grade set: {data.counts.HAS_GRADE ?? 0}</Badge>
          <Badge tone="blue">Suggested: {data.counts.GRADE ?? 0}</Badge>
          <Badge tone="gray">Management: {data.counts.MANAGEMENT_EXEMPT ?? 0}</Badge>
          <Badge tone="amber">HR to choose: {data.counts.SKIP ?? 0}</Badge>
          <span className="self-center text-text-muted">Changes to save: {pending.length}</span>
        </div>
      ) : null}
      <KitTable<GradeSortRow>
        rows={rows}
        rowKey={(r) => String(r.employee_id)}
        loading={preview.loading}
        empty="No workers need a grade."
        searchPlaceholder="Search name, code, title or grade…"
        defaultPageSize={50}
        columns={[
          { header: "Employee", cell: (r) => `${r.employee_code} - ${r.name}`, value: (r) => `${r.employee_code} ${r.name}` },
          { header: "Job title", cell: (r) => r.designation ?? "-", value: (r) => r.designation ?? "", hideOnMobile: true },
          {
            header: "Current grade",
            cell: (r) => (
              <span>
                {r.current_grade ?? "-"}
                {r.grade_structure_mismatch ? <Badge tone="red">Structure {r.structure_code} differs</Badge> : null}
              </span>
            ),
            value: (r) => r.current_grade ?? "",
          },
          {
            header: "Status",
            cell: (r) => <Badge tone={TONE[r.suggested_action]}>{LABEL[r.suggested_action]}</Badge>,
            value: (r) => LABEL[r.suggested_action],
          },
          {
            header: "Grade to save",
            cell: (r) =>
              r.suggested_action === "HAS_GRADE" ? (
                <span className="text-text-muted">{r.current_grade}</span>
              ) : (
                <select
                  aria-label={`Grade for ${r.employee_code}`}
                  className="rounded border border-border-strong px-2 py-1 text-sm"
                  value={choiceOf(r)}
                  onChange={(e) => setOverrides((prev) => ({ ...prev, [r.employee_id]: e.target.value }))}
                >
                  {optionsFor(r).map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </select>
              ),
            value: (r) => choiceOf(r),
          },
          { header: "Reason", cell: (r) => <span className="text-xs text-text-muted">{r.reason}</span>, value: (r) => r.reason, hideOnMobile: true },
          { header: "Start date", cell: (r) => r.start_date ?? "-", value: (r) => r.start_date ?? "", hideOnMobile: true },
        ]}
      />
      <div className="flex justify-end">
        <button type="button" className={btnPrimary} disabled={busy || pending.length === 0} onClick={save}>
          Save {pending.length} grade choice(s)
        </button>
      </div>
    </Card>
  );
}

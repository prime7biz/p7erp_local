import { useEffect, useState } from "react";
import { api, type HrSalaryCostBucket, type HrSalaryCostData } from "@/api/client";
import { formatSalaryMoney } from "@/components/hr/salaryCostFormat";
import { logApiError } from "@/utils/logApiError";

function BucketTable({ title, rows }: { title: string; rows: HrSalaryCostBucket[] }) {
  if (rows.length === 0) return null;
  return (
    <div className="min-w-0">
      <p className="text-xs font-semibold uppercase tracking-wide text-text-muted">{title}</p>
      <div className="mt-2 overflow-x-auto">
        <table className="w-full min-w-[32rem] text-left text-sm">
          <thead className="text-xs text-text-muted">
            <tr>
              <th className="py-1.5 pr-3 font-medium">Name</th>
              <th className="py-1.5 pr-3 text-right font-medium">Heads</th>
              <th className="py-1.5 pr-3 text-right font-medium">Monthly salary</th>
              <th className="py-1.5 pr-3 text-right font-medium">Accrued to date</th>
              <th className="py-1.5 pr-3 text-right font-medium">Overtime to date</th>
              <th className="py-1.5 text-right font-medium">Allowances to date</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border-subtle text-text-secondary">
            {rows.map((r) => (
              <tr key={r.name}>
                <td className="py-1.5 pr-3 text-text-primary">{r.name}</td>
                <td className="py-1.5 pr-3 text-right tabular-nums">{r.headcount.toLocaleString()}</td>
                <td className="py-1.5 pr-3 text-right tabular-nums">{formatSalaryMoney(r.monthly_salary)}</td>
                <td className="py-1.5 pr-3 text-right tabular-nums">{formatSalaryMoney(r.accrued_salary)}</td>
                <td className="py-1.5 pr-3 text-right tabular-nums">{formatSalaryMoney(r.overtime_to_date)}</td>
                <td className="py-1.5 text-right tabular-nums">{formatSalaryMoney(r.allowances_to_date)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

/**
 * Salary bill banner for the HR dashboard. Read-only: the monthly bill of active staff and what has
 * accrued up to today. Renders nothing when the user cannot see payroll money (server returns allowed=false).
 */
export function SalaryCostBanner() {
  const [data, setData] = useState<HrSalaryCostData | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const d = await api.getHrSalaryCost();
        if (!cancelled) setData(d);
      } catch (e) {
        logApiError("hr salary cost", e);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  if (loading) {
    return <div className="h-28 animate-pulse rounded-lg border border-border bg-surface-subtle" aria-label="Loading salary cost" />;
  }
  if (!data || !data.allowed || !data.totals) return null;

  const t = data.totals;
  const otAndAllowances = formatSalaryMoney(t.overtime_and_allowances_to_date);

  return (
    <section className="rounded-lg border border-border bg-surface-raised p-4" aria-label="Salary cost">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-sm font-semibold text-text-primary">Salary cost</h2>
        <span className="text-xs text-text-muted">
          Up to {data.as_of} (day {data.days_elapsed} of {data.days_in_month})
        </span>
      </div>
      {data.narration?.summary ? (
        <div className="mt-2 rounded border border-border-subtle bg-surface-subtle px-3 py-2 text-xs text-text-secondary">
          <p>{data.narration.summary}</p>
          {data.narration.findings && data.narration.findings.length > 0 ? (
            <ul className="mt-1 list-disc space-y-0.5 pl-4">
              {data.narration.findings.map((f) => (
                <li key={f}>{f}</li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}

      <div className="mt-3 grid grid-cols-1 gap-4 md:grid-cols-4">
        <div className="md:col-span-1">
          <p className="text-xs font-medium text-text-muted">Monthly salary bill</p>
          <p className="mt-1 text-3xl font-bold tabular-nums text-text-primary" data-testid="salary-monthly-bill">
            {formatSalaryMoney(t.monthly_salary_bill)}
          </p>
          <p className="mt-1 text-xs text-text-muted">{(data.headcount_costed ?? 0).toLocaleString()} active employees costed</p>
        </div>
        <div>
          <p className="text-xs font-medium text-text-muted">Accrued salary to date</p>
          <p className="mt-1 text-2xl font-semibold tabular-nums text-text-primary" data-testid="salary-accrued">
            {formatSalaryMoney(t.accrued_salary_to_date)}
          </p>
          <p className="mt-1 text-xs text-text-muted">Pro-rated by days employed</p>
        </div>
        <div>
          <p className="text-xs font-medium text-text-muted">Overtime + allowances to date</p>
          <p className="mt-1 text-2xl font-semibold tabular-nums text-text-primary" data-testid="salary-ot-allowances">
            {otAndAllowances}
          </p>
          <p className="mt-1 text-xs text-text-muted">
            OT {formatSalaryMoney(t.overtime_to_date)} · Allowances {formatSalaryMoney(t.allowances_to_date)}
          </p>
        </div>
        <div>
          <p className="text-xs font-medium text-text-muted">Needs attention</p>
          <p className="mt-1 text-sm text-text-secondary">
            {(data.headcount_without_salary ?? 0) > 0
              ? `${data.headcount_without_salary} active employee(s) have no salary structure, so they are not costed.`
              : "Every active employee has a salary structure."}
          </p>
          {data.truncated && <p className="mt-1 text-xs text-status-warning-foreground">Showing the first 2,000 employees only.</p>}
        </div>
      </div>

      {data.by_department && data.by_department.length > 0 && (
        <details className="mt-4 rounded-lg border border-border-subtle p-3">
          <summary className="cursor-pointer text-sm font-medium text-text-secondary">Breakdown by department and grade</summary>
          <div className="mt-3 grid grid-cols-1 gap-6 xl:grid-cols-2">
            <BucketTable title="By department" rows={data.by_department} />
            <BucketTable title="By grade" rows={data.by_grade ?? []} />
          </div>
          {data.basis && <p className="mt-3 text-xs text-text-muted">{data.basis}</p>}
        </details>
      )}
    </section>
  );
}

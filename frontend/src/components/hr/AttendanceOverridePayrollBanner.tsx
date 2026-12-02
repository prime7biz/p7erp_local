import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, type HrPayrollPeriodResponse } from "@/api/client";
import type { HrAttendanceOverrideSheet } from "@/api/hrAttendanceOverride";
import { useAuth } from "@/context/AuthContext";
import { logApiError } from "@/utils/logApiError";

function periodOverrideActive(period: HrPayrollPeriodResponse): boolean {
  return period.attendance_override_active === true;
}

function sheetsFromPeriods(periods: HrPayrollPeriodResponse[]): HrAttendanceOverrideSheet[] {
  return periods
    .filter(periodOverrideActive)
    .map((p) => ({
      id: p.attendance_override_sheet_id ?? 0,
      period_id: p.id,
      period_code: p.period_code,
      status: "ACTIVE",
      reason: null,
      return_reason: null,
      working_days_count: "0",
      class1_approval_status: p.attendance_override_class1_status ?? null,
      effective_for_payroll: true,
      entered_by: null,
      entered_at: null,
      checked_by: null,
      checked_at: null,
      recommended_by: null,
      recommended_at: null,
      activated_at: null,
      deactivated_by: null,
      deactivated_at: null,
      locked_at: null,
      class1_approved_by: null,
      class1_approved_at: null,
      class1_rejection_reason: null,
      created_at: null,
      updated_at: null,
    }));
}

/**
 * Warns payroll users when a month-end attendance override is active for payroll.
 */
export function AttendanceOverridePayrollBanner({
  periods,
}: {
  /** Period rows already on the page (may include override flags when the API sends them). */
  periods?: HrPayrollPeriodResponse[];
}) {
  const { me } = useAuth();
  const flagOn = me?.feature_flags?.hr_month_end_attendance_override_v1 === true;
  const [fetched, setFetched] = useState<HrAttendanceOverrideSheet[]>([]);

  const fromPeriods = useMemo(() => (periods ? sheetsFromPeriods(periods) : []), [periods]);

  useEffect(() => {
    if (!flagOn || fromPeriods.length > 0) return;
    let cancelled = false;
    api
      .listHrAttendanceOverrides({ limit: 50 })
      .then((list) => {
        if (!cancelled) {
          setFetched(list.items.filter((s) => s.effective_for_payroll));
        }
      })
      .catch((e) => logApiError("AttendanceOverridePayrollBanner.load", e));
    return () => {
      cancelled = true;
    };
  }, [flagOn, fromPeriods.length]);

  if (!flagOn) return null;

  const active = fromPeriods.length > 0 ? fromPeriods : fetched;
  if (active.length === 0) return null;

  return (
    <div
      className="rounded-xl border border-status-warning/40 bg-status-warning-subtle px-4 py-3 text-sm text-text-primary"
      role="status"
    >
      <p className="font-semibold text-status-warning-foreground">Month-end attendance override is active for payroll</p>
      <p className="mt-1 text-text-secondary">
        Absent days and overtime on the override sheet replace normal attendance for affected employees in this period.
        Review the sheet before you finalize payroll.
      </p>
      <ul className="mt-2 list-inside list-disc text-text-secondary">
        {active.map((s) => (
          <li key={`${s.period_id}-${s.id}`}>
            <Link
              to={`/app/hr/attendance?tab=month-end-override&period_id=${s.period_id}`}
              className="font-medium text-brand-primary hover:underline"
            >
              {s.period_code ?? `Period #${s.period_id}`}
            </Link>
            {s.class1_approval_status === "PENDING_CLASS1" ? (
              <span className="ml-2 rounded bg-amber-100 px-1.5 py-0.5 text-xs font-medium text-amber-900">
                Pending Class 1
              </span>
            ) : null}
          </li>
        ))}
      </ul>
    </div>
  );
}
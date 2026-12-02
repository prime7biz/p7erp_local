/**
 * Month-end attendance override: replace absent days and OT for payroll when normal attendance failed.
 */
import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import {
  api,
  type HrAttendanceOverrideDetail,
  type HrAttendanceOverrideLine,
  type HrAttendanceOverrideSheet,
  type HrPayrollPeriodResponse,
} from "@/api/client";
import { LocalSearchSelect } from "@/components/app/LocalSearchSelect";
import { HrPageHeader } from "@/components/hr/HrPageHeader";
import { HrStatusBadge } from "@/components/hr/HrStatusBadge";
import { HrDataTable, type HrTableColumn } from "@/components/hr/kit/HrDataTable";
import { HrFormDrawer } from "@/components/hr/kit/HrFormDrawer";
import { useAuth } from "@/context/AuthContext";
import { canExportHrData } from "@/lib/roles";
import { logApiError } from "@/utils/logApiError";
import {
  monthEndOverrideActionNeedsReason,
  monthEndOverrideLineEditable,
  visibleMonthEndOverrideSheetActions,
  type MonthEndOverrideSheetAction,
} from "./monthEndOverrideActions";

const PREFIX = "/app/hr";

const ACTION_LABEL: Record<MonthEndOverrideSheetAction, string> = {
  submit: "Submit for verification",
  check: "Verify (check)",
  return: "Return",
  recommend: "Recommend & activate",
  class1_approve: "Class 1 approve",
  class1_reject: "Class 1 reject",
  activate: "Activate (legacy)",
  deactivate: "Deactivate",
  refresh: "Refresh employees",
};

export function HrMonthEndOverridePage() {
  const { me } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();
  const flagOn = me?.feature_flags?.hr_month_end_attendance_override_v1 === true;
  const authorityOn =
    me?.authority_classes_enabled === true || me?.feature_flags?.user_authority_classes_v1 === true;

  const [periods, setPeriods] = useState<HrPayrollPeriodResponse[]>([]);
  const [periodId, setPeriodId] = useState<number | "">("");
  const [sheet, setSheet] = useState<HrAttendanceOverrideSheet | null>(null);
  const [detail, setDetail] = useState<HrAttendanceOverrideDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [departmentId, setDepartmentId] = useState<number | "">("");
  const [departments, setDepartments] = useState<{ id: number; name: string }[]>([]);

  const [reasonOpen, setReasonOpen] = useState<MonthEndOverrideSheetAction | null>(null);
  const [reasonText, setReasonText] = useState("");

  const [editLine, setEditLine] = useState<HrAttendanceOverrideLine | null>(null);
  const [editAbsent, setEditAbsent] = useState("");
  const [editOt, setEditOt] = useState("");
  const [editRemarks, setEditRemarks] = useState("");
  const [lineSaving, setLineSaving] = useState(false);

  const queryPeriod = searchParams.get("period_id");

  const loadPeriods = useCallback(async () => {
    try {
      const p = await api.listHrPayrollPeriods();
      setPeriods(p);
    } catch (e) {
      logApiError("HrMonthEndOverridePage.periods", e);
      setError(e instanceof Error ? e.message : "Failed to load payroll periods");
    }
  }, []);

  const loadDepartments = useCallback(async () => {
    try {
      const rows = await api.listHrDepartments({ active_only: true, limit: 500, offset: 0 });
      setDepartments(rows.map((d) => ({ id: d.id, name: d.name ?? d.code ?? String(d.id) })));
    } catch (e) {
      logApiError("HrMonthEndOverridePage.departments", e);
    }
  }, []);

  const loadDetail = useCallback(
    async (sheetId: number) => {
      setLoading(true);
      setError("");
      try {
        const d = await api.getHrAttendanceOverride(sheetId, {
          department_id: departmentId === "" ? undefined : departmentId,
          limit: 500,
          offset: 0,
        });
        setDetail(d);
        setSheet(d);
      } catch (e) {
        logApiError("HrMonthEndOverridePage.detail", e);
        setError(e instanceof Error ? e.message : "Failed to load override sheet");
        setDetail(null);
      } finally {
        setLoading(false);
      }
    },
    [departmentId],
  );

  const resolveSheetForPeriod = useCallback(
    async (pid: number) => {
      setLoading(true);
      setError("");
      setSheet(null);
      setDetail(null);
      try {
        const list = await api.listHrAttendanceOverrides({ period_id: pid, limit: 1 });
        const first = list.items[0];
        if (!first) {
          setSheet(null);
          setDetail(null);
          return;
        }
        setSheet(first);
        await loadDetail(first.id);
      } catch (e) {
        logApiError("HrMonthEndOverridePage.resolve", e);
        setError(e instanceof Error ? e.message : "Could not load sheet for this period");
      } finally {
        setLoading(false);
      }
    },
    [loadDetail],
  );

  useEffect(() => {
    if (!flagOn) return;
    void loadPeriods();
    void loadDepartments();
  }, [flagOn, loadPeriods, loadDepartments]);

  useEffect(() => {
    if (!flagOn || periods.length === 0) return;
    const fromQuery = queryPeriod ? Number(queryPeriod) : NaN;
    if (Number.isFinite(fromQuery) && fromQuery > 0) {
      setPeriodId(fromQuery);
      return;
    }
    if (periodId === "") {
      const open = periods.find((p) => !p.is_locked) ?? periods[0];
      if (open) setPeriodId(open.id);
    }
  }, [flagOn, periods, queryPeriod, periodId]);

  useEffect(() => {
    if (!flagOn || periodId === "") return;
    void resolveSheetForPeriod(periodId);
  }, [flagOn, periodId, resolveSheetForPeriod]);

  useEffect(() => {
    if (sheet?.id) void loadDetail(sheet.id);
  }, [departmentId, sheet?.id, loadDetail]);

  const periodOptions = useMemo(
    () =>
      periods.map((p) => ({
        value: p.id,
        label: `${p.period_code} (${p.start_date} → ${p.end_date})${p.is_locked ? " · locked" : ""}`,
      })),
    [periods],
  );

  const departmentOptions = useMemo(
    () => [{ value: "", label: "All departments" }, ...departments.map((d) => ({ value: d.id, label: d.name }))],
    [departments],
  );

  const sheetActions = useMemo(() => {
    if (!sheet) return [];
    return visibleMonthEndOverrideSheetActions(
      sheet,
      authorityOn,
      me?.authority_class,
      Boolean(me?.is_tenant_super_admin),
    );
  }, [sheet, authorityOn, me?.authority_class, me?.is_tenant_super_admin]);

  const linesEditable = sheet ? monthEndOverrideLineEditable(sheet.status, authorityOn) : false;

  const onPeriodChange = (next: number | "") => {
    setPeriodId(next);
    setSearchParams(next === "" ? {} : { tab: "month-end-override", period_id: String(next) });
    if (next !== "") void resolveSheetForPeriod(next);
  };

  const generateSheet = async () => {
    if (periodId === "") {
      setError("Pick a payroll period first.");
      return;
    }
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const created = await api.createHrAttendanceOverride({ period_id: periodId });
      setSheet(created);
      setNotice("Override sheet ready. Adjust absent days and OT per employee, then submit or activate.");
      await loadDetail(created.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not create override sheet");
    } finally {
      setBusy(false);
    }
  };

  const runSheetAction = async (action: MonthEndOverrideSheetAction, reason?: string) => {
    if (!sheet) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      switch (action) {
        case "submit":
          await api.submitHrAttendanceOverride(sheet.id, { reason: reason! });
          break;
        case "check":
          await api.checkHrAttendanceOverride(sheet.id);
          break;
        case "recommend":
          await api.recommendHrAttendanceOverride(sheet.id);
          break;
        case "return":
          await api.returnHrAttendanceOverride(sheet.id, { reason: reason! });
          break;
        case "class1_approve":
          await api.class1ApproveHrAttendanceOverride(sheet.id);
          break;
        case "class1_reject":
          await api.class1RejectHrAttendanceOverride(sheet.id, { reason: reason! });
          break;
        case "activate":
          await api.legacyActivateHrAttendanceOverride(sheet.id, { reason: reason! });
          break;
        case "deactivate":
          await api.deactivateHrAttendanceOverride(sheet.id, { reason: reason! });
          break;
        case "refresh": {
          const r = await api.refreshHrAttendanceOverrideEmployees(sheet.id);
          setNotice(`Added ${r.added} employee row(s).`);
          break;
        }
        default:
          break;
      }
      if (action !== "refresh") {
        setNotice(`${ACTION_LABEL[action]} completed.`);
      }
      setReasonOpen(null);
      setReasonText("");
      await resolveSheetForPeriod(sheet.period_id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Action failed");
    } finally {
      setBusy(false);
    }
  };

  const onActionClick = (action: MonthEndOverrideSheetAction) => {
    if (monthEndOverrideActionNeedsReason(action)) {
      setReasonOpen(action);
      setReasonText("");
      return;
    }
    void runSheetAction(action);
  };

  const confirmReason = (e: FormEvent) => {
    e.preventDefault();
    if (!reasonOpen) return;
    if (reasonText.trim().length < 3) {
      setError("Reason must be at least 3 characters.");
      return;
    }
    void runSheetAction(reasonOpen, reasonText.trim());
  };

  const openEditLine = (line: HrAttendanceOverrideLine) => {
    setEditLine(line);
    setEditAbsent(line.absent_days);
    setEditOt(line.ot_hours);
    setEditRemarks(line.remarks ?? "");
  };

  const saveLine = async (e: FormEvent) => {
    e.preventDefault();
    if (!sheet || !editLine) return;
    setLineSaving(true);
    setError("");
    try {
      await api.patchHrAttendanceOverrideLine(sheet.id, editLine.employee_id, {
        absent_days: editAbsent.trim() === "" ? null : editAbsent.trim(),
        ot_hours: editOt.trim() === "" ? null : editOt.trim(),
        remarks: editRemarks.trim() === "" ? null : editRemarks.trim(),
      });
      setEditLine(null);
      await loadDetail(sheet.id);
      setNotice("Line updated.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save line");
    } finally {
      setLineSaving(false);
    }
  };

  const columns: HrTableColumn<HrAttendanceOverrideLine>[] = [
    {
      key: "emp",
      header: "Employee",
      render: (r) => (
        <div>
          <span className="font-medium text-text-primary">{r.employee_name ?? `#${r.employee_id}`}</span>
          <span className="block text-xs text-text-muted">{r.employee_code ?? ""}</span>
        </div>
      ),
      value: (r) => `${r.employee_name ?? ""} ${r.employee_code ?? ""}`,
    },
    {
      key: "wd",
      header: "Working days",
      align: "right",
      hideOnMobile: true,
      render: (r) => r.working_days_in_window,
      value: (r) => Number(r.working_days_in_window),
    },
    {
      key: "absent",
      header: "Absent days",
      align: "right",
      render: (r) => <span className="tabular-nums font-medium">{r.absent_days}</span>,
      value: (r) => Number(r.absent_days),
    },
    {
      key: "ot",
      header: "OT hours",
      align: "right",
      render: (r) => <span className="tabular-nums">{r.ot_hours}</span>,
      value: (r) => Number(r.ot_hours),
    },
    {
      key: "remarks",
      header: "Remarks",
      hideOnMobile: true,
      render: (r) => r.remarks ?? "—",
      value: (r) => r.remarks ?? "",
    },
  ];

  if (!flagOn) {
    return (
      <div className="rounded-xl border border-border bg-surface-raised p-6 text-sm text-text-secondary">
        <p className="font-semibold text-text-primary">Month-end attendance override is off</p>
        <p className="mt-2">
          Turn on <strong>Month-end attendance override</strong> under Settings → Configuration (More → HR payroll), then
          reload this page.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <HrPageHeader
        title="Month-end attendance override"
        description="When machines or data failed, set absent days and approved OT per employee for one payroll period. Payroll uses this sheet while it is active."
        breadcrumbs={[{ label: "HR", href: PREFIX }, { label: "Attendance" }, { label: "Month-end override" }]}
      />

      <div className="grid gap-3 rounded-xl border border-border bg-surface-raised p-4 sm:grid-cols-2 lg:grid-cols-3">
        <div>
          <label className="mb-1 block text-xs font-medium text-text-secondary">Payroll period</label>
          <LocalSearchSelect
            value={periodId}
            onChange={(v) => onPeriodChange(v === "" ? "" : Number(v))}
            options={periodOptions}
            placeholder="Select period…"
            aria-label="Payroll period"
          />
        </div>
        <div>
          <label className="mb-1 block text-xs font-medium text-text-secondary">Department filter</label>
          <LocalSearchSelect
            value={departmentId}
            onChange={(v) => setDepartmentId(v === "" ? "" : Number(v))}
            options={departmentOptions}
            allowClear
            aria-label="Department"
          />
        </div>
        <div className="flex flex-wrap items-end gap-2">
          <button
            type="button"
            className="min-h-11 rounded-lg border border-brand-primary bg-brand-primary px-4 text-sm font-semibold text-white hover:bg-brand-primary/90 disabled:opacity-50"
            disabled={busy || periodId === ""}
            onClick={() => void generateSheet()}
          >
            {busy ? "Working…" : sheet ? "Open / refresh sheet" : "Generate sheet"}
          </button>
        </div>
      </div>

      {error ? (
        <div className="rounded-lg border border-status-danger/30 bg-status-danger-subtle px-3 py-2 text-sm text-status-danger-foreground">
          {error}
        </div>
      ) : null}
      {notice ? (
        <div className="rounded-lg border border-status-success/30 bg-status-success-subtle px-3 py-2 text-sm text-status-success-foreground">
          {notice}
        </div>
      ) : null}

      {sheet ? (
        <div className="flex flex-wrap items-center gap-2 rounded-xl border border-border bg-surface-subtle px-4 py-3">
          <HrStatusBadge status={sheet.status} />
          {sheet.effective_for_payroll ? (
            <span className="rounded-full bg-status-success-subtle px-2 py-0.5 text-xs font-semibold text-status-success-foreground">
              Effective for payroll
            </span>
          ) : null}
          {sheet.class1_approval_status === "PENDING_CLASS1" ? (
            <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs font-semibold text-amber-900">
              Pending Class 1
            </span>
          ) : null}
          <span className="text-xs text-text-muted">
            Period {sheet.period_code ?? sheet.period_id} · {sheet.working_days_count} working day(s) in window
          </span>
          {sheet.return_reason ? (
            <span className="w-full text-xs text-status-warning-foreground">Return reason: {sheet.return_reason}</span>
          ) : null}
        </div>
      ) : null}

      {sheet && sheetActions.length > 0 ? (
        <div className="flex flex-wrap gap-2">
          {sheetActions.map((action) => (
            <button
              key={action}
              type="button"
              disabled={busy}
              className={`min-h-11 rounded-lg border px-3 text-sm font-medium ${
                action === "class1_reject" || action === "return" || action === "deactivate"
                  ? "border-status-danger/40 text-status-danger-foreground hover:bg-status-danger-subtle"
                  : "border-border text-text-primary hover:bg-state-hover"
              }`}
              onClick={() => onActionClick(action)}
            >
              {busy ? "Working…" : ACTION_LABEL[action]}
            </button>
          ))}
        </div>
      ) : null}

      {reasonOpen ? (
        <form
          onSubmit={confirmReason}
          className="rounded-xl border border-border bg-surface-raised p-4 shadow-sm"
          aria-label="Reason for action"
        >
          <h3 className="text-sm font-semibold text-text-primary">{ACTION_LABEL[reasonOpen]}</h3>
          <label className="mt-2 block text-xs font-medium text-text-secondary">
            Reason (required, 3–1000 characters)
            <textarea
              className="mt-1 min-h-24 w-full rounded-lg border border-border bg-surface-raised px-3 py-2 text-sm"
              value={reasonText}
              onChange={(e) => setReasonText(e.target.value)}
              required
              minLength={3}
              maxLength={1000}
            />
          </label>
          <div className="mt-3 flex flex-wrap gap-2">
            <button
              type="submit"
              disabled={busy}
              className="min-h-11 rounded-lg bg-brand-primary px-4 text-sm font-semibold text-white disabled:opacity-50"
            >
              Confirm
            </button>
            <button
              type="button"
              className="min-h-11 rounded-lg border border-border px-4 text-sm"
              onClick={() => setReasonOpen(null)}
            >
              Cancel
            </button>
          </div>
        </form>
      ) : null}

      {sheet ? (
        <HrDataTable
          rows={detail?.lines ?? []}
          rowKey={(r) => String(r.id)}
          columns={columns}
          loading={loading}
          error=""
          onRetry={() => void loadDetail(sheet.id)}
          onRefresh={() => void loadDetail(sheet.id)}
          emptyTitle="No employees on this sheet"
          emptyHint='Click "Refresh employees" to add everyone active in the period.'
          searchPlaceholder="Search employee…"
          exportFileName="attendance-override"
          canExport={canExportHrData(me)}
          rowActions={(row) =>
            linesEditable
              ? [
                  {
                    key: "edit",
                    label: "Edit line",
                    primary: true,
                    onClick: () => openEditLine(row),
                  },
                ]
              : []
          }
        />
      ) : !loading ? (
        <p className="text-sm text-text-muted">
          No override sheet for this period yet. Pick a period and click <strong>Generate sheet</strong>.
        </p>
      ) : null}

      <HrFormDrawer
        open={editLine != null}
        title="Edit override line"
        description={editLine ? `${editLine.employee_name ?? ""} (${editLine.employee_code ?? ""})` : undefined}
        onClose={() => setEditLine(null)}
        onSubmit={(e) => void saveLine(e)}
        submitting={lineSaving}
        submitLabel="Save line"
      >
        <label className="block text-sm font-medium text-text-secondary">
          Absent days
          <input
            type="text"
            inputMode="decimal"
            className="mt-1 w-full rounded-lg border border-border px-3 py-2 text-sm"
            value={editAbsent}
            onChange={(e) => setEditAbsent(e.target.value)}
          />
        </label>
        <label className="mt-3 block text-sm font-medium text-text-secondary">
          OT hours
          <input
            type="text"
            inputMode="decimal"
            className="mt-1 w-full rounded-lg border border-border px-3 py-2 text-sm"
            value={editOt}
            onChange={(e) => setEditOt(e.target.value)}
          />
        </label>
        <label className="mt-3 block text-sm font-medium text-text-secondary">
          Remarks
          <textarea
            className="mt-1 min-h-20 w-full rounded-lg border border-border px-3 py-2 text-sm"
            value={editRemarks}
            onChange={(e) => setEditRemarks(e.target.value)}
            maxLength={2000}
          />
        </label>
      </HrFormDrawer>
    </div>
  );
}
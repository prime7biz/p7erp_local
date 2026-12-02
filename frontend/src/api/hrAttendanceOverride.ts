/**
 * Month-end attendance override (disaster recovery) — overrides absent days and OT for payroll.
 * Backend: backend/app/modules/hr_attendance/override_router.py
 */
import { request } from "@/api/core";

const BASE = "/api/v1/hr/attendance/overrides";

export type AttendanceOverrideSheetStatus =
  | "DRAFT"
  | "SUBMITTED"
  | "CHECKED"
  | "ACTIVE"
  | "LOCKED"
  | "CLOSED";

export type AttendanceOverrideClass1Status = "PENDING_CLASS1" | "APPROVED" | "REJECTED" | null;

export interface HrAttendanceOverrideLine {
  id: number;
  employee_id: number;
  employee_code: string | null;
  employee_name: string | null;
  department_id: number | null;
  working_days_in_window: string;
  absent_days: string;
  ot_hours: string;
  remarks: string | null;
}

export interface HrAttendanceOverrideSheet {
  id: number;
  period_id: number;
  period_code?: string | null;
  period_start?: string | null;
  period_end?: string | null;
  status: AttendanceOverrideSheetStatus | string;
  reason: string | null;
  return_reason: string | null;
  working_days_count: string;
  class1_approval_status: AttendanceOverrideClass1Status | string | null;
  entered_by: number | null;
  entered_at: string | null;
  checked_by: number | null;
  checked_at: string | null;
  recommended_by: number | null;
  recommended_at: string | null;
  activated_at: string | null;
  deactivated_by: number | null;
  deactivated_at: string | null;
  locked_at: string | null;
  class1_approved_by: number | null;
  class1_approved_at: string | null;
  class1_rejection_reason: string | null;
  created_at: string | null;
  updated_at: string | null;
  effective_for_payroll: boolean;
}

export interface HrAttendanceOverrideDetail extends HrAttendanceOverrideSheet {
  lines: HrAttendanceOverrideLine[];
  total: number;
  limit: number;
  offset: number;
}

export interface HrAttendanceOverrideList {
  items: HrAttendanceOverrideSheet[];
  total: number;
  limit: number;
  offset: number;
}

export interface HrAttendanceOverrideLinePatch {
  absent_days?: string | number | null;
  ot_hours?: string | number | null;
  remarks?: string | null;
}

export const hrAttendanceOverrideApi = {
  listHrAttendanceOverrides(params?: { period_id?: number; limit?: number; offset?: number }) {
    const q = new URLSearchParams();
    if (params?.period_id != null) q.set("period_id", String(params.period_id));
    if (params?.limit != null) q.set("limit", String(params.limit));
    if (params?.offset != null) q.set("offset", String(params.offset));
    const suffix = q.toString() ? `?${q}` : "";
    return request<HrAttendanceOverrideList>(`${BASE}${suffix}`);
  },

  getHrAttendanceOverride(
    sheetId: number,
    params?: { q?: string; department_id?: number; limit?: number; offset?: number },
  ) {
    const q = new URLSearchParams();
    if (params?.q) q.set("q", params.q);
    if (params?.department_id != null) q.set("department_id", String(params.department_id));
    if (params?.limit != null) q.set("limit", String(params.limit));
    if (params?.offset != null) q.set("offset", String(params.offset));
    const suffix = q.toString() ? `?${q}` : "";
    return request<HrAttendanceOverrideDetail>(`${BASE}/${sheetId}${suffix}`);
  },

  createHrAttendanceOverride(body: { period_id: number }) {
    return request<HrAttendanceOverrideSheet>(BASE, { method: "POST", body: JSON.stringify(body) });
  },

  patchHrAttendanceOverrideLine(sheetId: number, employeeId: number, body: HrAttendanceOverrideLinePatch) {
    return request<{ ok: boolean }>(`${BASE}/${sheetId}/lines/${employeeId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    });
  },

  refreshHrAttendanceOverrideEmployees(sheetId: number) {
    return request<{ added: number }>(`${BASE}/${sheetId}/refresh-employees`, { method: "POST" });
  },

  submitHrAttendanceOverride(sheetId: number, body: { reason: string }) {
    return request<{ ok: boolean }>(`${BASE}/${sheetId}/submit`, { method: "POST", body: JSON.stringify(body) });
  },

  checkHrAttendanceOverride(sheetId: number) {
    return request<{ ok: boolean }>(`${BASE}/${sheetId}/check`, { method: "POST" });
  },

  recommendHrAttendanceOverride(sheetId: number) {
    return request<{ ok: boolean }>(`${BASE}/${sheetId}/recommend`, { method: "POST" });
  },

  returnHrAttendanceOverride(sheetId: number, body: { reason: string }) {
    return request<{ ok: boolean }>(`${BASE}/${sheetId}/return`, { method: "POST", body: JSON.stringify(body) });
  },

  class1ApproveHrAttendanceOverride(sheetId: number) {
    return request<{ ok: boolean }>(`${BASE}/${sheetId}/class1-approve`, { method: "POST" });
  },

  class1RejectHrAttendanceOverride(sheetId: number, body: { reason: string }) {
    return request<{ ok: boolean }>(`${BASE}/${sheetId}/class1-reject`, { method: "POST", body: JSON.stringify(body) });
  },

  legacyActivateHrAttendanceOverride(sheetId: number, body: { reason: string }) {
    return request<{ ok: boolean }>(`${BASE}/${sheetId}/activate`, { method: "POST", body: JSON.stringify(body) });
  },

  deactivateHrAttendanceOverride(sheetId: number, body: { reason: string }) {
    return request<{ ok: boolean }>(`${BASE}/${sheetId}/deactivate`, { method: "POST", body: JSON.stringify(body) });
  },
};
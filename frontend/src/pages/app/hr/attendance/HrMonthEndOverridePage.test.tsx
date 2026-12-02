// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { HrMonthEndOverridePage } from "./HrMonthEndOverridePage";

const listHrPayrollPeriods = vi.fn();
const listHrDepartments = vi.fn();
const listHrAttendanceOverrides = vi.fn();

vi.mock("@/api/client", () => ({
  api: {
    listHrPayrollPeriods: (...a: unknown[]) => listHrPayrollPeriods(...a),
    listHrDepartments: (...a: unknown[]) => listHrDepartments(...a),
    listHrAttendanceOverrides: (...a: unknown[]) => listHrAttendanceOverrides(...a),
    getHrAttendanceOverride: vi.fn(),
    createHrAttendanceOverride: vi.fn(),
  },
}));

vi.mock("@/context/AuthContext", () => ({
  useAuth: () => ({
    me: {
      feature_flags: { hr_month_end_attendance_override_v1: true },
      authority_classes_enabled: false,
    },
  }),
}));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("HrMonthEndOverridePage", () => {
  it("renders month-end override when flag is on", async () => {
    listHrPayrollPeriods.mockResolvedValue([
      {
        id: 1,
        period_code: "2025-11",
        start_date: "2025-11-01",
        end_date: "2025-11-30",
        payment_date: "2025-12-05",
        status: "OPEN",
        is_locked: false,
        finalized_by: null,
        finalized_at: null,
        created_at: "",
        updated_at: "",
      },
    ]);
    listHrDepartments.mockResolvedValue([]);
    listHrAttendanceOverrides.mockResolvedValue({ items: [], total: 0, limit: 100, offset: 0 });

    render(
      <MemoryRouter>
        <HrMonthEndOverridePage />
      </MemoryRouter>,
    );

    await waitFor(() => expect(listHrPayrollPeriods).toHaveBeenCalled());
    expect(screen.getByRole("heading", { name: "Month-end attendance override" })).toBeTruthy();
    expect(screen.getByRole("button", { name: /Generate sheet/i })).toBeTruthy();
  });
});
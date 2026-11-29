// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import type { HrSalaryCostData } from "@/api/models";

const api = vi.hoisted(() => ({ getHrSalaryCost: vi.fn() }));
vi.mock("@/api/client", () => ({ api }));

import { SalaryCostBanner } from "./SalaryCostBanner";
import { formatSalaryMoney } from "./salaryCostFormat";

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

const allowed: HrSalaryCostData = {
  allowed: true,
  as_of: "2026-11-29",
  days_in_month: 30,
  days_elapsed: 29,
  headcount_active: 2,
  headcount_costed: 1,
  headcount_without_salary: 1,
  truncated: false,
  totals: {
    monthly_salary_bill: "14273.0000",
    monthly_basic_bill: "7882.0000",
    accrued_salary_to_date: "13788.1000",
    accrued_basic_to_date: "7614.2000",
    overtime_to_date: "1200.5000",
    allowances_to_date: "300.0000",
    overtime_and_allowances_to_date: "1500.5000",
  },
  by_department: [
    { name: "Sewing", headcount: 1, monthly_salary: "14273.0000", accrued_salary: "13788.1000", overtime_to_date: "1200.5000", allowances_to_date: "300.0000" },
  ],
  by_grade: [],
};

describe("formatSalaryMoney", () => {
  it("formats 4-dp money strings with 2 decimals and separators", () => {
    expect(formatSalaryMoney("14273.0000")).toBe("14,273.00");
    expect(formatSalaryMoney("0.0000")).toBe("0.00");
    expect(formatSalaryMoney(undefined)).toBe("0.00");
  });
});

describe("SalaryCostBanner", () => {
  it("renders nothing when the server says the user is not allowed to see payroll money", async () => {
    api.getHrSalaryCost.mockResolvedValue({ allowed: false });
    const { container } = render(<SalaryCostBanner />);
    await waitFor(() => expect(api.getHrSalaryCost).toHaveBeenCalled());
    await waitFor(() => expect(container.querySelector('[aria-label="Loading salary cost"]')).toBeNull());
    expect(screen.queryByRole("region", { name: "Salary cost" })).toBeNull();
    expect(screen.queryByText("Monthly salary bill")).toBeNull();
  });

  it("shows the bold monthly bill, accrual and OT plus allowances for allowed users", async () => {
    api.getHrSalaryCost.mockResolvedValue(allowed);
    render(<SalaryCostBanner />);
    expect(await screen.findByText("Monthly salary bill")).toBeTruthy();
    expect(screen.getByTestId("salary-monthly-bill").textContent).toBe("14,273.00");
    expect(screen.getByTestId("salary-monthly-bill").className).toContain("font-bold");
    expect(screen.getByTestId("salary-accrued").textContent).toBe("13,788.10");
    expect(screen.getByTestId("salary-ot-allowances").textContent).toBe("1,500.50");
    expect(screen.getByText(/1 active employee\(s\) have no salary structure/)).toBeTruthy();
  });
});

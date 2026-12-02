// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const h = vi.hoisted(() => ({
  api: { getStockAgingReport: vi.fn(), getDeadStockActions: vi.fn() },
}));

vi.mock("@/api/client", () => ({ api: h.api }));

import { StockAgingPage } from "./StockAgingPage";

const EMPTY_AGING = {
  as_of: "2026-12-01",
  line_count: 0,
  total_value: "0.0000",
  slow_moving_value_180_plus: "0.0000",
  over_365_value: "0.0000",
  alert: null,
  buckets: [],
  lines: [],
};

beforeEach(() => {
  h.api.getStockAgingReport.mockResolvedValue(EMPTY_AGING);
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

function renderPage() {
  return render(
    <MemoryRouter>
      <StockAgingPage />
    </MemoryRouter>,
  );
}

describe("StockAgingPage dead-stock actions", () => {
  it("hides the action list when the tenant flag is off", async () => {
    h.api.getDeadStockActions.mockResolvedValue({ enabled: false, row_count: 0, rows: [], by_action: [] });
    renderPage();
    expect(await screen.findByText("Stock Aging")).toBeTruthy();
    await vi.waitFor(() => expect(h.api.getDeadStockActions).toHaveBeenCalled());
    // Give the resolved promise time to render, so an accidental card would have appeared by now.
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(screen.queryByText("Dead-stock actions (suggestions only)")).toBeNull();
  });

  it("shows suggested actions, totals and the never-issued marker when on", async () => {
    h.api.getDeadStockActions.mockResolvedValue({
      enabled: true,
      as_of: "2026-12-01",
      aging_days: 90,
      idle_days: 90,
      row_count: 2,
      truncated: false,
      total_value: "5000.0000",
      items_covered_by_demand: 0,
      by_action: [
        {
          action_code: "REVIEW_WRITE_DOWN_OR_RETURN",
          label: "Review: write down, return to supplier or dispose",
          severity: "high",
          row_count: 1,
          value: "4000.0000",
        },
        {
          action_code: "PLAN_USE_OR_TRANSFER",
          label: "Plan: use in the next order, transfer or markdown",
          severity: "medium",
          row_count: 1,
          value: "1000.0000",
        },
      ],
      rows: [
        {
          batch_id: 1,
          item_id: 10,
          item_code: "YARN-1",
          item_name: "Cotton yarn",
          batch_number: "B-OLD",
          receipt_date: "2025-06-01",
          days_in_stock: 400,
          qty: "100.0000",
          value: "4000.0000",
          last_outflow_date: null,
          days_since_outflow: null,
          never_issued: true,
          open_hard_demand_qty: "0.0000",
          action_code: "REVIEW_WRITE_DOWN_OR_RETURN",
          action_label: "Review: write down, return to supplier or dispose",
          severity: "high",
          link: "/app/inventory/stock-aging",
        },
        {
          batch_id: 2,
          item_id: 11,
          item_code: "THREAD-2",
          item_name: "Thread",
          batch_number: "B-MID",
          receipt_date: "2026-08-01",
          days_in_stock: 120,
          qty: "50.0000",
          value: "1000.0000",
          last_outflow_date: "2026-08-20",
          days_since_outflow: 103,
          never_issued: false,
          open_hard_demand_qty: "0.0000",
          action_code: "PLAN_USE_OR_TRANSFER",
          action_label: "Plan: use in the next order, transfer or markdown",
          severity: "medium",
          link: "/app/inventory/stock-aging",
        },
      ],
    });
    renderPage();
    expect(await screen.findByText("Dead-stock actions (suggestions only)")).toBeTruthy();
    expect(screen.getByText("Never issued")).toBeTruthy();
    expect(screen.getByText("2026-08-20 (103 days ago)")).toBeTruthy();
    expect(screen.getByText(/Review: write down, return to supplier or dispose: 1 batch/)).toBeTruthy();
  });

  it("says so plainly when the flag is on but no batch qualifies", async () => {
    h.api.getDeadStockActions.mockResolvedValue({
      enabled: true,
      row_count: 0,
      truncated: false,
      by_action: [],
      rows: [],
    });
    renderPage();
    expect(await screen.findByText("No dead-stock batches right now.")).toBeTruthy();
  });
});

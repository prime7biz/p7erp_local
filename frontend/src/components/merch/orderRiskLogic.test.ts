import { describe, expect, it } from "vitest";

import type { TnaHeatmapResponse } from "@/api/models";

import { bandChipClass, bandLabel, heatCellClass, heatmapColumnTotals, orderListHref, reasonsText } from "./orderRiskLogic";

describe("orderRiskLogic", () => {
  it("labels and colours bands from the server codes", () => {
    expect(bandLabel("HIGH")).toBe("High");
    expect(bandLabel("MEDIUM")).toBe("Medium");
    expect(bandLabel("LOW")).toBe("Low");
    expect(bandChipClass("HIGH")).toContain("status-danger");
    expect(bandChipClass("LOW")).not.toContain("status-danger");
  });

  it("colours heatmap cells: empty, overdue, busy, normal", () => {
    expect(heatCellClass(0, false)).toContain("text-text-muted");
    expect(heatCellClass(1, true)).toContain("status-danger");
    expect(heatCellClass(3, false)).toContain("status-warning");
    expect(heatCellClass(1, false)).not.toContain("status-danger");
  });

  it("encodes order codes for the orders list search", () => {
    expect(orderListHref("O-AB 12")).toBe("/app/orders?q=O-AB%2012");
  });

  it("sums heatmap columns across rows", () => {
    const data: TnaHeatmapResponse = {
      enabled: true,
      model_version: "heuristic_v2",
      generated_at: null,
      today: "2026-12-01",
      columns: [
        { key: "overdue", label: "Overdue", start: null, end: null },
        { key: "2026-11-30", label: "30 Nov", start: "2026-11-30", end: "2026-12-06" },
      ],
      rows: [
        { phase: "SAMPLING", counts: [2, 1], total: 3 },
        { phase: "PRODUCTION", counts: [0, 4], total: 4 },
      ],
      truncated: false,
    };
    expect(heatmapColumnTotals(data)).toEqual([2, 5]);
  });

  it("explains an empty reason list in plain words", () => {
    expect(reasonsText([])).toBe("No overdue milestones or near delivery");
    expect(reasonsText(["a", "b"])).toBe("a · b");
  });
});

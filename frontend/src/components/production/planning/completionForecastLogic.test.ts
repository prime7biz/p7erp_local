import { describe, expect, it } from "vitest";
import {
  delayLabel,
  isCompletionForecastEnabled,
  summarizeCompletionForecast,
  topWatchPlans,
  type CompletionForecastLineItem,
} from "./completionForecastLogic";

const item = (
  partial: Partial<CompletionForecastLineItem> & Pick<CompletionForecastLineItem, "line_style_config_id" | "status">,
): CompletionForecastLineItem => ({
  order_id: 1,
  remaining_qty: 100,
  ...partial,
});

describe("completionForecastLogic", () => {
  it("requires strict true for the flag", () => {
    expect(isCompletionForecastEnabled({ completion_forecast_v1: true })).toBe(true);
    for (const flags of [undefined, null, {}, { completion_forecast_v1: false }, { completion_forecast_v1: "true" }]) {
      expect(isCompletionForecastEnabled(flags as never)).toBe(false);
    }
  });

  it("summarises late and insufficient counts", () => {
    const s = summarizeCompletionForecast({
      items: [
        item({ line_style_config_id: 1, status: "FORECAST", delay_vs_plan_days: 4 }),
        item({ line_style_config_id: 2, status: "FORECAST", delay_vs_plan_days: 0 }),
        item({ line_style_config_id: 3, status: "INSUFFICIENT_DATA" }),
      ],
    });
    expect(s).toMatchObject({ total: 3, forecasted: 2, lateVsPlan: 1, insufficient: 1 });
    expect(s.headline).toMatch(/1 of 3/);
  });

  it("lists late plans before insufficient", () => {
    const rows = topWatchPlans([
      item({ line_style_config_id: 9, status: "INSUFFICIENT_DATA", order_id: 9 }),
      item({ line_style_config_id: 2, status: "FORECAST", delay_vs_plan_days: 5, order_id: 2, forecast_end_date: "2027-02-01" }),
      item({ line_style_config_id: 3, status: "FORECAST", delay_vs_plan_days: 1, order_id: 3, forecast_end_date: "2027-01-20" }),
      item({ line_style_config_id: 4, status: "CLOSED", order_id: 4 }),
    ]);
    expect(rows.map((r) => r.line_style_config_id)).toEqual([2, 3, 9]);
  });

  it("formats delay labels", () => {
    expect(delayLabel(3)).toBe("3d late vs plan");
    expect(delayLabel(-2)).toBe("2d ahead of plan");
    expect(delayLabel(0)).toBeNull();
  });
});

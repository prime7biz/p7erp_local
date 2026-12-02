import { describe, expect, it } from "vitest";
import {
  isStartReadinessEnabled,
  summarizeStartReadiness,
  topAtRiskPlans,
  type StartReadinessLinePlan,
} from "./startReadinessLogic";

const plan = (partial: Partial<StartReadinessLinePlan> & Pick<StartReadinessLinePlan, "config_id" | "status">): StartReadinessLinePlan => ({
  line_code: "L1",
  line_name: "Line 1",
  order_id: 1,
  order_code: "O1",
  start_date: "2027-01-15",
  days_to_start: 3,
  ...partial,
});

describe("startReadinessLogic", () => {
  it("requires strict true for the flag", () => {
    expect(isStartReadinessEnabled({ start_readiness_alerts_enabled: true })).toBe(true);
    for (const flags of [undefined, null, {}, { start_readiness_alerts_enabled: false }, { start_readiness_alerts_enabled: "true" }]) {
      expect(isStartReadinessEnabled(flags as never)).toBe(false);
    }
  });

  it("summarises at-risk vs ready counts", () => {
    const s = summarizeStartReadiness({
      enabled: true,
      line_plans: [
        plan({ config_id: 1, status: "AT_RISK", days_to_start: 2 }),
        plan({ config_id: 2, status: "READY", days_to_start: 5 }),
        plan({ config_id: 3, status: "NOT_ASSESSED", days_to_start: 1 }),
      ],
    });
    expect(s).toMatchObject({ atRisk: 1, ready: 1, notAssessed: 1, total: 3 });
    expect(s.headline).toMatch(/1 of 3/);
  });

  it("lists soonest at-risk plans first", () => {
    const rows = topAtRiskPlans(
      [
        plan({ config_id: 9, status: "AT_RISK", days_to_start: 5, order_code: "LATE" }),
        plan({ config_id: 2, status: "READY", days_to_start: 1 }),
        plan({ config_id: 3, status: "AT_RISK", days_to_start: 1, order_code: "SOON" }),
      ],
      5,
    );
    expect(rows.map((r) => r.order_code)).toEqual(["SOON", "LATE"]);
  });
});

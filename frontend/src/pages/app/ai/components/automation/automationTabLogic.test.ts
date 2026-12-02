import { describe, expect, it } from "vitest";
import {
  defaultAutomationTab,
  governanceTabLabel,
  normalizeAutomationTab,
} from "./automationTabLogic";

describe("automationTabLogic (P2-10)", () => {
  it("defaults to Approvals when unified flag is on", () => {
    expect(defaultAutomationTab(true)).toBe("approvals");
    expect(defaultAutomationTab(false)).toBe("drafts");
  });

  it("normalizes missing/invalid tab to the default", () => {
    expect(
      normalizeAutomationTab(null, { unifiedApprovalsEnabled: true, governanceEnabled: true }),
    ).toBe("approvals");
    expect(
      normalizeAutomationTab("nope", { unifiedApprovalsEnabled: false, governanceEnabled: false }),
    ).toBe("drafts");
  });

  it("falls back when Approvals or Governance is requested but flag is off", () => {
    expect(
      normalizeAutomationTab("approvals", {
        unifiedApprovalsEnabled: false,
        governanceEnabled: true,
      }),
    ).toBe("drafts");
    expect(
      normalizeAutomationTab("governance", {
        unifiedApprovalsEnabled: true,
        governanceEnabled: false,
      }),
    ).toBe("approvals");
  });

  it("keeps governance reachable when still enabled (legacy)", () => {
    expect(
      normalizeAutomationTab("governance", {
        unifiedApprovalsEnabled: true,
        governanceEnabled: true,
      }),
    ).toBe("governance");
    expect(governanceTabLabel(true)).toBe("Governance (legacy)");
    expect(governanceTabLabel(false)).toBe("Governance");
  });
});

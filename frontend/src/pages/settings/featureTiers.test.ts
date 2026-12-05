import { describe, expect, it } from "vitest";
import { CONFIG_CATALOG } from "./configuration/configCatalog";
import { TIER_KEYS, hiddenEnabledCount, tierVisible } from "./featureTiers";

describe("feature tiers", () => {
  it("shows sections up to the selected tier", () => {
    expect(tierVisible("essential", "essential")).toBe(true);
    expect(tierVisible("more", "essential")).toBe(false);
    expect(tierVisible("more", "more")).toBe(true);
    expect(tierVisible("all", "more")).toBe(false);
    expect(tierVisible("all", "all")).toBe(true);
  });

  it("counts switches that are on but hidden", () => {
    const flags = { procurement_cs_enabled: true, tds_system_enabled: true, knitting_enabled: false, trade_enabled: true };
    expect(hiddenEnabledCount(flags, "essential")).toBe(2);
    expect(hiddenEnabledCount(flags, "more")).toBe(1);
    expect(hiddenEnabledCount(flags, "all")).toBe(0);
  });

  it("lists the simpler mobile layout switch in the More tier", () => {
    expect(hiddenEnabledCount({ mobile_ui_v2: true }, "essential")).toBe(1);
    expect(hiddenEnabledCount({ mobile_ui_v2: true }, "more")).toBe(0);
  });

  it("lists the Manufacturing Intelligence cost & cash switches in the More tier", () => {
    const flags = { mfg_cost_intelligence_v1: true, mfg_financial_readiness_v1: true };
    expect(hiddenEnabledCount(flags, "essential")).toBe(2);
    expect(hiddenEnabledCount(flags, "more")).toBe(0);
  });

  it("lists the Manufacturing Intelligence prediction switches in the More tier", () => {
    const flags = { mfg_predictive_intelligence_v1: true, mfg_predictive_ai_text_v1: true };
    expect(hiddenEnabledCount(flags, "essential")).toBe(2);
    expect(hiddenEnabledCount(flags, "more")).toBe(0);
  });

  it("lists the Manufacturing Intelligence forward plan switch in the More tier", () => {
    expect(hiddenEnabledCount({ mfg_advanced_planning_v1: true }, "essential")).toBe(1);
    expect(hiddenEnabledCount({ mfg_advanced_planning_v1: true }, "more")).toBe(0);
  });

  it("derives TIER_KEYS from the catalog and never counts essential switches", () => {
    const more = CONFIG_CATALOG.filter((s) => s.tier === "more").length;
    const all = CONFIG_CATALOG.filter((s) => s.tier === "all").length;
    expect(TIER_KEYS.more).toHaveLength(more);
    expect(TIER_KEYS.all).toHaveLength(all);
    expect(TIER_KEYS.more).not.toContain("voucher_entry_assist_enabled");
    expect(hiddenEnabledCount({ voucher_entry_assist_enabled: true, trade_enabled: true }, "essential")).toBe(0);
  });

  it("lists the Finance Control Tower switch in the More tier", () => {
    expect(hiddenEnabledCount({ finance_control_tower_v2: true }, "essential")).toBe(1);
    expect(hiddenEnabledCount({ finance_control_tower_v2: true }, "more")).toBe(0);
  });
});

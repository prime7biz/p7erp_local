import { describe, expect, it } from "vitest";
import { CONFIG_CATALOG, CONFIG_SECTIONS, FLAG_BY_KEY, getFlagSpec } from "./configCatalog";
import {
  applyFlagChange,
  isConfigDirty,
  isFlagChecked,
  isFlagDisabled,
  resolveDeepLink,
  searchConfigCatalog,
} from "./configLogic";

describe("config catalog", () => {
  it("has unique keys and only known sections", () => {
    const keys = CONFIG_CATALOG.map((s) => s.key);
    expect(new Set(keys).size).toBe(keys.length);
    const ids = new Set(CONFIG_SECTIONS.map((s) => s.id));
    expect(ids.size).toBe(16);
    for (const spec of CONFIG_CATALOG) expect(ids.has(spec.section)).toBe(true);
  });

  it("keeps the five default-on switches essential", () => {
    const defaultOn = CONFIG_CATALOG.filter((s) => s.checkedMode === "defaultOn").map((s) => s.key).sort();
    expect(defaultOn).toEqual(
      ["auto_post_wip_journal", "auto_tax_calculation", "mis_reports_enabled", "trade_enabled", "voucher_entry_assist_enabled"].sort(),
    );
    for (const k of defaultOn) expect(getFlagSpec(k).tier).toBe("essential");
    expect(getFlagSpec("voucher_entry_assist_enabled").section).toBe("finance-core");
  });

  it("only points dependsOn / cascadeOff at real keys", () => {
    for (const spec of CONFIG_CATALOG) {
      if (spec.dependsOn) expect(FLAG_BY_KEY[spec.dependsOn]).toBeDefined();
      for (const c of spec.cascadeOff ?? []) expect(FLAG_BY_KEY[c]).toBeDefined();
    }
  });
});

describe("isFlagChecked", () => {
  it("strictTrue needs exactly true", () => {
    const spec = getFlagSpec("knitting_enabled");
    expect(isFlagChecked({}, spec)).toBe(false);
    expect(isFlagChecked({ knitting_enabled: "true" }, spec)).toBe(false);
    expect(isFlagChecked({ knitting_enabled: true }, spec)).toBe(true);
  });
  it("defaultOn is on unless exactly false", () => {
    const spec = getFlagSpec("trade_enabled");
    expect(isFlagChecked({}, spec)).toBe(true);
    expect(isFlagChecked({ trade_enabled: null }, spec)).toBe(true);
    expect(isFlagChecked({ trade_enabled: false }, spec)).toBe(false);
  });
});

describe("dependencies", () => {
  it("disables auto tax until GST is on", () => {
    const spec = getFlagSpec("auto_tax_calculation");
    expect(isFlagDisabled({}, spec)).toBe(true);
    expect(isFlagDisabled({ gst_system_enabled: true }, spec)).toBe(false);
  });
  it("turning KPI engine off turns kpi_predictive off", () => {
    const next = applyFlagChange({ kpi_engine_v1: true, kpi_predictive_v1: true }, getFlagSpec("kpi_engine_v1"), false);
    expect(next.kpi_predictive_v1).toBe(false);
    expect(next.kpi_engine_v1).toBe(false);
  });
  it("turning manpower control off turns its three children off, on leaves them", () => {
    const off = applyFlagChange(
      { manpower_control_v1: true, manpower_quota_enforcement_v1: true, manpower_floor_suggested_v1: true, manpower_smv_panel_v1: true },
      getFlagSpec("manpower_control_v1"),
      false,
    );
    expect(off.manpower_quota_enforcement_v1).toBe(false);
    expect(off.manpower_floor_suggested_v1).toBe(false);
    expect(off.manpower_smv_panel_v1).toBe(false);
    const on = applyFlagChange({ manpower_smv_panel_v1: false }, getFlagSpec("manpower_control_v1"), true);
    expect(on.manpower_smv_panel_v1).toBe(false);
    expect(on.manpower_control_v1).toBe(true);
  });
});

describe("searchConfigCatalog", () => {
  it("finds the voucher assistant by 'ai assistant voucher'", () => {
    expect(searchConfigCatalog("ai assistant voucher").map((s) => s.key)).toContain("voucher_entry_assist_enabled");
  });
  it("matches technical keys and returns nothing for empty text", () => {
    expect(searchConfigCatalog("mobile_ui_v2").map((s) => s.key)).toContain("mobile_ui_v2");
    expect(searchConfigCatalog("   ")).toEqual([]);
    expect(searchConfigCatalog("zzzzqqqq")).toEqual([]);
  });
});

describe("resolveDeepLink", () => {
  it("defaults to company profile", () => {
    expect(resolveDeepLink(new URLSearchParams(""))).toEqual({ section: "company-profile", highlight: null, tier: null });
  });
  it("accepts section, tab alias and tier", () => {
    expect(resolveDeepLink(new URLSearchParams("section=finance-core&tier=all"))).toMatchObject({ section: "finance-core", tier: "all" });
    expect(resolveDeepLink(new URLSearchParams("tab=hr")).section).toBe("hr-payroll-manpower");
    expect(resolveDeepLink(new URLSearchParams("section=nope&tier=bogus"))).toMatchObject({ section: "company-profile", tier: null });
  });
  it("highlight picks the section and the tier needed to see the switch", () => {
    expect(resolveDeepLink(new URLSearchParams("highlight=tds_system_enabled"))).toEqual({
      section: "statutory-ocr-ai",
      highlight: "tds_system_enabled",
      tier: "all",
    });
    expect(resolveDeepLink(new URLSearchParams("highlight=not_a_flag")).highlight).toBeNull();
  });
});

describe("isConfigDirty", () => {
  const base = { form: { company_name: "A", domain: "" }, flags: { a: true, b: false } };
  it("is clean for equal drafts regardless of key order", () => {
    expect(isConfigDirty(base, { form: { domain: "", company_name: "A" }, flags: { b: false, a: true } })).toBe(false);
  });
  it("is dirty when form or flags change; clean without a baseline", () => {
    expect(isConfigDirty(base, { ...base, flags: { a: true, b: true } })).toBe(true);
    expect(isConfigDirty(base, { ...base, form: { company_name: "B", domain: "" } })).toBe(true);
    expect(isConfigDirty(null, base)).toBe(false);
  });
});

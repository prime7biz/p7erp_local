import { describe, expect, it } from "vitest";
import { FEATURE_PRESETS, applyFeaturePreset } from "./featurePresets";

describe("featurePresets", () => {
  it("defines three named presets with only known-looking flag keys", () => {
    expect(FEATURE_PRESETS.map((p) => p.id)).toEqual([
      "garment_manufacturer_starter",
      "full_factory_suite",
      "buying_house_merchandising",
    ]);
    for (const preset of FEATURE_PRESETS) {
      expect(preset.enableFlags.length).toBeGreaterThan(0);
      for (const key of preset.enableFlags) {
        expect(key).toMatch(/^[a-z][a-z0-9_]*$/);
      }
    }
  });

  it("merges preset flags as true without clearing other keys", () => {
    const current = { mobile_ui_v2: false, knitting_enabled: false, custom_note: "keep" };
    const preset = FEATURE_PRESETS.find((p) => p.id === "garment_manufacturer_starter")!;
    const next = applyFeaturePreset(current, preset);
    expect(next.mobile_ui_v2).toBe(true);
    expect(next.inquiry_workbench_v1).toBe(true);
    expect(next.knitting_enabled).toBe(false);
    expect(next.custom_note).toBe("keep");
  });
});

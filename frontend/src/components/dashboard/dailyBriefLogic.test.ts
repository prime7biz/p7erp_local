import { describe, expect, it } from "vitest";
import { briefSourceLabel, isDailyBriefLlmEnabled, isDailyExecutiveBriefEnabled } from "./dailyBriefLogic";

describe("dailyBriefLogic", () => {
  it("requires strict true for the executive brief flag", () => {
    expect(isDailyExecutiveBriefEnabled({ daily_executive_brief_v1: true })).toBe(true);
    for (const flags of [undefined, null, {}, { daily_executive_brief_v1: false }, { daily_executive_brief_v1: "true" }]) {
      expect(isDailyExecutiveBriefEnabled(flags as never)).toBe(false);
    }
  });

  it("requires strict true for the LLM rewrite flag", () => {
    expect(isDailyBriefLlmEnabled({ daily_brief_llm_v1: true })).toBe(true);
    expect(isDailyBriefLlmEnabled({ daily_brief_llm_v1: "true" })).toBe(false);
  });

  it("labels narrative source for the user", () => {
    expect(briefSourceLabel("llm")).toMatch(/AI wording/i);
    expect(briefSourceLabel("template", true)).toMatch(/rejected/i);
    expect(briefSourceLabel("template", false, true)).toMatch(/failed/i);
    expect(briefSourceLabel("template")).toMatch(/template/i);
  });
});

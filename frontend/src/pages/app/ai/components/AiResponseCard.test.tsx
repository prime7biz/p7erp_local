import { describe, expect, it } from "vitest";

import type { AiToolInvocationResult } from "@/api/client";
import { isPreviewNotSaved } from "./aiResponseCardLogic";

function item(data: Record<string, unknown>): AiToolInvocationResult {
  return {
    tool_name: "create_financial_voucher",
    status: "SUCCESS",
    summary: "ok",
    source_area: "finance",
    data,
  };
}

describe("isPreviewNotSaved (P0-6)", () => {
  it("detects simulation and committed=false payloads", () => {
    expect(isPreviewNotSaved(item({ simulation: true }))).toBe(true);
    expect(isPreviewNotSaved(item({ committed: false }))).toBe(true);
    expect(isPreviewNotSaved(item({ status: "SIMULATION" }))).toBe(true);
    expect(isPreviewNotSaved(item({ execution_mode: "simulation" }))).toBe(true);
  });

  it("leaves ordinary read results unmarked", () => {
    expect(isPreviewNotSaved(item({ count: 3, order_code: "ORD-1" }))).toBe(false);
    expect(isPreviewNotSaved(item({ status: "READY" }))).toBe(false);
  });
});

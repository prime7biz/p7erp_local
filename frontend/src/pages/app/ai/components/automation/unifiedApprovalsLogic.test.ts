import { describe, expect, it } from "vitest";

/** Mirror of backend approval_deep_link for FE contract checks. */
function approvalDeepLink(
  source: "artifact" | "governance" | "action_run" | "governed_ai",
  id: number,
  exceptionKey?: string,
): string {
  if (source === "artifact") return `/app/ai/automation?tab=approvals&highlight=artifact-${id}`;
  if (source === "governance") return `/app/ai/automation?tab=governance&highlight=${id}`;
  if (source === "governed_ai") {
    return `/app/ai/automation?tab=approvals&highlight=governed-${exceptionKey || id}`;
  }
  return `/app/ai/automation?tab=drafts&highlight=${id}`;
}

describe("unified approvals deep links (P2-2)", () => {
  it("builds stable highlight query per source", () => {
    expect(approvalDeepLink("artifact", 12)).toBe("/app/ai/automation?tab=approvals&highlight=artifact-12");
    expect(approvalDeepLink("governance", 7)).toBe("/app/ai/automation?tab=governance&highlight=7");
    expect(approvalDeepLink("action_run", 99)).toBe("/app/ai/automation?tab=drafts&highlight=99");
    expect(approvalDeepLink("governed_ai", 1, "bom_shortfall:9")).toBe(
      "/app/ai/automation?tab=approvals&highlight=governed-bom_shortfall:9",
    );
  });
});

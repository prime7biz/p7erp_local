/** Pure helpers for AI Automation tab selection (P2-10 consolidation). */

export type AutomationTabId = "quality" | "drafts" | "rules" | "governance" | "approvals";

const ALL: readonly AutomationTabId[] = ["approvals", "drafts", "quality", "rules", "governance"] as const;

export function defaultAutomationTab(unifiedApprovalsEnabled: boolean): AutomationTabId {
  return unifiedApprovalsEnabled ? "approvals" : "drafts";
}

/** Prefer Approvals when the unified inbox flag is on; keep Governance reachable as legacy. */
export function normalizeAutomationTab(
  raw: string | null,
  opts: { unifiedApprovalsEnabled: boolean; governanceEnabled: boolean },
): AutomationTabId {
  const fallback = defaultAutomationTab(opts.unifiedApprovalsEnabled);
  if (!raw || !(ALL as readonly string[]).includes(raw)) {
    return fallback;
  }
  const tab = raw as AutomationTabId;
  if (tab === "approvals" && !opts.unifiedApprovalsEnabled) {
    return "drafts";
  }
  if (tab === "governance" && !opts.governanceEnabled) {
    return fallback;
  }
  return tab;
}

export function governanceTabLabel(unifiedApprovalsEnabled: boolean): string {
  return unifiedApprovalsEnabled ? "Governance (legacy)" : "Governance";
}

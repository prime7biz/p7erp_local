// @vitest-environment jsdom
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AiAutomationTabs } from "./AiAutomationTabs";

describe("AiAutomationTabs", () => {
  it("hides Approvals unless unified approvals flag is on", () => {
    const onChange = vi.fn();
    const { rerender } = render(
      <AiAutomationTabs value="drafts" onChange={onChange} governanceEnabled={false} />,
    );
    expect(screen.queryByRole("tab", { name: /approvals/i })).toBeNull();

    rerender(
      <AiAutomationTabs
        value="drafts"
        onChange={onChange}
        governanceEnabled={false}
        unifiedApprovalsEnabled
      />,
    );
    expect(screen.getByRole("tab", { name: /approvals/i })).toBeTruthy();
  });

  it("labels Governance as legacy when unified approvals is on", () => {
    const onChange = vi.fn();
    render(
      <AiAutomationTabs
        value="approvals"
        onChange={onChange}
        governanceEnabled
        unifiedApprovalsEnabled
      />,
    );
    expect(screen.getByRole("tab", { name: /governance \(legacy\)/i })).toBeTruthy();
  });
});

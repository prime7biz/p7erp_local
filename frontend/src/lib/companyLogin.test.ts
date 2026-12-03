// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  applyHandoffIfPresent,
  clearApexAuthBeforeHandoff,
  isCompanyHostAllowedPath,
  isLikelyCompanyLoginHost,
  isValidLoginSlugFormat,
  navigateToHandoff,
  normalizeLoginSlug,
  parseHandoffCodeFromHash,
  suggestSlugFromCompanyName,
} from "./companyLogin";

describe("isLikelyCompanyLoginHost", () => {
  it("detects single-level company hosts", () => {
    expect(isLikelyCompanyLoginHost("lakhsma.prime7erp.com")).toBe(true);
    expect(isLikelyCompanyLoginHost("LAKHSMA.Prime7ERP.com")).toBe(true);
  });

  it("rejects apex, www, platform, multi-level, and unrelated hosts", () => {
    expect(isLikelyCompanyLoginHost("prime7erp.com")).toBe(false);
    expect(isLikelyCompanyLoginHost("www.prime7erp.com")).toBe(false);
    expect(isLikelyCompanyLoginHost("platform.prime7erp.com")).toBe(false);
    expect(isLikelyCompanyLoginHost("a.b.prime7erp.com")).toBe(false);
    expect(isLikelyCompanyLoginHost("localhost")).toBe(false);
    expect(isLikelyCompanyLoginHost("example.com")).toBe(false);
  });

  it("respects a custom base domain", () => {
    expect(isLikelyCompanyLoginHost("acme.example.test", "example.test")).toBe(true);
    expect(isLikelyCompanyLoginHost("www.example.test", "example.test")).toBe(false);
  });
});

describe("slug helpers", () => {
  it("normalizes and validates slugs", () => {
    expect(normalizeLoginSlug("  Lakhsma Textiles Ltd  ")).toBe("lakhsma-textiles-ltd");
    expect(isValidLoginSlugFormat("lakhsma")).toBe(true);
    expect(isValidLoginSlugFormat("ab")).toBe(false);
    expect(isValidLoginSlugFormat("-bad")).toBe(false);
  });

  it("suggests slugs from a company name", () => {
    const suggestions = suggestSlugFromCompanyName("Lakhsma Textiles Ltd");
    expect(suggestions[0]).toBe("lakhsma");
    expect(suggestions).toContain("lakhsma-textiles");
  });
});

describe("handoff helpers", () => {
  afterEach(() => {
    localStorage.clear();
    vi.unstubAllGlobals();
  });

  it("clearApexAuthBeforeHandoff removes internal tokens without navigating", () => {
    localStorage.setItem("p7_token", "tok");
    localStorage.setItem("p7_tenant_id", "9");
    const replace = vi.fn();
    vi.stubGlobal("location", { ...window.location, replace });
    clearApexAuthBeforeHandoff();
    expect(localStorage.getItem("p7_token")).toBeNull();
    expect(localStorage.getItem("p7_tenant_id")).toBeNull();
    expect(replace).not.toHaveBeenCalled();
  });

  it("navigateToHandoff uses https fragment with encoded code", () => {
    const replace = vi.fn();
    vi.stubGlobal("location", { replace });
    navigateToHandoff("lakhsma.prime7erp.com", "abc+1/x");
    expect(replace).toHaveBeenCalledWith(
      `https://lakhsma.prime7erp.com/auth/handoff#code=${encodeURIComponent("abc+1/x")}`,
    );
  });

  it("applyHandoffIfPresent clears auth and navigates when handoff present", () => {
    localStorage.setItem("p7_token", "tok");
    const replace = vi.fn();
    vi.stubGlobal("location", { replace });
    const moved = applyHandoffIfPresent({
      access_token: "jwt",
      handoff: { host: "lakhsma.prime7erp.com", code: "one-time" },
    });
    expect(moved).toBe(true);
    expect(localStorage.getItem("p7_token")).toBeNull();
    expect(replace).toHaveBeenCalledTimes(1);
  });

  it("applyHandoffIfPresent returns false without handoff", () => {
    localStorage.setItem("p7_token", "tok");
    const replace = vi.fn();
    vi.stubGlobal("location", { replace });
    expect(applyHandoffIfPresent({ access_token: "jwt" })).toBe(false);
    expect(localStorage.getItem("p7_token")).toBe("tok");
    expect(replace).not.toHaveBeenCalled();
  });

  it("parseHandoffCodeFromHash reads #code=", () => {
    expect(parseHandoffCodeFromHash("#code=secret")).toBe("secret");
    expect(parseHandoffCodeFromHash("#code=a%2Fb")).toBe("a/b");
    expect(parseHandoffCodeFromHash("")).toBeNull();
  });
});

describe("isCompanyHostAllowedPath", () => {
  it("allows app, portal, auth handoff and login helpers", () => {
    expect(isCompanyHostAllowedPath("/login")).toBe(true);
    expect(isCompanyHostAllowedPath("/auth/handoff")).toBe(true);
    expect(isCompanyHostAllowedPath("/app/orders")).toBe(true);
    expect(isCompanyHostAllowedPath("/portal/customer")).toBe(true);
    expect(isCompanyHostAllowedPath("/pricing")).toBe(false);
    expect(isCompanyHostAllowedPath("/")).toBe(false);
  });
});

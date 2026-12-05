import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  canSeeBulkTenantOnboarding,
  getActiveSettingsGroup,
  getGroupDefaultRoute,
  getOverviewItems,
  getSubNavItems,
  getVisibleSettingsGroups,
  isSettingsLinkActive,
  SETTINGS_NAV_GROUPS,
} from "./settingsNavConfig";

describe("canSeeBulkTenantOnboarding", () => {
  const store = new Map<string, string>();
  const mockSession = {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => {
      store.set(k, v);
    },
    removeItem: (k: string) => {
      store.delete(k);
    },
    clear: () => store.clear(),
    key: () => null,
    length: 0,
  };

  beforeEach(() => {
    store.clear();
    vi.stubGlobal("sessionStorage", mockSession);
  });

  it("returns false for undefined / normal admin role", () => {
    expect(canSeeBulkTenantOnboarding(undefined)).toBe(false);
    expect(canSeeBulkTenantOnboarding(null)).toBe(false);
    expect(canSeeBulkTenantOnboarding("admin")).toBe(false);
    expect(canSeeBulkTenantOnboarding("manager")).toBe(false);
  });

  it("returns true for platform / operator role names", () => {
    expect(canSeeBulkTenantOnboarding("platform_admin")).toBe(true);
    expect(canSeeBulkTenantOnboarding("Platform Operator")).toBe(true);
    expect(canSeeBulkTenantOnboarding("operator")).toBe(true);
  });

  it("returns true when platform admin session token is present", () => {
    mockSession.setItem("p7_platform_admin_token", "tok");
    expect(canSeeBulkTenantOnboarding("admin")).toBe(true);
  });
});

describe("isSettingsLinkActive", () => {
  it("exact-matches Overview only at /app/settings", () => {
    const overview = SETTINGS_NAV_GROUPS[0]!.items[0]!;
    expect(isSettingsLinkActive("/app/settings", overview)).toBe(true);
    expect(isSettingsLinkActive("/app/settings/config", overview)).toBe(false);
  });

  it("highlights Activity & Sessions for both /activity-logs and /audit", () => {
    const activity = SETTINGS_NAV_GROUPS.find((g) => g.id === "data")!.items[0]!;
    expect(isSettingsLinkActive("/app/settings/activity-logs", activity)).toBe(true);
    expect(isSettingsLinkActive("/app/settings/audit", activity)).toBe(true);
    expect(isSettingsLinkActive("/app/settings/backup", activity)).toBe(false);
  });

  it("prefix-matches External Access sub-routes", () => {
    const ext = SETTINGS_NAV_GROUPS.find((g) => g.id === "access")!.items.find(
      (i) => i.to === "/app/settings/external-access",
    )!;
    expect(isSettingsLinkActive("/app/settings/external-access", ext)).toBe(true);
    expect(isSettingsLinkActive("/app/settings/external-access/customers", ext)).toBe(true);
  });
});

describe("getVisibleSettingsGroups", () => {
  beforeEach(() => {
    vi.stubGlobal("sessionStorage", {
      getItem: () => null,
      setItem: () => undefined,
      removeItem: () => undefined,
      clear: () => undefined,
      key: () => null,
      length: 0,
    });
  });

  it("hides Platform group for regular admins", () => {
    const groups = getVisibleSettingsGroups({ roleName: "admin" });
    expect(groups.some((g) => g.id === "platform")).toBe(false);
  });

  it("shows Platform group for platform operators", () => {
    const groups = getVisibleSettingsGroups({ roleName: "platform_admin" });
    expect(groups.some((g) => g.id === "platform")).toBe(true);
  });
});

describe("getActiveSettingsGroup / sub-nav / overview", () => {
  it("resolves company for /app/settings and access for users", () => {
    const groups = getVisibleSettingsGroups({ roleName: "admin" });
    expect(getActiveSettingsGroup("/app/settings", groups).id).toBe("company");
    expect(getActiveSettingsGroup("/app/settings/users", groups).id).toBe("access");
    expect(getActiveSettingsGroup("/app/settings/audit", groups).id).toBe("data");
  });

  it("excludes Accounting Periods from sub-nav but keeps it on Overview", () => {
    const company = SETTINGS_NAV_GROUPS.find((g) => g.id === "company")!;
    expect(getSubNavItems(company).some((i) => i.to.includes("accounting-periods"))).toBe(false);
    const overview = getOverviewItems([company]);
    expect(overview[0]!.items.some((i) => i.externalModule === "Finance")).toBe(true);
  });

  it("defaults company group click to Overview", () => {
    const company = SETTINGS_NAV_GROUPS.find((g) => g.id === "company")!;
    expect(getGroupDefaultRoute(company)).toBe("/app/settings");
  });
});

describe("sessionStorage failure", () => {
  it("fails closed when sessionStorage throws", () => {
    vi.stubGlobal("sessionStorage", {
      getItem: () => {
        throw new Error("blocked");
      },
      setItem: () => undefined,
      removeItem: () => undefined,
      clear: () => undefined,
      key: () => null,
      length: 0,
    });
    expect(canSeeBulkTenantOnboarding("admin")).toBe(false);
  });
});

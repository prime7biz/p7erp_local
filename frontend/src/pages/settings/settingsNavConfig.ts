/**
 * Single source of truth for Settings navigation (layout bar, overview cards, sidebar labels).
 * Pure module — no page component imports — so the eager sidebar bundle stays small.
 */
import { PLATFORM_ADMIN_TOKEN_KEY } from "@/api/authStorage";

export type SettingsNavGroupId = "company" | "access" | "data" | "platform";

export type SettingsNavItem = {
  to: string;
  label: string;
  /** Overview card short description */
  description: string;
  /** Only highlight when pathname equals `to` exactly (Overview). */
  exact?: boolean;
  /** Extra paths that should highlight this item (e.g. /audit → Activity & Sessions). */
  matchPaths?: string[];
  /** Hide from Row-2 sub-nav (still may show on Overview). */
  showInSubNav?: boolean;
  /** Hide from Overview cards. */
  showInOverview?: boolean;
  /** Marks a Finance (or other) cross-module link on Overview only. */
  externalModule?: string;
  /** When set, Overview/sub-nav may show a "Feature off" badge. */
  requiresFeatureFlag?: string;
  /** Platform-operator only. */
  platformOnly?: boolean;
};

export type SettingsNavGroup = {
  id: SettingsNavGroupId;
  label: string;
  platformOnly?: boolean;
  items: SettingsNavItem[];
};

/**
 * Platform / operator tooling (bulk create tenants) needs a separate platform-admin login.
 * Hide the nav entry from regular tenant admins; show it only when a platform-admin
 * session token is present, or the signed-in role name looks like a platform operator.
 */
export function canSeeBulkTenantOnboarding(roleName: string | null | undefined): boolean {
  const role = (roleName || "").trim().toLowerCase();
  if (role.includes("platform") || role === "operator") return true;
  try {
    return Boolean(sessionStorage.getItem(PLATFORM_ADMIN_TOKEN_KEY));
  } catch {
    return false;
  }
}

export const SETTINGS_NAV_GROUPS: SettingsNavGroup[] = [
  {
    id: "company",
    label: "Company",
    items: [
      {
        to: "/app/settings",
        label: "Overview",
        description: "Central hub for tenant administration and subscription.",
        exact: true,
        showInOverview: false,
      },
      {
        to: "/app/settings/config",
        label: "Configuration",
        description: "Feature switches, setup presets, and module toggles.",
      },
      {
        to: "/app/settings/tenant",
        label: "Tenant Profile",
        description: "Company name, domain, logo, tenant type, and commission defaults.",
      },
      {
        to: "/app/settings/currency",
        label: "Currency",
        description: "Multi-currency exchange rates and effective dates.",
      },
      {
        to: "/app/settings/pricing",
        label: "Pricing & Billing",
        description: "Current plan, seat usage, upgrades, and invoices.",
      },
      {
        to: "/app/settings/cheque-templates",
        label: "Cheque Templates",
        description: "Print templates for payment voucher cheques.",
      },
      {
        to: "/app/settings/statutory-compliance",
        label: "Statutory Compliance",
        description: "VAT/VDS/TDS rates, bonded warehouse, and payroll statutory.",
      },
      {
        to: "/app/accounts/accounting-periods",
        label: "Accounting Periods",
        description: "Open and close accounting periods for voucher posting.",
        showInSubNav: false,
        showInOverview: true,
        externalModule: "Finance",
      },
    ],
  },
  {
    id: "access",
    label: "Access & Security",
    items: [
      {
        to: "/app/settings/users",
        label: "Users",
        description: "Create and invite staff, assign roles, and sign out devices.",
      },
      {
        to: "/app/settings/roles",
        label: "Roles & Permissions",
        description: "Define roles, module permissions, and governance toggles.",
      },
      {
        to: "/app/settings/my-permissions",
        label: "My Permissions",
        description: "Read-only summary of your effective role and module keys.",
      },
      {
        to: "/app/settings/external-access",
        label: "External Access",
        description: "Customer, financier, and supplier portals and portal audit.",
      },
      {
        to: "/app/settings/outbound-webhooks",
        label: "Outbound Webhooks",
        description: "Register webhook URLs and event subscriptions.",
        requiresFeatureFlag: "outbound_webhooks_v1",
      },
    ],
  },
  {
    id: "data",
    label: "Data & Activity",
    items: [
      {
        to: "/app/settings/activity-logs",
        label: "Activity & Sessions",
        description: "Business activity log, system audit trail, and login sessions.",
        matchPaths: ["/app/settings/activity-logs", "/app/settings/audit"],
      },
      {
        to: "/app/settings/data-import",
        label: "Data Import",
        description: "CSV/Excel migration templates with dry-run validation.",
      },
      {
        to: "/app/settings/backup",
        label: "Backup & Restore",
        description: "Trigger backups, review history, data export, and offboarding.",
      },
    ],
  },
  {
    id: "platform",
    label: "Platform",
    platformOnly: true,
    items: [
      {
        to: "/app/settings/bulk-tenant-onboarding",
        label: "Bulk Tenant Onboarding",
        description: "Batch-create factory tenants with generated company codes.",
        platformOnly: true,
      },
    ],
  },
];

function normalizePath(pathname: string): string {
  return pathname.endsWith("/") && pathname.length > 1 ? pathname.slice(0, -1) : pathname;
}

export function isSettingsLinkActive(pathname: string, item: SettingsNavItem): boolean {
  const norm = normalizePath(pathname);
  if (item.exact || item.to === "/app/settings") {
    return norm === item.to;
  }
  if (item.matchPaths?.some((p) => norm === p || norm.startsWith(`${p}/`))) {
    return true;
  }
  return norm === item.to || norm.startsWith(`${item.to}/`);
}

export function getVisibleSettingsGroups(opts: {
  roleName?: string | null;
}): SettingsNavGroup[] {
  const showPlatform = canSeeBulkTenantOnboarding(opts.roleName);
  return SETTINGS_NAV_GROUPS.filter((g) => (g.platformOnly ? showPlatform : true)).map((g) => ({
    ...g,
    items: g.items.filter((item) => (item.platformOnly ? showPlatform : true)),
  }));
}

/** Group that owns the current path (defaults to Company for Overview). */
export function getActiveSettingsGroup(
  pathname: string,
  groups: SettingsNavGroup[],
): SettingsNavGroup {
  const norm = normalizePath(pathname);
  for (const group of groups) {
    for (const item of group.items) {
      if (isSettingsLinkActive(norm, item)) return group;
    }
  }
  const fallback = groups.find((g) => g.id === "company") ?? groups[0];
  if (!fallback) {
    throw new Error("settingsNavConfig: no navigation groups available");
  }
  return fallback;
}

export function getSubNavItems(group: SettingsNavGroup): SettingsNavItem[] {
  return group.items.filter((item) => item.showInSubNav !== false);
}

export function getOverviewItems(groups: SettingsNavGroup[]): Array<{
  group: SettingsNavGroup;
  items: SettingsNavItem[];
}> {
  return groups
    .map((group) => ({
      group,
      items: group.items.filter((item) => item.showInOverview !== false && item.to !== "/app/settings"),
    }))
    .filter((entry) => entry.items.length > 0);
}

/** Default landing route when a group pill is clicked. */
export function getGroupDefaultRoute(group: SettingsNavGroup): string {
  const sub = getSubNavItems(group);
  if (group.id === "company") {
    return "/app/settings";
  }
  return sub[0]?.to ?? group.items[0]?.to ?? "/app/settings";
}

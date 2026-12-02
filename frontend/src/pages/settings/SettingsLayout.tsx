import { Link, Outlet, useLocation } from "react-router-dom";
import { PLATFORM_ADMIN_TOKEN_KEY } from "@/api/authStorage";
import { useAuth } from "@/context/AuthContext";

/** Settings overview is `/app/settings` only — deeper paths must not highlight it. */
function isSettingsNavActive(pathname: string, to: string) {
  const norm = pathname.endsWith("/") && pathname.length > 1 ? pathname.slice(0, -1) : pathname;
  if (to === "/app/settings") {
    return norm === "/app/settings";
  }
  return norm === to || norm.startsWith(`${to}/`);
}

type SettingsNavLink = { to: string; label: string };
type SettingsNavGroup = { id: string; label: string; links: SettingsNavLink[] };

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

const BASE_GROUPS: SettingsNavGroup[] = [
  {
    id: "company",
    label: "Company",
    links: [
      { to: "/app/settings", label: "Overview" },
      { to: "/app/settings/config", label: "Configuration" },
      { to: "/app/settings/tenant", label: "Tenant" },
      { to: "/app/settings/currency", label: "Currency" },
      { to: "/app/accounts/accounting-periods", label: "Accounting periods" },
      { to: "/app/settings/pricing", label: "Pricing" },
      { to: "/app/settings/cheque-templates", label: "Cheque templates" },
      { to: "/app/settings/statutory-compliance", label: "Statutory compliance" },
    ],
  },
  {
    id: "access",
    label: "Access",
    links: [
      { to: "/app/settings/users", label: "Users" },
      { to: "/app/settings/roles", label: "Roles" },
      { to: "/app/settings/my-permissions", label: "My permissions" },
      { to: "/app/settings/external-access", label: "External access" },
      { to: "/app/settings/outbound-webhooks", label: "Outbound webhooks" },
    ],
  },
  {
    id: "data",
    label: "Data",
    links: [
      { to: "/app/settings/activity-logs", label: "User Activity & Sessions" },
      { to: "/app/settings/audit", label: "System Audit Log" },
      { to: "/app/settings/data-import", label: "Data import" },
      { to: "/app/settings/backup", label: "Backup & Restore" },
    ],
  },
];

const ADVANCED_BULK_LINK: SettingsNavLink = {
  to: "/app/settings/bulk-tenant-onboarding",
  label: "Bulk tenant onboarding",
};

export function SettingsLayout() {
  const location = useLocation();
  const { me } = useAuth();
  const showBulk = canSeeBulkTenantOnboarding(me?.role_name);

  const groups: SettingsNavGroup[] = showBulk
    ? [
        ...BASE_GROUPS,
        { id: "advanced", label: "Advanced", links: [ADVANCED_BULK_LINK] },
      ]
    : BASE_GROUPS;

  return (
    <div className="min-w-0 space-y-4">
      <h1 className="text-xl font-semibold tracking-tight text-text-primary">Settings</h1>
      <nav className="space-y-3 border-b border-border-subtle pb-3" aria-label="Settings sections">
        {groups.map((group) => (
          <div key={group.id} className="space-y-1.5">
            <p className="text-[11px] font-semibold uppercase tracking-wide text-text-muted">{group.label}</p>
            <div className="flex flex-wrap gap-x-4 gap-y-2">
              {group.links.map(({ to, label }) => {
                const active = isSettingsNavActive(location.pathname, to);
                return (
                  <Link
                    key={to}
                    to={to}
                    className={`text-sm no-underline transition-colors ${
                      active
                        ? "font-semibold text-text-primary"
                        : "font-normal text-text-muted hover:text-text-secondary"
                    }`}
                  >
                    {label}
                  </Link>
                );
              })}
            </div>
          </div>
        ))}
      </nav>
      <Outlet />
    </div>
  );
}

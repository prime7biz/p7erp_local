import { Outlet, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "@/context/AuthContext";
import {
  getActiveSettingsGroup,
  getGroupDefaultRoute,
  getSubNavItems,
  getVisibleSettingsGroups,
  isSettingsLinkActive,
} from "./settingsNavConfig";
import { SettingsTabs } from "./components/SettingsTabs";

export function SettingsLayout() {
  const location = useLocation();
  const navigate = useNavigate();
  const { me } = useAuth();
  const groups = getVisibleSettingsGroups({ roleName: me?.role_name });
  const activeGroup = getActiveSettingsGroup(location.pathname, groups);
  const subNavItems = getSubNavItems(activeGroup);
  const isOverview = location.pathname.replace(/\/$/, "") === "/app/settings";

  return (
    <div className="min-w-0 space-y-4">
      <div className="rounded-xl border border-border bg-surface-raised">
        <nav aria-label="Settings groups" className="flex flex-wrap items-center gap-2 border-b border-border-subtle px-3 py-2">
          <span className="mr-1 text-[11px] font-semibold uppercase tracking-wide text-text-muted">Settings</span>
          {groups.map((group) => {
            const selected = group.id === activeGroup.id;
            return (
              <button
                key={group.id}
                type="button"
                aria-current={selected ? "true" : undefined}
                onClick={() => navigate(getGroupDefaultRoute(group))}
                className={`rounded-lg px-3 py-1.5 text-sm transition-colors ${
                  selected
                    ? "bg-brand-primary/10 font-semibold text-brand-primary"
                    : "text-text-secondary hover:bg-surface-subtle hover:text-text-primary"
                }`}
              >
                {group.label}
              </button>
            );
          })}
        </nav>

        {!isOverview ? (
          <SettingsTabs
            ariaLabel="Settings pages"
            activeId={
              subNavItems.find((item) => isSettingsLinkActive(location.pathname, item))?.to ??
              subNavItems[0]?.to
            }
            items={subNavItems.map((item) => ({
              id: item.to,
              label: item.label,
              href: item.to,
              badge:
                item.requiresFeatureFlag && me?.feature_flags?.[item.requiresFeatureFlag] !== true
                  ? "Feature off"
                  : undefined,
            }))}
          />
        ) : null}
      </div>
      <Outlet />
    </div>
  );
}

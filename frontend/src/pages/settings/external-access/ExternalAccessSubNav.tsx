import { useLocation } from "react-router-dom";
import { SettingsTabs, type SettingsTabItem } from "@/pages/settings/components/SettingsTabs";

const BASE = "/app/settings/external-access";

const ITEMS: SettingsTabItem[] = [
  { id: "overview", label: "Overview", href: BASE },
  { id: "customers", label: "Customers", href: `${BASE}/customers` },
  { id: "financiers", label: "Financiers", href: `${BASE}/financiers` },
  { id: "suppliers", label: "Suppliers", href: `${BASE}/suppliers` },
  { id: "audit", label: "Audit", href: `${BASE}/audit` },
];

function activeIdFor(pathname: string): string {
  const path = pathname.replace(/\/+$/, "");
  const hit = ITEMS.find((i) => i.id !== "overview" && path.startsWith(i.href as string));
  return hit?.id ?? "overview";
}

/** Shared sub-navigation for the External Access settings pages. */
export function ExternalAccessSubNav() {
  const { pathname } = useLocation();
  return <SettingsTabs items={ITEMS} activeId={activeIdFor(pathname)} ariaLabel="External access sections" className="mb-4" />;
}

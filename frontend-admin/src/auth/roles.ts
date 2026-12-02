/**
 * Platform admin roles (five roles from Milestone 2).
 * The role is only stored here; what each role may do comes from the API (`capabilities`).
 */
export const ADMIN_ROLES = [
  { value: "super_admin", label: "Super Admin" },
  { value: "developer", label: "Developer" },
  { value: "accounts", label: "Accounts" },
  { value: "support_engineer", label: "Support Engineer" },
  { value: "sales", label: "Sales" },
] as const;

export type AdminRoleValue = (typeof ADMIN_ROLES)[number]["value"];

/** Older role names that may still be stored. Shown with a friendly label until migrated. */
const LEGACY_ROLE_LABELS: Record<string, string> = {
  support_agent: "Support Agent (old)",
  billing_admin: "Billing Admin (old)",
};

export function isCurrentAdminRole(role: string): boolean {
  return ADMIN_ROLES.some((r) => r.value === role.toLowerCase());
}

export function adminRoleLabel(role: string): string {
  const key = role.toLowerCase();
  const hit = ADMIN_ROLES.find((r) => r.value === key);
  if (hit) return hit.label;
  return LEGACY_ROLE_LABELS[key] ?? role.replace(/_/g, " ");
}
/**
 * Hostname helpers for company login URLs — kept free of auth/API imports so
 * `apiBase.ts` can use them without circular dependencies.
 */

const EXCLUDED_LABELS = new Set(["www", "platform"]);

/** Base domain for company hosts (env override or prime7erp.com). */
export function companyLoginBaseDomain(override?: string): string {
  if (override?.trim()) return override.trim().toLowerCase().replace(/^\./, "");
  const fromEnv =
    typeof import.meta !== "undefined"
      ? (import.meta.env?.VITE_COMPANY_LOGIN_BASE_DOMAIN as string | undefined)?.trim()
      : undefined;
  return (fromEnv || "prime7erp.com").toLowerCase().replace(/^\./, "");
}

function hostnameWithoutPort(hostname: string): string {
  const raw = (hostname || "").trim().toLowerCase();
  if (!raw || raw.startsWith("[")) return raw;
  const idx = raw.lastIndexOf(":");
  if (idx > 0 && /^\d+$/.test(raw.slice(idx + 1))) return raw.slice(0, idx);
  return raw;
}

/**
 * Heuristic only: hostname looks like `{slug}.{base}` (not apex / www / platform / multi-level).
 * Never treat this alone as company shell branding — call resolve for that.
 */
export function isLikelyCompanyLoginHost(hostname: string, baseDomain?: string): boolean {
  const hostNoPort = hostnameWithoutPort(hostname);
  if (!hostNoPort) return false;
  const base = companyLoginBaseDomain(baseDomain);
  if (hostNoPort === base || hostNoPort === `www.${base}` || hostNoPort === `platform.${base}`) return false;
  const suffix = `.${base}`;
  if (!hostNoPort.endsWith(suffix)) return false;
  const label = hostNoPort.slice(0, -suffix.length);
  if (!label || label.includes(".")) return false;
  if (EXCLUDED_LABELS.has(label)) return false;
  return true;
}

/**
 * Company login URL helpers (Milestone 3): personal hosts like `{slug}.prime7erp.com`.
 * Kill-switch is server-side — branding / marketing strip only after resolve succeeds.
 */
import { clearInternalSessionStorage } from "@/api/authStorage";
import { companyLoginBaseDomain, isLikelyCompanyLoginHost } from "@/lib/companyLoginHost";

export { companyLoginBaseDomain, isLikelyCompanyLoginHost };

const SLUG_RE = /^[a-z0-9](?:[a-z0-9-]{1,38}[a-z0-9])?$/;
const STRIP_CORP = /\b(ltd|limited|pvt|private|inc|incorporated|llc|plc|co|company|corp|corporation|gmbh|sarl|bv)\b/gi;
const NON_ALNUM = /[^a-z0-9]+/g;

export type CompanyLoginHandoff = { host: string; code: string };

export type TokenResponseWithHandoff = {
  access_token?: string;
  handoff?: CompanyLoginHandoff | null;
};

/** Clear apex internal JWT storage without navigating (before handoff redirect). */
export function clearApexAuthBeforeHandoff(): void {
  clearInternalSessionStorage();
}

/** Navigate to the company host handoff page (fragment carries the one-time code). */
export function navigateToHandoff(host: string, code: string): void {
  const cleanHost = (host || "").trim().replace(/^https?:\/\//i, "").replace(/\/$/, "");
  const url = `https://${cleanHost}/auth/handoff#code=${encodeURIComponent(code)}`;
  window.location.replace(url);
}

/**
 * If the login/invite response includes handoff, clear apex auth and navigate.
 * Caller must NOT call setAuth when this returns true.
 */
export function applyHandoffIfPresent(tokenResponse: TokenResponseWithHandoff | null | undefined): boolean {
  const h = tokenResponse?.handoff;
  if (!h?.host?.trim() || !h?.code?.trim()) return false;
  clearApexAuthBeforeHandoff();
  navigateToHandoff(h.host.trim(), h.code.trim());
  return true;
}

/** Paths that stay reachable on a resolved company host (everything else → /login). */
export function isCompanyHostAllowedPath(pathname: string): boolean {
  const p = pathname || "/";
  if (p === "/login" || p === "/forgot-password" || p === "/reset-password" || p === "/accept-invite") {
    return true;
  }
  if (p.startsWith("/auth/handoff")) return true;
  if (p.startsWith("/app")) return true;
  if (p.startsWith("/portal")) return true;
  if (p.startsWith("/verify")) return true;
  return false;
}

export function normalizeLoginSlug(raw: string): string {
  let s = (raw || "").trim().toLowerCase();
  s = s.replace(NON_ALNUM, "-").replace(/-{2,}/g, "-").replace(/^-|-$/g, "");
  return s;
}

export function isValidLoginSlugFormat(slug: string): boolean {
  if (!slug || slug.length < 3 || slug.length > 40) return false;
  return SLUG_RE.test(slug);
}

/** Mirror backend suggest_from_company_name (first word → compounds → first-2…). */
export function suggestSlugFromCompanyName(name: string, limit = 5): string[] {
  const cleaned = (name || "").replace(STRIP_CORP, " ");
  const words = cleaned
    .toLowerCase()
    .split(/[^a-z0-9]+/)
    .filter(Boolean);
  if (!words.length) return [];
  const candidates: string[] = [];
  for (let n = 1; n <= Math.min(3, words.length); n++) {
    candidates.push(words.slice(0, n).join("-"));
  }
  const base = words[0];
  for (let i = 2; i < 10; i++) candidates.push(`${base}-${i}`);
  const out: string[] = [];
  const seen = new Set<string>();
  for (const c of candidates) {
    const n = normalizeLoginSlug(c);
    if (!n || seen.has(n) || !isValidLoginSlugFormat(n)) continue;
    seen.add(n);
    out.push(n);
    if (out.length >= limit) break;
  }
  return out;
}

export function parseHandoffCodeFromHash(hash: string): string | null {
  const raw = (hash || "").replace(/^#/, "");
  if (!raw) return null;
  const params = new URLSearchParams(raw.includes("=") ? raw : `code=${raw}`);
  const code = (params.get("code") || "").trim();
  return code || null;
}

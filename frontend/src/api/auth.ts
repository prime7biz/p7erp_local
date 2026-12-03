/**
 * Sign-in related API calls used by the app shell (AuthContext, login pages).
 * Also merged into `api` in `api/client.ts`, so `api.me()` / `api.login()` still work.
 */
import { API_BASE } from "@/api/apiBase";
import { request, requestPublic, getTenantId, getToken } from "@/api/core";
import type { MeResponse, ResolveTenantResponse, TokenResponse } from "@/api/models";

export const LOGOUT_TIMEOUT_MS = 4000;

export const authApi = {
  /**
   * End the session on the server so a copied token stops working (lost or shared phone).
   * Never throws and gives up after a few seconds, so signing out still works offline.
   * Plain fetch on purpose: `request` would redirect to /login on a 401.
   */
  async logout(timeoutMs = LOGOUT_TIMEOUT_MS): Promise<void> {
    const token = getToken();
    if (!token) return;
    const tid = getTenantId();
    const headers: Record<string, string> = { Authorization: `Bearer ${token}` };
    if (tid) headers["X-Tenant-Id"] = tid;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
      await fetch(`${API_BASE}/api/v1/auth/logout`, { method: "POST", headers, signal: controller.signal });
    } catch {
      /* offline or timed out: the token still expires on its own */
    } finally {
      clearTimeout(timer);
    }
  },
  /** Reference-style: companyCode + username + password. Or tenant_id + email + password. */
  async login(params: {
    company_code?: string;
    tenant_id?: number;
    username?: string;
    email?: string;
    login_as?: string;
    password: string;
  }): Promise<TokenResponse> {
    const { company_code, tenant_id, username, email, login_as, password } = params;
    // Send only non-empty fields so backend accepts company_code + username + password (no 422)
    const body: Record<string, unknown> = { password };
    if (company_code?.trim()) body.company_code = company_code.trim();
    if (tenant_id != null && Number.isFinite(tenant_id)) body.tenant_id = tenant_id;
    if (username?.trim()) body.username = username.trim();
    if (email?.trim()) body.email = email.trim();
    if (login_as?.trim()) body.login_as = login_as.trim().toLowerCase();
    const res = await request<TokenResponse>("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify(body),
      tenantId: tenant_id ?? undefined,
      /** Avoid sending a previous session's X-Tenant-Id while switching company codes. */
      omitTenantHeader: true,
    });
    return res;
  },
  async resolveTenant(company_code: string): Promise<ResolveTenantResponse> {
    return requestPublic<ResolveTenantResponse>("/api/v1/auth/resolve-tenant", {
      method: "POST",
      body: JSON.stringify({ company_code: company_code.trim() }),
    });
  },
  async acceptStaffInvite(data: {
    token: string;
    password: string;
    first_name?: string | null;
    last_name?: string | null;
  }): Promise<TokenResponse> {
    return requestPublic<TokenResponse>("/api/v1/auth/accept-staff-invite", {
      method: "POST",
      body: JSON.stringify({
        token: data.token.trim(),
        password: data.password,
        first_name: data.first_name?.trim() || undefined,
        last_name: data.last_name?.trim() || undefined,
      }),
    });
  },
  async me(): Promise<MeResponse> {
    const tid = getTenantId();
    if (!tid) throw new Error("No tenant");
    return request<MeResponse>("/api/v1/auth/me", { tenantId: Number(tid) });
  },
  /** Exchange a one-time handoff code on the company slug host (no nested handoff in response). */
  async redeemHandoff(code: string): Promise<TokenResponse> {
    return requestPublic<TokenResponse>("/api/v1/auth/handoff/redeem", {
      method: "POST",
      body: JSON.stringify({ code: code.trim() }),
    });
  },
};

export type SubdomainCheckStatus = "available" | "taken" | "reserved" | "invalid";

export type SubdomainCheckResponse = {
  status: SubdomainCheckStatus;
  suggestions?: string[] | null;
};

export type SubdomainResolveResponse = {
  tenant_name: string;
  logo_url?: string | null;
};

export type CompanyLoginSettingsResponse = {
  login_subdomain: string | null;
  host: string | null;
  enabled: boolean;
};

/** Public subdomain helpers (Milestone 3). Kill-switch off → resolve 404 / check invalid. */
export const companyLoginApi = {
  async checkSubdomain(slug: string): Promise<SubdomainCheckResponse> {
    const q = encodeURIComponent(slug.trim());
    return requestPublic<SubdomainCheckResponse>(`/api/v1/public/subdomains/check?slug=${q}`);
  },
  async resolveSubdomain(): Promise<SubdomainResolveResponse> {
    return requestPublic<SubdomainResolveResponse>("/api/v1/public/subdomains/resolve");
  },
  async getCompanyLoginSettings(): Promise<CompanyLoginSettingsResponse> {
    return request<CompanyLoginSettingsResponse>("/api/v1/settings/company-login");
  },
  async updateCompanyLoginSlug(login_subdomain: string): Promise<CompanyLoginSettingsResponse> {
    return request<CompanyLoginSettingsResponse>("/api/v1/settings/company-login", {
      method: "PUT",
      body: JSON.stringify({ login_subdomain: login_subdomain.trim().toLowerCase() }),
    });
  },
};

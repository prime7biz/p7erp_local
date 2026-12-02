/**
 * Freemium Milestone 2 API calls: legal pack, invoice PDF, data export, offboarding.
 * Paths match the live backend routers (billing_catalog / tenant_data_export / admin offboarding).
 */
import { request, requestBlob, requestPublic } from "@/api/core";

/* ---------- Legal pack (public, used on signup) ---------- */

export interface LegalPackResponse {
  country_code?: string | null;
  country_region?: string | null;
  pack_region: string;
  pack_version?: string | null;
  country_pack_approved?: boolean;
  signup_blocked: boolean;
  dpa_e_accept_allowed: boolean;
  message?: string | null;
}

export async function getLegalPack(countryCode: string): Promise<LegalPackResponse> {
  const q = new URLSearchParams({ country_code: countryCode });
  return requestPublic<LegalPackResponse>(`/api/v1/public/legal-packs/status?${q.toString()}`);
}

/* ---------- Billing invoices (Settings -> Pricing) ---------- */

export interface SettingsInvoiceRow {
  id: number;
  invoice_number?: string | null;
  status: string;
  currency?: string | null;
  amount?: string | null;
  total?: string | null;
  billing_cycle?: string | null;
  issued_at?: string | null;
  created_at?: string | null;
}

export async function listSettingsInvoices(): Promise<SettingsInvoiceRow[]> {
  const res = await request<{ items: SettingsInvoiceRow[] }>("/api/v1/settings/billing/invoices");
  return res.items ?? [];
}

export function downloadSettingsInvoicePdf(invoiceId: number): Promise<Blob> {
  return requestBlob(`/api/v1/settings/billing/invoices/${invoiceId}/pdf`);
}

/* ---------- Data export (Settings -> Backup & Restore) ---------- */

export interface DataExportJob {
  id: number;
  status: string; // pending | running | ready | failed | expired
  file_name?: string | null;
  byte_size?: number | null;
  include_hr_sensitive?: boolean;
  error_message?: string | null;
  expires_at?: string | null;
  created_at?: string | null;
  ready?: boolean;
}

export async function listDataExports(): Promise<DataExportJob[]> {
  const res = await request<{ items: DataExportJob[] }>("/api/v1/settings/data-exports");
  return res.items ?? [];
}

/** Server decides HR-sensitive inclusion from the caller's permissions; password re-entry required. */
export function requestDataExport(body: { password: string }): Promise<DataExportJob> {
  return request<DataExportJob>("/api/v1/settings/data-exports", {
    method: "POST",
    body: JSON.stringify({ password: body.password }),
  });
}

export function downloadDataExport(jobId: number): Promise<Blob> {
  return requestBlob(`/api/v1/settings/data-exports/${jobId}/download`);
}

/* ---------- Offboarding request ---------- */

export interface OffboardingRequestRow {
  id: number;
  status: string; // pending | approved | rejected | cancelled
  reason?: string | null;
  admin_notes?: string | null;
  created_at?: string | null;
  already_requested?: boolean;
}

export function listOffboardingRequests(): Promise<OffboardingRequestRow[]> {
  return request<{ items: OffboardingRequestRow[] }>("/api/v1/settings/offboarding-requests").then(
    (res) => res.items ?? [],
  );
}

export function createOffboardingRequest(body: {
  password: string;
  company_code: string;
  reason?: string;
}): Promise<OffboardingRequestRow> {
  return request<OffboardingRequestRow>("/api/v1/settings/offboarding-requests", {
    method: "POST",
    body: JSON.stringify({
      password: body.password,
      company_code: body.company_code,
      reason: body.reason,
    }),
  });
}

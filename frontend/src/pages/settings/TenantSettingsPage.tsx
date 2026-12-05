import { useEffect, useState } from "react";
import { api, type CommissionMode, type SettingsConfigUpdate, type TenantType } from "@/api/client";
import { AppPageHeader } from "@/components/app/AppPageHeader";
import { listPageRootClass } from "@/components/app/listPageLayout";
import { SettingsFormSkeleton } from "@/pages/settings/components/SettingsPageSkeleton";

const TENANT_TYPE_OPTIONS: Array<{ value: TenantType; label: string }> = [
  { value: "manufacturer", label: "Manufacturer" },
  { value: "buying_house", label: "Buying House" },
  { value: "both", label: "Both" },
];

const COMMISSION_MODE_OPTIONS: Array<{ value: CommissionMode; label: string }> = [
  { value: "INCLUDE", label: "INCLUDE" },
  { value: "EXCLUDE", label: "EXCLUDE" },
];

export function TenantSettingsPage() {
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [companyCode, setCompanyCode] = useState("");
  const [form, setForm] = useState<SettingsConfigUpdate>({
    company_name: "",
    domain: "",
    logo: "",
    tenant_type: "both",
    default_commission_mode: null,
    country_code: null,
    timezone: null,
  });

  useEffect(() => {
    api
      .getSettingsConfig()
      .then((data) => {
        setCompanyCode(data.company_code ?? "N/A");
        setForm({
          company_name: data.company_name,
          domain: data.domain ?? "",
          logo: data.logo ?? "",
          tenant_type: data.tenant_type,
          default_commission_mode: data.default_commission_mode ?? null,
          country_code: data.country_code ?? null,
          timezone: data.timezone ?? null,
        });
      })
      .catch((e) => setError(e instanceof Error ? e.message : "Failed to load tenant settings"))
      .finally(() => setLoading(false));
  }, []);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError("");
    setSuccess("");
    try {
      const updated = await api.updateSettingsConfig({
        company_name: form.company_name.trim(),
        domain: form.domain?.trim() || null,
        logo: form.logo?.trim() || null,
        tenant_type: form.tenant_type,
        default_commission_mode: form.default_commission_mode ?? null,
        country_code: form.country_code?.trim() || null,
        timezone: form.timezone?.trim() || null,
      });
      setForm({
        company_name: updated.company_name,
        domain: updated.domain ?? "",
        logo: updated.logo ?? "",
        tenant_type: updated.tenant_type,
        default_commission_mode: updated.default_commission_mode ?? null,
        country_code: updated.country_code ?? null,
        timezone: updated.timezone ?? null,
      });
      setSuccess("Tenant settings updated successfully.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to save");
    } finally {
      setSaving(false);
    }
  };

  if (loading) return <SettingsFormSkeleton />;

  return (
    <div className={`${listPageRootClass} max-w-2xl`}>
      <AppPageHeader
        title="Tenant Settings"
        description="Company profile and tenant type for this organization."
      />
      <p className="text-xs text-text-muted">Fields marked with * are mandatory.</p>
      {(error || success) && (
        <div className="space-y-2">
          {error && <div className="rounded border border-status-danger/20 bg-status-danger-subtle px-3 py-2 text-sm text-status-danger-foreground">{error}</div>}
          {success && <div className="rounded border border-status-success/20 bg-status-success-subtle px-3 py-2 text-sm text-status-success-foreground">{success}</div>}
        </div>
      )}
      <form onSubmit={handleSave} className="rounded-xl border border-border bg-surface-raised p-6 space-y-4">
        <div>
          <label className="block text-sm font-medium text-text-secondary mb-1">Company code</label>
          <p className="text-text-primary font-mono">{companyCode}</p>
          <p className="text-xs text-text-muted mt-0.5">Read-only; used for login.</p>
        </div>
        <div>
          <label className="block text-sm font-medium text-text-secondary mb-1">Company name *</label>
          <input
            type="text"
            value={form.company_name}
            onChange={(e) => setForm((f) => ({ ...f, company_name: e.target.value }))}
            className="w-full rounded border border-border px-3 py-2 text-sm"
            required
          />
        </div>
        <div>
          <label className="block text-sm font-medium text-text-secondary mb-1">Domain (optional)</label>
          <input
            type="text"
            value={form.domain ?? ""}
            onChange={(e) => setForm((f) => ({ ...f, domain: e.target.value || null }))}
            className="w-full rounded border border-border px-3 py-2 text-sm"
          />
        </div>
        <div>
          <label className="block text-sm font-medium text-text-secondary mb-1">Tenant type</label>
          <select
            value={form.tenant_type}
            onChange={(e) => setForm((f) => ({ ...f, tenant_type: e.target.value as TenantType }))}
            className="w-full rounded border border-border px-3 py-2 text-sm"
          >
            {TENANT_TYPE_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>{o.label}</option>
            ))}
          </select>
        </div>
        <div>
          <label className="block text-sm font-medium text-text-secondary mb-1">
            Default commission mode
          </label>
          <select
            value={form.default_commission_mode ?? ""}
            onChange={(e) =>
              setForm((f) => ({
                ...f,
                default_commission_mode: (e.target.value || null) as CommissionMode | null,
              }))
            }
            className="w-full rounded border border-border px-3 py-2 text-sm"
          >
            <option value="">No default</option>
            {COMMISSION_MODE_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
          <p className="mt-1 text-xs text-text-muted">
            Used as fallback on inquiry/quotation create when no customer link commission is set.
          </p>
        </div>
        <div>
          <label className="block text-sm font-medium text-text-secondary mb-1">Country code (ISO)</label>
          <input
            type="text"
            value={form.country_code ?? ""}
            onChange={(e) => setForm((f) => ({ ...f, country_code: e.target.value || null }))}
            className="w-full rounded border border-border px-3 py-2 text-sm uppercase max-w-[120px]"
            placeholder="e.g. BD"
            maxLength={4}
          />
          <p className="mt-1 text-xs text-text-muted">Used for public holiday import and factory calendar (e.g. BD, US).</p>
        </div>
        <div>
          <label className="block text-sm font-medium text-text-secondary mb-1">Timezone (IANA)</label>
          <input
            type="text"
            value={form.timezone ?? ""}
            onChange={(e) => setForm((f) => ({ ...f, timezone: e.target.value || null }))}
            className="w-full rounded border border-border px-3 py-2 text-sm"
            placeholder="e.g. Asia/Dhaka"
            maxLength={64}
          />
        </div>
        <button
          type="submit"
          disabled={saving}
          className="rounded-lg bg-brand-primary px-4 py-2 text-sm font-semibold text-brand-primary-foreground disabled:opacity-50"
        >
          {saving ? "Saving…" : "Save changes"}
        </button>
      </form>
    </div>
  );
}

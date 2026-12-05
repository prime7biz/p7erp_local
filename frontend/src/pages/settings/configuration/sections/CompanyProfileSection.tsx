import type { SettingsConfigUpdate, TenantType } from "@/api/client";
import { FEATURE_PRESETS, type FeaturePreset } from "../../featurePresets";
import { GenericFlagSection, type SectionProps } from "./GenericFlagSection";

const TENANT_TYPE_OPTIONS: Array<{ value: TenantType; label: string }> = [
  { value: "manufacturer", label: "Manufacturer" },
  { value: "buying_house", label: "Buying House" },
  { value: "both", label: "Both" },
];

const inputClass = "w-full rounded-lg border border-border px-3 py-2 text-sm";
const labelClass = "mb-1 block text-sm font-medium text-text-secondary";

type Props = SectionProps & {
  companyCode: string;
  form: SettingsConfigUpdate;
  onFormChange: (patch: Partial<SettingsConfigUpdate>) => void;
  onApplyPreset: (preset: FeaturePreset) => void;
};

/** Company details, recommended-setup presets, and the company-level switches. */
export function CompanyProfileSection({ companyCode, form, onFormChange, onApplyPreset, ...rest }: Props) {
  return (
    <div className="space-y-4">
      <div className="rounded border border-border bg-surface-subtle px-3 py-2 text-sm text-text-secondary">
        Company code: <span className="font-semibold">{companyCode}</span>
      </div>
      <p className="text-xs text-text-muted">Fields marked with ** are mandatory.</p>

      <div className="grid gap-4 md:grid-cols-2">
        <div>
          <label htmlFor="cfg-company-name" className={labelClass}>Company name **</label>
          <input
            id="cfg-company-name"
            value={form.company_name}
            onChange={(e) => onFormChange({ company_name: e.target.value })}
            className={inputClass}
            required
          />
        </div>
        <div>
          <label htmlFor="cfg-domain" className={labelClass}>Domain (optional)</label>
          <input
            id="cfg-domain"
            value={form.domain ?? ""}
            onChange={(e) => onFormChange({ domain: e.target.value })}
            className={inputClass}
            placeholder="example.com"
          />
        </div>
        <div>
          <label htmlFor="cfg-logo" className={labelClass}>Logo URL (optional)</label>
          <input
            id="cfg-logo"
            value={form.logo ?? ""}
            onChange={(e) => onFormChange({ logo: e.target.value })}
            className={inputClass}
            placeholder="https://..."
          />
        </div>
        <div>
          <label htmlFor="cfg-tenant-type" className={labelClass}>Tenant type</label>
          <select
            id="cfg-tenant-type"
            value={form.tenant_type}
            onChange={(e) => onFormChange({ tenant_type: e.target.value as TenantType })}
            className={inputClass}
          >
            {TENANT_TYPE_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>{o.label}</option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor="cfg-country" className={labelClass}>Country code (ISO)</label>
          <input
            id="cfg-country"
            value={form.country_code ?? ""}
            onChange={(e) => onFormChange({ country_code: e.target.value || null })}
            className="w-full max-w-[140px] rounded-lg border border-border px-3 py-2 text-sm uppercase"
            placeholder="e.g. BD"
            maxLength={4}
          />
          <p className="mt-1 text-xs text-text-muted">Used for factory calendar public holiday import.</p>
        </div>
        <div>
          <label htmlFor="cfg-timezone" className={labelClass}>Timezone (IANA)</label>
          <input
            id="cfg-timezone"
            value={form.timezone ?? ""}
            onChange={(e) => onFormChange({ timezone: e.target.value || null })}
            className={inputClass}
            placeholder="e.g. Asia/Dhaka"
            maxLength={64}
          />
        </div>
      </div>

      <div className="space-y-3 rounded-lg border border-border bg-surface-subtle p-3">
        <div>
          <p className="text-sm font-medium text-text-primary">Recommended setup</p>
          <p className="mt-0.5 text-xs text-text-muted">
            One click turns on a curated set of existing switches. Other switches stay as they are. Review the list, then click
            Save configuration.
          </p>
        </div>
        <div className="grid gap-2 sm:grid-cols-3">
          {FEATURE_PRESETS.map((preset) => (
            <button
              key={preset.id}
              type="button"
              className="rounded-lg border border-border-strong bg-surface-raised px-3 py-2 text-left hover:border-brand-primary/40 hover:bg-brand-primary/5"
              onClick={() => onApplyPreset(preset)}
            >
              <span className="block text-sm font-medium text-text-primary">{preset.title}</span>
              <span className="mt-0.5 block text-[11px] text-text-muted">{preset.description}</span>
              <span className="mt-1 block text-[10px] text-text-muted">
                Turns on {preset.enableFlags.length} switch{preset.enableFlags.length === 1 ? "" : "es"}
              </span>
            </button>
          ))}
        </div>
      </div>

      <GenericFlagSection section="company-profile" {...rest} />
    </div>
  );
}

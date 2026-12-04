import { useEffect, useState } from "react";
import { api, type SettingsConfigUpdate, type TenantType } from "@/api/client";
import { useAuth } from "@/context/AuthContext";
import { SalaryTdsSwitch } from "@/components/hr/workspace/SalaryTdsSwitch";
import {
  FEATURE_TIER_LABEL,
  hiddenEnabledCount,
  readStoredTier,
  storeTier,
  tierVisible,
  type FeatureTier,
} from "./featureTiers";
import { FEATURE_PRESETS, applyFeaturePreset, type FeaturePreset } from "./featurePresets";
import { TechnicalKeyDisclosure } from "./TechnicalKeyDisclosure";
import { FinanceArApDueSourceField } from "../../components/finance/settings/FinanceArApDueSourceField";
import { AuthorityCutoverPanel } from "@/components/authority/AuthorityCutoverPanel";

const TENANT_TYPE_OPTIONS: Array<{ value: TenantType; label: string }> = [
  { value: "manufacturer", label: "Manufacturer" },
  { value: "buying_house", label: "Buying House" },
  { value: "both", label: "Both" },
];

export function ConfigurationPage() {
  const { refetch: refetchMe } = useAuth();
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [companyCode, setCompanyCode] = useState("");
  const [featureFlags, setFeatureFlags] = useState<Record<string, boolean | string | number | null>>({});
  const [featureTier, setFeatureTier] = useState<FeatureTier>(readStoredTier);
  const showTier = (section: FeatureTier) => tierVisible(section, featureTier);
  const hiddenOn = hiddenEnabledCount(featureFlags, featureTier);
  const [form, setForm] = useState<SettingsConfigUpdate>({
    company_name: "",
    domain: "",
    logo: "",
    tenant_type: "both",
    country_code: null,
    timezone: null,
  });

  useEffect(() => {
    api
      .getSettingsConfig()
      .then((data) => {
        setCompanyCode(data.company_code ?? "N/A");
        setFeatureFlags(
          data.feature_flags && typeof data.feature_flags === "object" && !Array.isArray(data.feature_flags)
            ? { ...data.feature_flags }
            : {},
        );
        setForm({
          company_name: data.company_name,
          domain: data.domain ?? "",
          logo: data.logo ?? "",
          tenant_type: data.tenant_type,
          country_code: data.country_code ?? null,
          timezone: data.timezone ?? null,
        });
      })
      .catch((e) => setError(e instanceof Error ? e.message : "Failed to load settings"))
      .finally(() => setLoading(false));
  }, []);

  function applyPreset(preset: FeaturePreset) {
    setFeatureFlags((prev) => applyFeaturePreset(prev, preset));
    setSuccess(
      `Applied “${preset.title}” in this form (${preset.enableFlags.length} switches on). Click Save configuration to keep the change.`,
    );
    setError("");
    // Reveal More so the newly enabled advanced switches are visible.
    if (featureTier === "essential") {
      setFeatureTier("more");
      storeTier("more");
    }
  }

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
        feature_flags: { ...featureFlags },
        country_code: form.country_code?.trim() || null,
        timezone: form.timezone?.trim() || null,
      });
      setFeatureFlags(
        updated.feature_flags && typeof updated.feature_flags === "object" && !Array.isArray(updated.feature_flags)
          ? { ...updated.feature_flags }
          : {},
      );
      setForm({
        company_name: updated.company_name,
        domain: updated.domain ?? "",
        logo: updated.logo ?? "",
        tenant_type: updated.tenant_type,
        country_code: updated.country_code ?? null,
        timezone: updated.timezone ?? null,
      });
      await refetchMe();
      setSuccess("Configuration updated successfully.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to save settings");
    } finally {
      setSaving(false);
    }
  };

  if (loading) return <p>Loading configuration...</p>;

  return (
    <div className="space-y-4 max-w-2xl">
      <div>
        <h2 className="text-xl font-bold text-text-primary">Configuration</h2>
        <p className="text-sm text-text-secondary">
          Update basic company settings for this tenant.
        </p>
        <p className="text-xs text-text-muted mt-1">Fields marked with ** are mandatory.</p>
      </div>

      {(error || success) && (
        <div className="space-y-2">
          {error && <div className="rounded border border-status-danger/20 bg-status-danger-subtle px-3 py-2 text-sm text-status-danger-foreground">{error}</div>}
          {success && <div className="rounded border border-status-success/20 bg-status-success-subtle px-3 py-2 text-sm text-status-success-foreground">{success}</div>}
        </div>
      )}

      <div className="rounded border border-border bg-surface-subtle px-3 py-2 text-sm text-text-secondary">
        Company code: <span className="font-semibold">{companyCode}</span>
      </div>

      <form onSubmit={handleSave} className="space-y-4 rounded-xl border border-border bg-surface-raised p-4">
        <div>
          <label className="mb-1 block text-sm font-medium text-text-secondary">Company name **</label>
          <input
            value={form.company_name}
            onChange={(e) => setForm((prev) => ({ ...prev, company_name: e.target.value }))}
            className="w-full rounded-lg border border-border px-3 py-2 text-sm"
            required
          />
        </div>

        <div>
          <label className="mb-1 block text-sm font-medium text-text-secondary">Domain (optional)</label>
          <input
            value={form.domain ?? ""}
            onChange={(e) => setForm((prev) => ({ ...prev, domain: e.target.value }))}
            className="w-full rounded-lg border border-border px-3 py-2 text-sm"
            placeholder="example.com"
          />
        </div>

        <div>
          <label className="mb-1 block text-sm font-medium text-text-secondary">Logo URL (optional)</label>
          <input
            value={form.logo ?? ""}
            onChange={(e) => setForm((prev) => ({ ...prev, logo: e.target.value }))}
            className="w-full rounded-lg border border-border px-3 py-2 text-sm"
            placeholder="https://..."
          />
        </div>

        <div>
          <label className="mb-1 block text-sm font-medium text-text-secondary">Tenant type</label>
          <select
            value={form.tenant_type}
            onChange={(e) =>
              setForm((prev) => ({ ...prev, tenant_type: e.target.value as TenantType }))
            }
            className="w-full rounded-lg border border-border px-3 py-2 text-sm"
          >
            {TENANT_TYPE_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label className="mb-1 block text-sm font-medium text-text-secondary">Country code (ISO)</label>
          <input
            value={form.country_code ?? ""}
            onChange={(e) => setForm((prev) => ({ ...prev, country_code: e.target.value || null }))}
            className="w-full max-w-[140px] rounded-lg border border-border px-3 py-2 text-sm uppercase"
            placeholder="e.g. BD"
            maxLength={4}
          />
          <p className="mt-1 text-xs text-text-muted">Used for factory calendar public holiday import.</p>
        </div>

        <div>
          <label className="mb-1 block text-sm font-medium text-text-secondary">Timezone (IANA)</label>
          <input
            value={form.timezone ?? ""}
            onChange={(e) => setForm((prev) => ({ ...prev, timezone: e.target.value || null }))}
            className="w-full rounded-lg border border-border px-3 py-2 text-sm"
            placeholder="e.g. Asia/Dhaka"
            maxLength={64}
          />
        </div>

        <div className="space-y-2 rounded-lg border border-brand-primary/30 bg-brand-primary/5 p-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-sm font-medium text-text-primary">Show company features</span>
            <div role="radiogroup" aria-label="Feature level" className="inline-flex rounded-lg border border-border-strong bg-surface-raised p-0.5">
              {(Object.keys(FEATURE_TIER_LABEL) as FeatureTier[]).map((t) => (
                <button
                  key={t}
                  type="button"
                  role="radio"
                  aria-checked={featureTier === t}
                  className={`rounded-md px-3 py-1 text-xs font-medium ${featureTier === t ? "bg-brand-primary text-brand-primary-foreground" : "text-text-secondary hover:bg-surface-subtle"}`}
                  onClick={() => {
                    setFeatureTier(t);
                    storeTier(t);
                  }}
                >
                  {FEATURE_TIER_LABEL[t]}
                </button>
              ))}
            </div>
          </div>
          <p className="text-xs text-text-muted">
            Like Tally's F11: start with the essentials and reveal advanced modules when you need them. Hidden switches keep their
            settings.
            {hiddenOn > 0 ? (
              <span className="ml-1 font-medium text-status-warning-foreground">
                {hiddenOn} switch{hiddenOn === 1 ? " is" : "es are"} on in hidden sections.
              </span>
            ) : null}
          </p>
        </div>

        <div className="rounded-lg border border-border bg-surface-subtle p-3 space-y-3">
          <div>
            <p className="text-sm font-medium text-text-primary">Recommended setup</p>
            <p className="mt-0.5 text-xs text-text-muted">
              One click turns on a curated set of existing switches. Other switches stay as they are. Review the list,
              then click Save configuration below.
            </p>
          </div>
          <div className="grid gap-2 sm:grid-cols-3">
            {FEATURE_PRESETS.map((preset) => (
              <button
                key={preset.id}
                type="button"
                className="rounded-lg border border-border-strong bg-surface-raised px-3 py-2 text-left hover:border-brand-primary/40 hover:bg-brand-primary/5"
                onClick={() => applyPreset(preset)}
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

        <div className="rounded-lg border border-border bg-surface-subtle p-3" hidden={!showTier("more")}>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.require_master_contract_for_rm === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  require_master_contract_for_rm: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Require master sales contract before buying fabric / trims</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                When on, purchase orders and goods receipts tied to an order (or a BTB LC without a master contract) are
                blocked until the order is linked to a master sales contract, or the BTB LC is linked to one. Recommended
                for bank-financed jobs.
              </span>
              <TechnicalKeyDisclosure flagKey="require_master_contract_for_rm" />
            </span>
          </label>
        </div>

        <div className="rounded-lg border border-border bg-surface-subtle p-3">
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.trade_enabled !== false}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  trade_enabled: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Enable Trade module</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                When unchecked, Trade Cases, Trade dashboard, Logistics, and trade reports are hidden for this tenant
                (requires <code className="rounded bg-surface-raised px-1">buying_house</code> or{" "}
                <code className="rounded bg-surface-raised px-1">both</code> tenant type). Leave checked for default
                behaviour.
              </span>
            </span>
          </label>
        </div>

        <div className="rounded-lg border border-border bg-surface-subtle p-3">
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.public_document_verification_enabled === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  public_document_verification_enabled: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Public document verification (QR codes)</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                When enabled, anyone who scans the QR code on a printed voucher, delivery challan, gate pass, GRN,
                material issue, process order or warehouse transfer sees a &quot;Genuine document&quot; page without
                signing in. It shows your company name, document type and number, date, status and the amount (or
                quantity). When off, scans show &quot;Not found&quot;. Proforma invoice QR codes are always public.
              </span>
            </span>
          </label>
        </div>

        <div className="rounded-lg border border-border bg-surface-subtle p-3" hidden={!showTier("more")}>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.knitting_enabled === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  knitting_enabled: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Enable Knitting module</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                When checked, Manufacturing shows <strong>Knitting</strong> (hub page), APIs open, charge rates/work orders
                are available. Turn off for tenants without an in‑house knitting unit. Keep <strong>Knitting</strong> in{" "}
                <strong>Production setup → optional units</strong> enabled for machines and hourly capture.
              </span>
            </span>
          </label>
        </div>

        <div className="rounded-lg border border-border bg-surface-subtle p-3 space-y-2" hidden={!showTier("more")}>
          <p className="text-xs font-medium text-text-primary">Production Control Center (advanced)</p>
          {(
            [
              {
                key: "prod_control_center_v1",
                title: "Production Control Center hub",
                help: "Order readiness, sewing floor board and finishing funnel in one place. Off by default.",
              },
              {
                key: "tna_auto_plan_v1",
                title: "Smart TNA re-planning",
                help: "Rebuilds the follow-up calendar from working days and warns when the critical path slips. Off by default.",
              },
              {
                key: "mfg_machine_match_v1",
                title: "Machine match & line swap board",
                help: "Compares the operation bulletin to each line’s machines and suggests swaps. Needs Production Control Center or Manufacturing Intelligence + Integrated Planning. Plan-swap still needs Integrated Planning. Off by default.",
              },
              {
                key: "cutting_loss_control_v1",
                title: "Cutting loss control",
                help: "Tracks CAD/marker process loss and compares planned vs actual fabric use. Off by default.",
              },
              {
                key: "floor_live_monitor_v1",
                title: "Live sewing floor board",
                help: "Hourly output plus defect (DHU) and right-first-time (RFT) on the floor board. Off by default.",
              },
              {
                key: "finishing_stage_wip_v1",
                title: "Finishing & packing WIP by stage",
                help: "Stage-by-stage work-in-progress ledger for finishing and packing. Off by default.",
              },
            ] as const
          ).map((item) => (
            <label key={item.key} className="flex items-start gap-3 text-sm text-text-secondary">
              <input
                type="checkbox"
                className="mt-1 rounded border-border-strong"
                checked={featureFlags[item.key] === true}
                onChange={(e) =>
                  setFeatureFlags((prev) => ({
                    ...prev,
                    [item.key]: e.target.checked,
                  }))
                }
              />
              <span>
                <span className="font-medium text-text-primary">{item.title}</span>
                <span className="mt-0.5 block text-xs text-text-muted">{item.help}</span>
                <TechnicalKeyDisclosure flagKey={item.key} />
              </span>
            </label>
          ))}
        </div>

        <div className="rounded-lg border border-border bg-surface-subtle p-3" hidden={!showTier("more")}>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.inbound_job_work_v1 === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  inbound_job_work_v1: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Enable Inbound Job Work (CMT)</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                When checked, Manufacturing shows <strong>Inbound Job Work</strong> for contracts where another factory
                supplies materials and you charge one CM rate on delivered pieces. Materials stay quantity-only (no stock
                valuation). Off by default.
              </span>
            </span>
          </label>
        </div>

        <div className="rounded-lg border border-border bg-surface-subtle p-3" hidden={!showTier("more")}>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.inquiry_workbench_v1 === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  inquiry_workbench_v1: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Enable Inquiry Workbench</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                When checked, Sales → Inquiries uses the 5-step workbench (product specs, technical files, readiness
                checklist, related records). Classic inquiry screens stay available when this is off. Off by default.
              </span>
            </span>
          </label>
        </div>

        <div className="rounded-lg border border-border bg-surface-subtle p-3" hidden={!showTier("more")}>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.quotation_costing_accuracy_v1 === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  quotation_costing_accuracy_v1: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Enable accurate dozen-first quotation costing</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                When checked, new and edited quotations are costed per dozen (12 pcs) and quoted per piece, with
                material wastage %, three CM methods (SMV + CPM, line output, direct CM), a Margin-on-FOB option and a
                server-checked price. Quotations saved before this stay unchanged until you convert them. If you turn
                this off later, quotations already saved this way become read-only. Off by default.
              </span>
            </span>
          </label>
        </div>

        <div className="rounded-lg border border-border bg-surface-subtle p-3" hidden={!showTier("more")}>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.structured_tech_pack_v1 === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  structured_tech_pack_v1: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Enable structured Tech Pack</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                When checked, Merchandising can author versioned style tech packs (POM measurements, construction
                notes, attachment metadata) and export a multi-section PDF. Off by default.
              </span>
            </span>
          </label>
        </div>

        <div className="rounded-lg border border-border bg-surface-subtle p-3" hidden={!showTier("more")}>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.outbound_webhooks_v1 === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  outbound_webhooks_v1: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Enable outbound webhooks</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                When checked, Settings → Outbound webhooks can register HTTPS endpoints that receive HMAC-signed
                events (order confirmed, BOM frozen, PO issued, GRN posted, voucher posted, shipment dispatched).
                Off by default.
              </span>
            </span>
          </label>
        </div>

        <div className="rounded-lg border border-border bg-surface-subtle p-3" hidden={!showTier("more")}>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.material_control_hub_v1 === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  material_control_hub_v1: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Enable Material Control hub</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                When checked, Inventory shows <strong>Material Control</strong> with today&apos;s action queue, style
                control sheet, and lot genealogy. Read-only hub for Phase 1. Off by default.
              </span>
            </span>
          </label>
        </div>

        <div className="rounded-lg border border-border bg-surface-subtle p-3 space-y-2" hidden={!showTier("more")}>
          <p className="text-xs font-medium text-text-primary">Raw material control (advanced)</p>
          {(
            [
              {
                key: "material_inbound_v2",
                title: "Style tags, reuse-before-buy & soft BTB warnings",
                help: "Warns before buying when stock can be reused, and soft-warns on BTB cover.",
              },
              {
                key: "material_alloc_ud_v1",
                title: "Allocate stock layers & UD event log",
                help: "Assigns FIFO stock layers to styles/orders and records bond/UD material events.",
              },
              {
                key: "material_conversion_v1",
                title: "Leftover return & gate/challan class chain",
                help: "Return leftover rolls and enforce gate-pass / challan classification steps.",
              },
              {
                key: "material_physical_v1",
                title: "Physical count & job-work bond transfer",
                help: "Physical inventory counts, bond transfers for job work, and principal claims.",
              },
              {
                key: "material_returns_v1",
                title: "Return to vendor / exchange documents",
                help: "RTV and exchange documents for defective or excess material.",
              },
              {
                key: "material_budget_plan_v1",
                title: "Material budget, leak watchlist & roll shade",
                help: "Budget plans, leak watchlists, and roll/shade tracking.",
              },
              {
                key: "material_landed_cost_v1",
                title: "Landed cost on goods receipts",
                help: "Spreads freight and duty onto GRN stock cost layers.",
              },
              {
                key: "material_commitment_block_v1",
                title: "Hard BTB / master-contract commitment blocks",
                help: "Blocks buying when BTB or master-contract commitment is over the limit. Use only after live sign-off.",
              },
            ] as const
          ).map((item) => (
            <label key={item.key} className="flex items-start gap-3 text-sm text-text-secondary">
              <input
                type="checkbox"
                className="mt-1 rounded border-border-strong"
                checked={featureFlags[item.key] === true}
                onChange={(e) =>
                  setFeatureFlags((prev) => ({
                    ...prev,
                    [item.key]: e.target.checked,
                  }))
                }
              />
              <span>
                <span className="font-medium text-text-primary">{item.title}</span>
                <span className="mt-0.5 block text-xs text-text-muted">{item.help}</span>
                <TechnicalKeyDisclosure flagKey={item.key} />
              </span>
            </label>
          ))}
        </div>

        <div className="rounded-lg border border-border bg-surface-subtle p-3 space-y-3" hidden={!showTier("more")}>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.control_tower_enabled === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  control_tower_enabled: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Enable Operations Control Tower</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                Shows the <strong>Operations → Control Tower</strong> screen and allows related read APIs (order grid,
                master LC snapshot, capacity heatmap, finance exposure). Off by default during rollout.
              </span>
            </span>
          </label>
          {(
            [
              {
                key: "manufacturing_intelligence_v1",
                title: "Manufacturing intelligence (read-only)",
                help: "Adds capacity, line loading, readiness and delivery-risk panels to the Control Tower; it never changes orders, plans or stock.",
              },
              {
                key: "planning_math_v2",
                title: "Corrected planning maths preview",
                help: "Shows corrected capacity and delivery dates beside the current formula; the existing planning screens keep using the current formula.",
              },
              {
                key: "mfg_order_bom_readiness_v2",
                title: "Readiness uses the order BOM",
                help: "Judges material readiness from the order's own BOM instead of the style BOM estimate.",
              },
              {
                key: "mfg_material_allocation_v1",
                title: "Material allocation (hold stock for orders)",
                help: "Adds a Materials tab: preview, then confirm holds on stock and links to open purchase orders per order. Holds are advisory and never post stock or accounts. Needs Manufacturing intelligence on.",
              },
              {
                key: "mfg_integrated_planning_v1",
                title: "Integrated planning (plan changes, tentative demand, people & machines)",
                help: "Adds tabs to propose and approve line booking changes, book inquiry / quotation demand as soft load, and assign people and machines to lines. Needs Manufacturing intelligence on.",
              },
              {
                key: "mfg_plan_four_eyes",
                title: "Four-eyes approval for plan changes",
                help: "The person who proposes a plan change cannot approve it. Needs at least 2 active users who can approve plans (admin / manager or the plan approval permission; when role permissions are enforced, managers also need the plan view and approval permissions).",
              },
              {
                key: "mfg_cost_intelligence_v1",
                title: "Order cost at completion (Cost & cash tab)",
                help: "Adds a Cost & cash tab with each confirmed order's estimated cost at completion and margin. Read-only estimates, never posted to the accounts. Money is visible only to admin / manager or roles with finance access plus the MIS report view. Needs Manufacturing intelligence on.",
              },
              {
                key: "mfg_financial_readiness_v1",
                title: "Cash requirement forecast (Cost & cash tab)",
                help: "Adds a weekly cash requirement forecast (payments out, export receipts in, financing gap) to the Cost & cash tab. Read-only forecast, never posted to the accounts. Money is visible only to admin / manager or roles with finance access plus the MIS report view. Needs Manufacturing intelligence on.",
              },
              {
                key: "mfg_predictive_intelligence_v1",
                title: "Predictions (delivery forecasts, line efficiency, bottlenecks)",
                help: "Adds a Predictions tab: likely / safe / worst-case delivery dates, on-time probability, line efficiency from history, supplier lateness, unusual production and daily bottleneck recommendations. Predictions are statistics from your own history and never change plans; accepting a recommendation only records the decision. No money. Needs Manufacturing intelligence on.",
              },
              {
                key: "mfg_predictive_ai_text_v1",
                title: "AI explanations for predictions",
                help: "Adds an Explain button to recommendations. It sends anonymised summaries (codes, dates and percentages; no buyer, employee or supplier names) to the company's approved AI provider; the numbers always come from the statistics. Needs Predictions on.",
              },
              {
                key: "mfg_advanced_planning_v1",
                title: "Forward plan (capacity vs demand, scenarios, scheduler)",
                help: "Adds a Forward plan tab: sewing capacity against confirmed, booked, tentative and forecast work for the next 90-180 days, what-if scenarios, a finance-limited view (with the cash forecast switch and finance access) and, with Integrated planning on, a scheduler that proposes line bookings. Everything is an estimate; a scheduler proposal changes nothing until it is approved in Plan changes. Needs Manufacturing intelligence on.",
              },
            ] as const
          ).map((f) => (
            <label key={f.key} className="flex items-start gap-3 text-sm text-text-secondary">
              <input
                type="checkbox"
                className="mt-1 rounded border-border-strong"
                checked={featureFlags[f.key] === true}
                onChange={(e) =>
                  setFeatureFlags((prev) => ({
                    ...prev,
                    [f.key]: e.target.checked,
                  }))
                }
              />
              <span>
                <span className="font-medium text-text-primary">{f.title}</span>
                <span className="mt-0.5 block text-xs text-text-muted">{f.help}</span>
                <TechnicalKeyDisclosure flagKey={f.key} />
              </span>
            </label>
          ))}
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.auto_line_booking_enabled === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  auto_line_booking_enabled: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Auto-propose line bookings</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                When enabled, the system may create a <strong>DRAFT</strong> sewing-line reservation as orders move
                through the pipeline (requires planning data). Manual planning still works when off.
              </span>
            </span>
          </label>
        </div>

        <div className="rounded-lg border border-border bg-surface-subtle p-3 space-y-3">
          <p className="text-xs font-semibold uppercase tracking-wide text-text-muted">Finance &amp; costing</p>
          <label className="flex flex-col gap-1.5 text-sm text-text-secondary">
            <span className="font-medium text-text-primary">Financial year starts in</span>
            <select
              className="max-w-xs rounded-lg border border-border-strong bg-surface px-3 py-2 text-sm text-text-primary"
              value={Number(featureFlags.fiscal_year_start_month) || 1}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  fiscal_year_start_month: Number(e.target.value),
                }))
              }
            >
              {["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"].map(
                (m, i) => (
                  <option key={m} value={i + 1}>
                    {m}
                    {i === 6 ? " (Bangladesh July–June)" : i === 0 ? " (calendar year)" : ""}
                  </option>
                ),
              )}
            </select>
            <span className="text-xs text-text-muted">
              Trial Balance and Financial Statements show income &amp; expense for this financial year, with earlier years carried
              forward automatically — no year-end closing entry needed. New voucher numbers use this year (e.g. VCH-2026-… from 1 July
              2026). Change it at a year boundary, not in the middle of a year.
            </span>
          </label>
          <label className="flex flex-col gap-1.5 text-sm text-text-secondary">
            <span className="font-medium text-text-primary">VAT BIN (Business Identification Number)</span>
            <input
              className="max-w-xs rounded-lg border border-border-strong bg-surface px-3 py-2 text-sm text-text-primary"
              placeholder="13 digits, e.g. 000123456-0101"
              value={typeof featureFlags.vat_bin === "string" ? featureFlags.vat_bin : ""}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  vat_bin: e.target.value || null,
                }))
              }
            />
            <span className="text-xs text-text-muted">Printed on Mushak 6.3 tax invoices and the 9.1 return summary (Bond &amp; VAT registers).</span>
          </label>
          <label className="flex flex-col gap-1.5 text-sm text-text-secondary">
            <span className="font-medium text-text-primary">Budget enforcement mode</span>
            <select
              className="rounded-lg border border-border-strong bg-surface px-3 py-2 text-sm text-text-primary"
              value={
                typeof featureFlags.budget_enforcement_mode === "string"
                  ? featureFlags.budget_enforcement_mode
                  : "off"
              }
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  budget_enforcement_mode: e.target.value,
                }))
              }
            >
              <option value="off">Off — no checks on voucher post</option>
              <option value="warn">Warn — allow post, show budget warnings</option>
              <option value="block">Block — refuse over-budget posts (override with permission)</option>
            </select>
            <span className="text-xs text-text-muted">
              Applies when posting vouchers that have cost-center lines and a FINAL budget for that month.
              Override requires <code className="text-[11px]">finance.budget_override</code>.
            </span>
          </label>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.auto_post_wip_journal !== false}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  auto_post_wip_journal: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Auto-post WIP journals</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                When on (default), material issue / process-order paths post Inv↔WIP GL journals. Turn off to skip
                WIP auto-posting (production material issues fall back to COGS posting).
              </span>
            </span>
          </label>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.mis_reports_enabled !== false}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  mis_reports_enabled: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Enable MIS reports (fund flow, ratios, comparative)</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                On by default. Read-only financial MIS dashboard, fund flow, ratio analysis, comparative statements,
                and cash scenarios. Turn off to hide sidebar links and return 404 from MIS APIs.
              </span>
            </span>
          </label>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.party_ledger_enabled === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  party_ledger_enabled: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Enable party ledger (bill-wise AR/AP)</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                Tracks customer/vendor bills, FIFO receipt/payment allocation, aging, and interest. Off by default.
                Related flags: <code className="text-[11px]">party_ledger_auto_allocate</code>,{" "}
                <code className="text-[11px]">party_ledger_interest_calc</code>.
              </span>
            </span>
          </label>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.stock_hierarchy_enabled === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  stock_hierarchy_enabled: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Enable stock hierarchy</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                Nested stock groups, godown matrix, multi-price lists, and batch-aware stock transfers. Off by default.
              </span>
            </span>
          </label>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.batch_tracking_enabled === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  batch_tracking_enabled: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Enable batch tracking</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                Auto-create batches on GRN and FIFO allocate on delivery challan when the item has batch tracking on.
                Requires stock hierarchy for full UI. Off by default.
              </span>
            </span>
          </label>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.gst_system_enabled === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  gst_system_enabled: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Enable GST / tax ledger system</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                Tax ledgers, voucher tax preview/apply, and GSTR-1/2/3B. Off by default. Related:{" "}
                <code className="text-[11px]">auto_tax_calculation</code> (default on when GST is enabled).
              </span>
            </span>
          </label>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.auto_tax_calculation !== false}
              disabled={featureFlags.gst_system_enabled !== true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  auto_tax_calculation: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Auto-calculate tax on vouchers</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                When GST is on, attempt to apply tax lines on voucher create/update (best-effort; needs tax ledgers).
              </span>
            </span>
          </label>
        </div>

        <div className="rounded-lg border border-border bg-surface-subtle p-3 space-y-3" hidden={!showTier("more")}>
          <p className="text-xs font-semibold uppercase tracking-wide text-text-muted">Advanced vouchers (Sprint 4)</p>
          {(
            [
              ["credit_debit_note_enabled", "Credit / debit notes", "Create credit and debit notes linked to party bills."],
              ["stock_transfer_voucher_enabled", "Stock transfer vouchers", "Finance vouchers for inter-godown stock moves."],
              ["memorandum_voucher_enabled", "Memorandum vouchers", "Non-book memorandum register and convert to regular."],
              ["optional_voucher_enabled", "Optional vouchers", "Optional vouchers excluded from books until included."],
              ["post_dated_voucher_enabled", "Post-dated vouchers", "Post-dated register and activate-due workflow."],
              ["recurring_voucher_enabled", "Recurring vouchers", "Recurring templates with manual generate and history."],
              ["voucher_class_enabled", "Voucher classes", "Reusable voucher class templates with line prefills."],
              [
                "direct_post_vouchers",
                "Direct posting (save = post)",
                "Tally-style: admins/managers get Save & Post and Post now, which run every approval step in one click (each step still shows in the voucher History). For small teams without a separate checker.",
              ],
            ] as const
          ).map(([key, title, desc]) => (
            <label key={key} className="flex items-start gap-3 text-sm text-text-secondary">
              <input
                type="checkbox"
                className="mt-1 rounded border-border-strong"
                checked={featureFlags[key] === true}
                onChange={(e) =>
                  setFeatureFlags((prev) => ({
                    ...prev,
                    [key]: e.target.checked,
                  }))
                }
              />
              <span>
                <span className="font-medium text-text-primary">{title}</span>
                <span className="mt-0.5 block text-xs text-text-muted">{desc} Off by default.</span>
                <TechnicalKeyDisclosure flagKey={key} />
              </span>
            </label>
          ))}
        </div>

        <div className="rounded-lg border border-border bg-surface-subtle p-3 space-y-3" hidden={!showTier("all")}>
          <p className="text-xs font-semibold uppercase tracking-wide text-text-muted">Tax deducted at source & statutory payroll</p>
          {(
            [
              [
                "tds_system_enabled",
                "Tax deducted at source (TDS)",
                "TDS sections, deductions, Form 26Q/24Q reports, and party TDS assignment.",
              ],
              [
                "statutory_payroll_enabled",
                "Statutory payroll (PF / ESI / PT)",
                "Auto-calculate provident fund, ESI and professional tax on payroll runs.",
              ],
            ] as const
          ).map(([key, title, desc]) => (
            <label key={key} className="flex items-start gap-3 text-sm text-text-secondary">
              <input
                type="checkbox"
                className="mt-1 rounded border-border-strong"
                checked={featureFlags[key] === true}
                onChange={(e) =>
                  setFeatureFlags((prev) => ({
                    ...prev,
                    [key]: e.target.checked,
                  }))
                }
              />
              <span>
                <span className="font-medium text-text-primary">{title}</span>
                <span className="mt-0.5 block text-xs text-text-muted">{desc} Off by default.</span>
                <TechnicalKeyDisclosure flagKey={key} />
              </span>
            </label>
          ))}
        </div>

        <div className="rounded-lg border border-border bg-surface-subtle p-3 space-y-3" hidden={!showTier("more")}>
          <p className="text-xs font-semibold uppercase tracking-wide text-text-muted">Order execution spine</p>
          {(
            [
              [
                "tna_event_sync",
                "TNA event sync",
                "Auto-complete Follow-up TNA milestones from GRN, sample approval, challan, and hourly production.",
              ],
              [
                "require_order_id_on_shop_floor",
                "Require order on shop floor",
                "Hourly production entries must name an order (recommended for on-time delivery tracking).",
              ],
              [
                "line_allocation_confirm_enabled",
                "Confirm line booking updates TNA",
                "When a firm sewing-line booking is confirmed, related follow-up milestones update (also needs TNA event sync).",
              ],
              [
                "sample_approval_gates_for_po",
                "Sample approvals before purchase orders",
                "Block Generate POs from BOM until lab-dip / PP / bulk fabric approval steps are done.",
              ],
              [
                "capa_blocks_challan",
                "Open quality CAPA blocks delivery challan",
                "Refuse a delivery challan while the order still has open manufacturing CAPA records.",
              ],
              [
                "order_color_size_matrix_enabled",
                "Colour / size breakdown on orders",
                "Show a colour × size quantity grid on each order page. Confirmed orders can be redistributed but keep their confirmed total.",
              ],
              [
                "shop_floor_scan_enabled",
                "Shop-floor scan station",
                "Production → Scan station: scan bundles per operation on a tablet; keeps working when Wi-Fi drops and never double-counts a bundle.",
              ],
              [
                "packing_list_cartons_enabled",
                "Carton detail on packing lists",
                "Carton-range × colour × size lines on each packing list, with weights, CBM and the order's left-to-pack balance (uses the order colour/size breakdown when present).",
              ],
              [
                "traceability_enabled",
                "Traceability & certificates",
                "Inventory → Certificates & order trace: GOTS/OEKO-TEX/GRS certificates, fabric lots on cut tickets, and a buyer traceability report per order. Fabric lots need batch tracking (above) on at goods receipt.",
              ],
              [
                "commission_engine_enabled",
                "Commission engine",
                "Export & Import → Commission: commission earned from factories/buyers and paid to agents per shipment, with statements and draft vouchers.",
              ],
              [
                "po_color_size_matrix_enabled",
                "Colour / size breakdown on purchase orders",
                "Purchase order trace view: a colour × size grid per PO line (breakdown only; approved POs must keep the line quantity).",
              ],
              [
                "bd_bond_compliance_enabled",
                "Bangladesh bond & VAT registers",
                "Export & Import → Bond & VAT registers: UD entitlements and utilization, bond register, and Mushak 6.1 / 6.2 style registers with spreadsheet export.",
              ],
              [
                "hr_meal_night_bills_enabled",
                "HR tiffin / dinner / night bills",
                "HR → Allowances & bonuses: daily bills generated from attendance by approved rules, approved by a manager, then paid once in payroll.",
              ],
              [
                "hr_production_bonus_enabled",
                "HR production bonus",
                "HR → Allowances & bonuses: piece-rate, efficiency or target bonus from recorded output, approved before payroll.",
              ],
              [
                "hr_festival_bonus_enabled",
                "HR Eid / festival bonus",
                "HR → Allowances & bonuses: company festival bonus (percentage of basic for employees with one year of service), approved before payroll.",
              ],
            ] as const
          ).map(([key, title, help]) => (
            <label key={key} className="flex items-start gap-3 text-sm text-text-secondary">
              <input
                type="checkbox"
                className="mt-1 rounded border-border-strong"
                checked={featureFlags[key] === true}
                onChange={(e) =>
                  setFeatureFlags((prev) => ({
                    ...prev,
                    [key]: e.target.checked,
                  }))
                }
              />
              <span>
                <span className="font-medium text-text-primary">{title}</span>
                <span className="mt-0.5 block text-xs text-text-muted">{help}</span>
                <TechnicalKeyDisclosure flagKey={key} />
              </span>
            </label>
          ))}
        </div>

        <div className="rounded-lg border border-border bg-surface-subtle p-3 space-y-3" hidden={!showTier("more")}>
          <p className="text-xs font-semibold uppercase tracking-wide text-text-muted">AI &amp; Intelligence</p>
          <p className="text-xs text-text-muted">
            Pilot one company at a time. Follow the AI pilot checklist in Help &amp; Tutorials / docs.
            AI never auto-posts vouchers, goods receipts, payroll, or LC amounts.
          </p>
          {(
            [
              [
                "voucher_entry_assist_enabled",
                "Voucher entry assistant",
                "Hints on voucher create/edit/detail (account suggestions and narration help). Default on unless you turn this off. Never posts for you.",
              ],
              [
                "ai_exception_agents_enabled",
                "AI exception agents",
                "AI Tools → Exception agents: finds overdue TNA actions, expiring LCs and BOM materials not on PO, plus an owner brief. Numbers come from ERP rules; nothing is emailed or assigned until a manager confirms.",
              ],
              [
                "ai_dashboard_cards_enabled",
                "Ask-a-metric dashboard cards",
                "Type a question on the dashboard (e.g. “late orders”) and pin the answer as a card. Answers come only from a fixed list of ERP figures — not free-form AI guesses.",
              ],
              [
                "ai_agent_mode_enabled",
                "AI assistant agent mode",
                "Smarter Ask AI (✦ drawer, Ctrl+K Ask AI, PO/BTB Ask AI chips): looks up orders, stock, production, finance and HR with read-only tools, only what each user may see. Needs AI_AGENT_MODEL on the server; never posts or edits data.",
              ],
              [
                "ai_instant_answer_v1",
                "AI Instant Answer (zero-token KPIs)",
                "When the question matches a known company figure (open orders, stock value, AR/AP due, salary cost, capacity), answer from the Metric Registry with no AI model call — KPI cards only, still filtered by the user's ERP permissions. Off by default.",
              ],
              [
                "ai_spec_cache_v1",
                "AI analytical spec cache (Phase 2)",
                "Remembers the exact same analytical question for a few minutes (Redis, per company and per user permissions) so repeat questions are instant. Never matches by similarity. Off by default.",
              ],
              [
                "ai_analytical_query_v1",
                "AI analytical queries (Phase 2)",
                "Lets the assistant run a checked, read-only query on a known company metric for a period (today, this month, last month…). No SQL; only the fixed metric list. Off by default.",
              ],
              [
                "ai_diagnostic_advisor_v1",
                "AI diagnostic advisor (Phase 2)",
                "Adds 'verified causes', 'co-movements' and clearly labelled 'hypotheses' under analytical answers. Hypotheses never contain invented numbers. Off by default.",
              ],
              [
                "ai_predictive_forecast_v1",
                "AI cash ladder and statistical forecast (Phase 3)",
                "Shows weekly cash buckets labelled committed / scheduled / statistical and lets the daily forecast job write predictions to the accuracy log. Needs the cash requirement switch. Off by default.",
              ],
              [
                "ai_whatif_v1",
                "AI what-if scenarios (Phase 4)",
                "Assistant can try 'what if salary +5%, fabric +10%, efficiency -3%, 2 days delay' on numbers you give it. Results are marked Hypothetical and nothing is saved. Off by default.",
              ],
              [
                "ai_ortools_v1",
                "AI bounded optimizer (Phase 4)",
                "Advice-only allocation of a quantity across lines with capacity limits (needs OR-Tools on the server). Nothing is saved. Off by default.",
              ],
              [
                "ai_proactive_monitors_v1",
                "AI proactive monitors (Phase 5)",
                "A short, de-duplicated list of production anomalies, cash runway and overdue bills, each with a plain impact sentence. Read-only. Off by default.",
              ],
              [
                "ai_exec_briefing_v1",
                "AI daily briefing (Phase 5)",
                "A role-aware morning summary of key figures and alerts, built only from figures each user may already see. No AI model call. Off by default.",
              ],
              [
                "ai_decision_lifecycle_v1",
                "AI decision cases (Phase 5)",
                "Track an AI-suggested decision through 10 steps (detected to closed). A different person must approve than who proposed. Records status only; never posts or edits ERP data. Off by default.",
              ],
              [
                "ai_token_invoice_v1",
                "AI usage statement and ops summary (Phase 6)",
                "Admin-only monthly AI token usage export (CSV/JSON, billable vs non-billable) and an AI ops summary. Nothing is invoiced automatically. Off by default.",
              ],
              [
                "ai_untrusted_tool_data_v1",
                "AI assistant data hardening",
                "Before the AI assistant reads ERP data, it hides bank, identity, salary and payslip fields inside tool results and removes chat control text. Turn on with agent mode; users with permission still see these fields in the ERP screens.",
              ],
              [
                "ai_agent_budget_charge_v1",
                "AI assistant counts toward monthly AI budget",
                "Adds each assistant agent run's token cost (including failed timeouts/step limits that already spent tokens) to the company's monthly AI budget. When the monthly cap is reached, new agent answers stop and the older keyword answers are used instead. Off = agent usage is only recorded for reports.",
              ],
              [
                "completion_forecast_v1",
                "Production completion forecast",
                "Estimates when each line plan and order will finish, from the last two weeks of real daily output, and warns when that is after the shipment date. Read-only: it changes no plan, order or stock. Shows nothing until a line has at least 3 days of output.",
              ],
              [
                "ai_chat_suggestions_v1",
                "AI chat suggestion chips",
                "After an agent answer, show short next-step links (open a record, browse Tutorials, or open Automation to propose a draft). Chat still cannot post or approve; drafts need a separate confirm.",
              ],
              [
                "ai_chat_response_cache_v1",
                "AI chat response cache",
                "Reuse the same natural-language rewrite for an identical draft answer for a short time (Redis when available). Saves model calls. Does not cache agent multi-tool answers. Turn off if answers must always be freshly regenerated.",
              ],
              [
                "ai_chat_streaming_v1",
                "AI chat streaming",
                "After the assistant finishes, send the answer in small chunks so the drawer feels faster. Uses the same secure chat path; does not change what is saved.",
              ],
              [
                "ai_tenant_knowledge_upload_v1",
                "Tenant knowledge upload",
                "Let admins paste or upload company SOPs (.txt/.md/.pdf) into AI Tools so Document Q&A can search them. Only your company can see them. Off by default. Uploads are virus-scanned when HR_CLAMAV_HOST is set; embedding runs in the background.",
              ],
              [
                "ai_unified_tool_registry_v1",
                "Unified AI tool registry (MCP)",
                "MCP write tools (inquiry, voucher, GRN preview) must match the shared ErpToolSpec list. Off = older dual maps. Does not enable real posting by itself.",
              ],
              [
                "mcp_tenant_readonly_v1",
                "Authenticated MCP read tools",
                "When on, signed-in MCP / WebMCP callers can use the curated read-only ERP tool allowlist (search, dashboard, quotations, inventory, production for manufacturers). Off = only legacy semantic search / metrics MCP tools. Never enables writes.",
              ],
              [
                "mcp_finance_hr_read_v1",
                "MCP finance and HR read tools",
                "Allows finance/HR tools on authenticated MCP when the user also has the matching AI and module permissions. Keep off unless needed. Still read-only.",
              ],
              [
                "webmcp_app_bridge_v1",
                "In-app WebMCP bridge",
                "When the browser supports document.modelContext, register authenticated /mcp tools for the signed-in user (Bearer token). Cloudflare zone WebMCP must still point only at /mcp/public. Off by default.",
              ],
              [
                "ai_l4_draft_inquiry_v1",
                "AI L4 draft inquiry commit",
                "When on, approving an AI sales-inquiry draft can save a real DRAFT inquiry (needs style + customer). Off = simulation only. Never posts vouchers or receives stock. Keep off until you have tested approvals.",
              ],
              [
                "ai_unified_approvals_enabled",
                "Unified AI approvals inbox",
                "AI Tools → Automation → Approvals: one pending list for draft artifacts, governance proposals, and draft actions. Off by default; existing Drafts and Governance tabs stay available either way. Draft actions still need Confirm on the Drafts tab.",
              ],
              [
                "ai_scorecard_nightly_v1",
                "Nightly scorecard digest",
                "Once a day, managers get an in-app note when supplier OTD/QC or (if Buyer AR is on) buyer overdue risk looks high. Off by default. Read-only — no vouchers, stock, or payroll changes.",
              ],
              [
                "btb_cash_coverage_v1",
                "BTB cash coverage alert",
                "Raises an alert when a back-to-back LC payment falls in a week where projected cash goes below zero. Off by default. Also needs Manufacturing Intelligence and its cash forecast switch. Advisory only — no payments or vouchers.",
              ],
              [
                "order_risk_score_enabled",
                "Order risk score & TNA heatmap",
                "Merch control tower: a ranked list of open orders most at risk (overdue TNA milestones and time to delivery), with reasons, plus an overdue TNA heatmap. Off by default. Advisory only.",
              ],
              [
                "start_readiness_alerts_enabled",
                "Material start readiness",
                "Checks each line plan starting within 14 days for material coverage and raises a short-before-start alert. Off by default. Advisory only.",
              ],
              [
                "daily_executive_brief_v1",
                "Daily executive brief",
                "Dashboard AI: a short daily briefing built from counts only. Each bullet links to the detail screen. Off by default. Read-only.",
              ],
              [
                "daily_brief_llm_v1",
                "Daily brief AI wording (optional)",
                "Only with the daily executive brief on. Rewords the briefing only when every number still matches the counts. Off by default.",
              ],
              [
                "dead_stock_actions_v1",
                "Dead-stock action list",
                "Inventory → Stock aging: advisory list of old unused batches. Suggestions only — no stock or GL changes.",
              ],
              [
                "ai_prediction_log_v1",
                "AI prediction log",
                "Store daily delivery-forecast snapshots for accuracy tracking. Off by default. Does not change live forecast screens.",
              ],
              [
                "buyer_ar_scorecard_v1",
                "Buyer AR scorecard",
                "Finance → Reports → Buyer AR Scorecard: ranks buyers by overdue receivable share. Off by default.",
              ],
              [
                "crew_gap_ot_v1",
                "Crew gap & OT advisory",
                "HR → Manpower → Crew gap & OT: planned vs present plus advisory OT hours. Hours only — no payroll money. Off by default.",
              ],
              [
                "trade_document_extract_v1",
                "Trade document AI extract (suggestions)",
                "After a trade document upload, optionally suggest field values from the file. Off by default. Suggestions only — never auto-fills stages or commits documents.",
              ],
              [
                "customer_portal_ai_qa_v1",
                "Customer portal AI Q&A",
                "Customer portal: short answers over buyer-safe order/shipment data only. Off by default. Needs the customer portal on. Never shows other buyers' data or internal costs.",
              ],
            ] as const
          ).map(([key, title, help]) => (
            <label key={key} className="flex items-start gap-3 text-sm text-text-secondary">
              <input
                type="checkbox"
                className="mt-1 rounded border-border-strong"
                checked={
                  key === "voucher_entry_assist_enabled"
                    ? featureFlags[key] !== false
                    : featureFlags[key] === true
                }
                onChange={(e) =>
                  setFeatureFlags((prev) => ({
                    ...prev,
                    [key]: e.target.checked,
                  }))
                }
              />
              <span>
                <span className="font-medium text-text-primary">{title}</span>
                <span className="mt-0.5 block text-xs text-text-muted">{help}</span>
                <TechnicalKeyDisclosure flagKey={key} />
              </span>
            </label>
          ))}
        </div>

        <div className="rounded-lg border border-border bg-surface-subtle p-3 space-y-3" hidden={!showTier("more")}>
          <p className="text-xs font-semibold uppercase tracking-wide text-text-muted">Procurement</p>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.procurement_cs_enabled === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  procurement_cs_enabled: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Requisitions &amp; comparative statement (CS)</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                Inventory → Procurement → Requisitions &amp; CS: purchase requisition → approval → supplier quotations →
                side-by-side comparative statement → select supplier with a recorded reason → create PO. Off by default.
              </span>
            </span>
          </label>
        </div>

        <div className="rounded-lg border border-border bg-surface-subtle p-3 space-y-3" hidden={!showTier("more")}>
          <p className="text-xs font-semibold uppercase tracking-wide text-text-muted">User authority classes</p>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.user_authority_classes_v1 === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  user_authority_classes_v1: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">User authority classes</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                Super Admin + Class 1–4 with per-user modules, Class 1 post-approval on vouchers / gate passes / POs,
                and locked P&amp;L / Balance Sheet. Off by default. Only the company Super Admin can save this switch.
                Run the cutover dry-run and Apply below before turning it on for a pilot company.
              </span>
            </span>
          </label>
          <AuthorityCutoverPanel />
          <p className="pt-2 text-xs font-semibold uppercase tracking-wide text-text-muted">HR class requests (needs authority classes)</p>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.hr_delegation_v1 === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  hr_delegation_v1: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">HR approval delegation</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                Time-boxed Class 1 / Class 2 stand-ins for recommend or approve. Off by default.
              </span>
            </span>
          </label>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.hr_reminders_v1 === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  hr_reminders_v1: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">HR probation / contract reminders</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                Daily alerts and draft confirmation suggestions. Never auto-submits. Off by default.
              </span>
            </span>
          </label>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.hr_analytics_v1 === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  hr_analytics_v1: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">HR analytics</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                Headcount, attrition, leave and pending-approval age (max 366-day window). Off by default.
              </span>
            </span>
          </label>
        </div>

        <div className="rounded-lg border border-border bg-surface-subtle p-3 space-y-3" hidden={!showTier("more")}>
          <p className="text-xs font-semibold uppercase tracking-wide text-text-muted">Phone and tablet</p>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.mobile_ui_v2 === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  mobile_ui_v2: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Simpler mobile layout</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                On phones and tablets: shorter bottom menu (Reports, AI Tools and Settings are left out of the
                More menu but stay reachable through search), card lists instead of wide tables, and one-column
                forms. Desktop is unchanged. Off by default.
              </span>
            </span>
          </label>
        </div>

        <div className="rounded-lg border border-border bg-surface-subtle p-3 space-y-3" hidden={!showTier("more")}>
          <p className="text-xs font-semibold uppercase tracking-wide text-text-muted">Finance navigation</p>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.finance_hubs_v2 === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  finance_hubs_v2: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Finance hubs (compact menu)</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                The Finance menu shows 10 hub links (Finance Home, Vouchers &amp; Payables, Banking, Statements, Reports
                &amp; MIS, Budgets &amp; Cash, Profitability, Tax &amp; Compliance, Loans &amp; Facilities, Finance Setup).
                Each hub shows the existing pages as tabs, and old links open the matching tab. Permissions do not
                change. Off by default.
              </span>
            </span>
          </label>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.finance_statements_v2 === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  finance_statements_v2: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Tally-style statements</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                Adds the new Trial Balance, Balance Sheet, Profit &amp; Loss, monthly Cash Flow and Funds Flow, Ratio
                Analysis and Stock vs Ledger to Finance → Statements, with drill-down, Excel / PDF and print. The old
                reports stay available as &quot;Classic&quot;. Set each account group&apos;s <b>Statement class</b> in
                Account Groups first; groups without one show as Unclassified. Off by default.
              </span>
            </span>
          </label>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.finance_control_tower_v2 === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  finance_control_tower_v2: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Finance Control Tower and GL profitability</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                Finance Home shows a Control Tower of exception cards (GRNs not billed, overdue bills, negative cash and
                stock, budget breaches, vouchers waiting...), and Profitability gets Order P&amp;L and Style / LC / Buyer
                P&amp;L from the posted books. The quotation-based pages stay as &quot;(Quotation)&quot;. Read-only; it
                changes no records. Off by default.
              </span>
            </span>
          </label>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.finance_budget_analytics_v2 === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  finance_budget_analytics_v2: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Budget analytics and expense control</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                Budgets &amp; Cash gets Budget vs Actual by cost centre, account and month with drill-down to vouchers,
                monthly expense analysis and expense-control alerts (80 / 100 / 110% of budget, unusual increases,
                unbudgeted spend, missing cost centre). Read-only; budget enforcement is unchanged. Off by default.
              </span>
            </span>
          </label>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.mgmt_performance_v1 === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  mgmt_performance_v1: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Management performance (income vs expense, break-even)</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                Finance gets a Management Performance page: posted profit, the expected contribution of finished goods,
                the month&apos;s expense forecast against the budget with warnings and an owner → finance → manager
                answer flow, break-even and production / sales targets, and the weekly cash forecast. While on, a FINAL
                budget changes only through an approved budget revision. Writes no vouchers. Off by default.
              </span>
            </span>
          </label>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.kpi_engine_v1 === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  kpi_engine_v1: e.target.checked,
                  ...(e.target.checked ? {} : { kpi_predictive_v1: false }),
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">KPI engine (governed analytics)</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                Enables the KPI registry, executive and role cards, evidence drill-down, and commitment-date history for
                OTIF. Off by default. Does not change voucher posting or stock valuation.
              </span>
            </span>
          </label>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.kpi_predictive_v1 === true}
              disabled={featureFlags.kpi_engine_v1 !== true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  kpi_predictive_v1: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">KPI predictive scores</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                Rule-based early-warning scores (for example order delay risk). Needs the KPI engine. Weights are
                illustrative configuration, not industry benchmarks. Off by default.
              </span>
            </span>
          </label>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.coa_ledger_interest_v1 === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  coa_ledger_interest_v1: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Ledger interest on Asset / Liability accounts</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                Chart of Accounts can activate interest on a loan liability or bank FD ledger (simple or compound,
                fixed amount or yearly rate, monthly or quarterly). A nightly job creates <strong>draft</strong>{" "}
                journals to Interest Expense or Interest Income; finance posts them manually. Ledgers already used by
                Facilities are blocked. Off by default (
                <code className="text-[11px]">coa_ledger_interest_v1</code>).
              </span>
            </span>
          </label>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.finance_sub_ledger_tracking_v1 === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  finance_sub_ledger_tracking_v1: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Sub-account tracking for advances and hand loans</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                One control ledger can track many people (staff advances and non-interest hand loans). Interest-bearing
                loans stay as their own ledgers and may also use bill-wise references. Draft vouchers store the
                reference and it becomes a bill only when the voucher is posted. Off by default (
                <code className="text-[11px]">finance_sub_ledger_tracking_v1</code>).
              </span>
            </span>
          </label>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.finance_ai_insights_v2 === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  finance_ai_insights_v2: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Explain this report (AI)</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                Adds an &quot;Explain this report&quot; button to Finance statements, the Control Tower and budget pages. Read-only;
                every number the AI writes is checked against the calculated report, otherwise the calculated
                explanation is shown. Users also need the AI finance read permission. Off by default.
              </span>
            </span>
          </label>
          <FinanceArApDueSourceField
            value={
              typeof featureFlags.finance_ar_ap_due_source === "string" ? featureFlags.finance_ar_ap_due_source : undefined
            }
            onChange={(next) =>
              setFeatureFlags((prev) => {
                const copy = { ...prev };
                if (next === undefined) delete copy.finance_ar_ap_due_source;
                else copy.finance_ar_ap_due_source = next;
                return copy;
              })
            }
          />
        </div>

        <div className="rounded-lg border border-border bg-surface-subtle p-3 space-y-3" hidden={!showTier("more")}>
          <p className="text-xs font-semibold uppercase tracking-wide text-text-muted">HR payroll</p>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.payroll_auto_calculate_enabled === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  payroll_auto_calculate_enabled: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Payroll auto-calculate</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                Allows applying auto-calculated run lines from employee structure assignments (preview always
                available). Off by default.
              </span>
            </span>
          </label>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.payroll_four_eyes_approval === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  payroll_four_eyes_approval: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Payroll four-eyes approval</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                The person who finalized a payroll run cannot approve it; a second admin or manager must. Needs at
                least 2 active admin or manager users. Applies to admins too. Off by default.
              </span>
            </span>
          </label>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.hr_month_end_attendance_override_v1 === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  hr_month_end_attendance_override_v1: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Month-end attendance override</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                Disaster recovery: per-period sheet to override absent days and OT for payroll. Needs
                user_authority_classes_v1 for Class 3→2→1 workflow when that flag is on. Off by default.
              </span>
            </span>
          </label>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.hr_employee_change_approval === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  hr_employee_change_approval: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Employee change approval (Tier 1 / Tier 2)</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                Any change to an existing employee (information, salary, increment, overtime and allowances, tax
                profile) waits for Tier 1 and then Tier 2 approval before it applies. Give the &quot;Tier 1&quot; and
                &quot;Tier 2&quot; permissions to roles in Settings → Roles first (two different people). New employees
                are not affected. Off by default.
              </span>
            </span>
          </label>
          <label className="flex items-start gap-3 text-sm text-text-secondary">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.manpower_control_v1 === true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  manpower_control_v1: e.target.checked,
                  ...(e.target.checked
                    ? {}
                    : {
                        manpower_quota_enforcement_v1: false,
                        manpower_floor_suggested_v1: false,
                        manpower_smv_panel_v1: false,
                      }),
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Manpower &amp; SMV control</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                Adds the HR Manpower hub: sanctioned strength by department and designation, ratio targets, and later
                organogram, floor suggested headcount and industry vs factory SMV. Off by default.
              </span>
            </span>
          </label>
          <label className="flex items-start gap-3 text-sm text-text-secondary pl-6">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.manpower_quota_enforcement_v1 === true}
              disabled={featureFlags.manpower_control_v1 !== true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  manpower_quota_enforcement_v1: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Block hiring over sanctioned quota</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                Needs Manpower &amp; SMV control on. Over-quota create / reassign / activate is blocked until a
                management exception is approved (Phase 2). Off by default.
              </span>
            </span>
          </label>
          <label className="flex items-start gap-3 text-sm text-text-secondary pl-6">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.manpower_floor_suggested_v1 === true}
              disabled={featureFlags.manpower_control_v1 !== true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  manpower_floor_suggested_v1: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">Floor suggested manpower</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                Needs Manpower &amp; SMV control on. Shows suggested headcount from crew templates and IE line balance
                (Phase 3). Off by default.
              </span>
            </span>
          </label>
          <label className="flex items-start gap-3 text-sm text-text-secondary pl-6">
            <input
              type="checkbox"
              className="mt-1 rounded border-border-strong"
              checked={featureFlags.manpower_smv_panel_v1 === true}
              disabled={featureFlags.manpower_control_v1 !== true}
              onChange={(e) =>
                setFeatureFlags((prev) => ({
                  ...prev,
                  manpower_smv_panel_v1: e.target.checked,
                }))
              }
            />
            <span>
              <span className="font-medium text-text-primary">SMV &amp; ratio panels</span>
              <span className="mt-0.5 block text-xs text-text-muted">
                Needs Manpower &amp; SMV control on. Industry vs factory SMV and ratio KPIs (Phase 5). Off by default.
              </span>
            </span>
          </label>
          <SalaryTdsSwitch />
        </div>

        <div className="rounded-lg border border-border bg-surface-subtle p-3 space-y-3" hidden={!showTier("all")}>
          <p className="text-xs font-semibold uppercase tracking-wide text-text-muted">
            HR compliance / OCR / AI (Sprint H1)
          </p>
          {(
            [
              [
                "compliance_tracking_enabled",
                "Compliance tracking",
                "BSCI / WRAP / SEDEX frameworks, scoring, and audit readiness.",
              ],
              [
                "age_verification_required",
                "Age verification required",
                "Block under-15 hires and require DOB on create / Excel import.",
              ],
              [
                "medical_certificate_tracking_enabled",
                "Medical certificate tracking",
                "Medical records on employees and expiry reminders.",
              ],
              ["ocr_cv_extraction_enabled", "OCR: CV extraction", "AI Onboarding can extract fields from CVs."],
              [
                "ocr_id_extraction_enabled",
                "OCR: ID / birth certificate",
                "AI Onboarding can extract from national ID and birth certificates.",
              ],
              [
                "ocr_medical_extraction_enabled",
                "OCR: Medical certificate",
                "AI Onboarding can extract medical fitness fields.",
              ],
              [
                "auto_document_generation_enabled",
                "Auto document generation",
                "Generate ID cards, letters, age certs, and payslip PDFs.",
              ],
              [
                "hr_onboarding_workspace_v2",
                "Unified employee workspace",
                "Add / edit employees in one tabbed screen with AI autofill, salary set-up, checklist and QR-signed letters.",
              ],
              [
                "ai_attendance_analysis_enabled",
                "AI: Attendance analysis",
                "Show attendance patterns on HR AI Insights.",
              ],
              [
                "ai_turnover_prediction_enabled",
                "AI: Turnover prediction",
                "Show turnover risk scores on HR AI Insights.",
              ],
              [
                "ai_payroll_anomaly_detection_enabled",
                "AI: Payroll anomaly detection",
                "Analyze payroll runs for anomalies on HR AI Insights.",
              ],
              [
                "ai_compliance_risk_prediction_enabled",
                "AI: Compliance risk prediction",
                "Framework readiness risks on HR AI Insights.",
              ],
            ] as const
          ).map(([key, title, help]) => (
            <label key={key} className="flex items-start gap-3 text-sm text-text-secondary">
              <input
                type="checkbox"
                className="mt-1 rounded border-border-strong"
                checked={featureFlags[key] === true}
                onChange={(e) =>
                  setFeatureFlags((prev) => ({
                    ...prev,
                    [key]: e.target.checked,
                  }))
                }
              />
              <span>
                <span className="font-medium text-text-primary">{title}</span>
                <span className="mt-0.5 block text-xs text-text-muted">{help}</span>
                <TechnicalKeyDisclosure flagKey={key} />
              </span>
            </label>
          ))}
        </div>

        <button
          type="submit"
          disabled={saving}
          className="rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-white disabled:opacity-60"
        >
          {saving ? "Saving..." : "Save configuration"}
        </button>
      </form>
    </div>
  );
}


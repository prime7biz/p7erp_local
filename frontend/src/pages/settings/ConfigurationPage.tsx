import { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, type SettingsConfigUpdate } from "@/api/client";
import { useAuth } from "@/context/AuthContext";
import { AppPageHeader } from "@/components/app/AppPageHeader";
import { listPageRootClass } from "@/components/app/listPageLayout";
import { useUnsavedChangesGuard } from "@/hooks/useUnsavedChangesGuard";
import { SalaryTdsSwitch } from "@/components/hr/workspace/SalaryTdsSwitch";
import { AuthorityCutoverPanel } from "@/components/authority/AuthorityCutoverPanel";
import { logApiError } from "@/utils/logApiError";
import {
  FEATURE_TIER_LABEL,
  hiddenEnabledCount,
  readStoredTier,
  storeTier,
  tierVisible,
  type FeatureTier,
} from "./featureTiers";
import { applyFeaturePreset, type FeaturePreset } from "./featurePresets";
import { CONFIG_SECTIONS, flagsInSection } from "./configuration/configCatalog";
import { applyFlagChange, isConfigDirty, isFlagChecked, isFlagDisabled, resolveDeepLink, searchConfigCatalog } from "./configuration/configLogic";
import type { ConfigFlagSpec, ConfigSectionId, FlagMap } from "./configuration/configTypes";
import { ConfigSectionRail } from "./configuration/ConfigSectionRail";
import { ConfigSearchBar } from "./configuration/ConfigSearchBar";
import { ConfigStickySaveBar } from "./configuration/ConfigStickySaveBar";
import { ConfigSwitch } from "./configuration/ConfigSwitch";
import { CompanyProfileSection } from "./configuration/sections/CompanyProfileSection";
import { FinanceCoreSection } from "./configuration/sections/FinanceCoreSection";
import { GenericFlagSection, ImmediateSaveBlock } from "./configuration/sections/GenericFlagSection";

const EMPTY_FORM: SettingsConfigUpdate = {
  company_name: "",
  domain: "",
  logo: "",
  tenant_type: "both",
  country_code: null,
  timezone: null,
};

const TIER_ORDER: FeatureTier[] = ["essential", "more", "all"];

type SettingsConfigData = Awaited<ReturnType<typeof api.getSettingsConfig>>;

function readFlags(raw: unknown): FlagMap {
  return raw && typeof raw === "object" && !Array.isArray(raw) ? { ...(raw as FlagMap) } : {};
}

function readForm(data: SettingsConfigData): SettingsConfigUpdate {
  return {
    company_name: data.company_name,
    domain: data.domain ?? "",
    logo: data.logo ?? "",
    tenant_type: data.tenant_type,
    country_code: data.country_code ?? null,
    timezone: data.timezone ?? null,
  };
}

export function ConfigurationPage() {
  const { refetch: refetchMe } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [companyCode, setCompanyCode] = useState("");
  const [form, setForm] = useState<SettingsConfigUpdate>(EMPTY_FORM);
  const [flags, setFlags] = useState<FlagMap>({});
  const [baseline, setBaseline] = useState<{ form: SettingsConfigUpdate; flags: FlagMap } | null>(null);
  const [storedTier, setStoredTier] = useState<FeatureTier>(readStoredTier);
  const [query, setQuery] = useState("");

  const deep = resolveDeepLink(searchParams);
  // A ?tier= / ?highlight= link only widens the view for this visit; it is never stored.
  const tier: FeatureTier =
    deep.tier && TIER_ORDER.indexOf(deep.tier) > TIER_ORDER.indexOf(storedTier) ? deep.tier : storedTier;

  const dirty = baseline !== null && isConfigDirty(baseline, { form, flags });
  useUnsavedChangesGuard(dirty);

  const load = useCallback(() => {
    setLoading(true);
    setLoadError("");
    api
      .getSettingsConfig()
      .then((data) => {
        const nextForm = readForm(data);
        const nextFlags = readFlags(data.feature_flags);
        setCompanyCode(data.company_code ?? "N/A");
        setForm(nextForm);
        setFlags(nextFlags);
        setBaseline({ form: nextForm, flags: nextFlags });
      })
      .catch((e) => {
        logApiError("ConfigurationPage.load", e);
        setBaseline(null);
        setLoadError(e instanceof Error ? e.message : "Failed to load settings");
      })
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  // Scroll to a ?highlight= switch once the section is on screen.
  useEffect(() => {
    if (loading || !deep.highlight) return;
    const el = document.getElementById(`flag-${deep.highlight}`);
    if (el && typeof el.scrollIntoView === "function") el.scrollIntoView({ block: "center" });
  }, [loading, deep.highlight, deep.section]);

  const onToggle = useCallback((spec: ConfigFlagSpec, checked: boolean) => {
    setFlags((prev) => applyFlagChange(prev, spec, checked));
    setSuccess("");
  }, []);

  const patchFlags = useCallback((patch: (prev: FlagMap) => FlagMap) => {
    setFlags(patch);
    setSuccess("");
  }, []);

  function changeTier(next: FeatureTier) {
    setStoredTier(next);
    storeTier(next);
    if (searchParams.has("tier")) {
      setSearchParams(
        (prev) => {
          const p = new URLSearchParams(prev);
          p.delete("tier");
          return p;
        },
        { replace: true },
      );
    }
  }

  function applyPreset(preset: FeaturePreset) {
    setFlags((prev) => applyFeaturePreset(prev, preset));
    setSuccess(
      `Applied “${preset.title}” in this form (${preset.enableFlags.length} switches on). Click Save configuration to keep the change.`,
    );
    setError("");
    if (storedTier === "essential") changeTier("more");
  }

  async function handleSave() {
    if (!baseline) return; // never save over a failed load
    if (!form.company_name.trim()) {
      setError("Company name is required.");
      return;
    }
    setSaving(true);
    setError("");
    setSuccess("");
    try {
      const updated = await api.updateSettingsConfig({
        company_name: form.company_name.trim(),
        domain: form.domain?.trim() || null,
        logo: form.logo?.trim() || null,
        tenant_type: form.tenant_type,
        feature_flags: { ...flags },
        country_code: form.country_code?.trim() || null,
        timezone: form.timezone?.trim() || null,
      });
      const nextForm = readForm(updated);
      const nextFlags = readFlags(updated.feature_flags);
      setForm(nextForm);
      setFlags(nextFlags);
      setBaseline({ form: nextForm, flags: nextFlags });
      await refetchMe();
      setSuccess("Configuration updated successfully.");
    } catch (e) {
      // Draft stays as typed (still dirty) so nothing is lost.
      setError(e instanceof Error ? e.message : "Failed to save settings");
    } finally {
      setSaving(false);
    }
  }

  function handleDiscard() {
    if (!baseline) return;
    setForm(baseline.form);
    setFlags(baseline.flags);
    setError("");
    setSuccess("");
  }

  const visibleSections = useMemo(
    () =>
      CONFIG_SECTIONS.filter(
        (s) =>
          s.id === "company-profile" ||
          s.id === "finance-core" ||
          flagsInSection(s.id).some((f) => tierVisible(f.tier, tier)),
      ).map((s) => s.id),
    [tier],
  );
  // A deep link may name a section the level hides; show it anyway.
  const active: ConfigSectionId = deep.section;
  const sectionMeta = CONFIG_SECTIONS.find((s) => s.id === active) ?? CONFIG_SECTIONS[0]!;
  const railSections = visibleSections.includes(active) ? visibleSections : [...visibleSections, active];
  const hiddenOn = hiddenEnabledCount(flags, tier);
  const results = useMemo(() => searchConfigCatalog(query), [query]);
  const searching = query.trim().length > 0;

  const sectionProps = { flags, tier, highlight: deep.highlight, onToggle };

  function renderSection() {
    switch (active) {
      case "company-profile":
        return (
          <CompanyProfileSection
            {...sectionProps}
            companyCode={companyCode}
            form={form}
            onFormChange={(patch) => {
              setForm((prev) => ({ ...prev, ...patch }));
              setSuccess("");
            }}
            onApplyPreset={applyPreset}
          />
        );
      case "finance-core":
        return <FinanceCoreSection {...sectionProps} onPatch={patchFlags} />;
      case "hr-payroll-manpower":
        return (
          <GenericFlagSection section={active} {...sectionProps}>
            <ImmediateSaveBlock title="Bangladesh salary income tax (TDS)">
              <SalaryTdsSwitch />
            </ImmediateSaveBlock>
          </GenericFlagSection>
        );
      case "authority-governance":
        return (
          <GenericFlagSection section={active} {...sectionProps}>
            <ImmediateSaveBlock title="Authority cutover">
              <AuthorityCutoverPanel />
            </ImmediateSaveBlock>
          </GenericFlagSection>
        );
      default:
        return <GenericFlagSection section={active} {...sectionProps} />;
    }
  }

  const header = (
    <AppPageHeader
      title="Configuration"
      description="Company settings and feature switches for this tenant."
      actions={
        <div
          role="radiogroup"
          aria-label="Feature level"
          className="inline-flex rounded-lg border border-border-strong bg-surface-raised p-0.5"
        >
          {(Object.keys(FEATURE_TIER_LABEL) as FeatureTier[]).map((t) => (
            <button
              key={t}
              type="button"
              role="radio"
              aria-checked={tier === t}
              className={`rounded-md px-3 py-1 text-xs font-medium ${tier === t ? "bg-brand-primary text-brand-primary-foreground" : "text-text-secondary hover:bg-surface-subtle"}`}
              onClick={() => changeTier(t)}
            >
              {FEATURE_TIER_LABEL[t]}
            </button>
          ))}
        </div>
      }
    />
  );

  if (loading) {
    return (
      <div className={listPageRootClass}>
        {header}
        <p className="text-sm text-text-muted">Loading configuration...</p>
      </div>
    );
  }

  if (loadError) {
    return (
      <div className={listPageRootClass}>
        {header}
        <div className="flex flex-wrap items-center gap-3 rounded border border-status-danger/20 bg-status-danger-subtle px-3 py-2 text-sm text-status-danger-foreground">
          <span>Could not load configuration: {loadError}</span>
          <button
            type="button"
            onClick={load}
            className="rounded-lg border border-status-danger/40 px-3 py-1 text-xs font-medium hover:bg-white/40"
          >
            Retry
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className={listPageRootClass}>
      {header}

      <p className="text-xs text-text-muted">
        Like Tally's F11: start with the essentials and reveal advanced modules when you need them. Hidden switches keep their
        settings.
        {hiddenOn > 0 ? (
          <span className="ml-1 font-medium text-status-warning-foreground">
            {hiddenOn} switch{hiddenOn === 1 ? " is" : "es are"} on in hidden sections.
          </span>
        ) : null}
      </p>

      {(error || success) && (
        <div className="space-y-2">
          {error && (
            <div role="alert" className="rounded border border-status-danger/20 bg-status-danger-subtle px-3 py-2 text-sm text-status-danger-foreground">
              {error}
            </div>
          )}
          {success && (
            <div className="rounded border border-status-success/20 bg-status-success-subtle px-3 py-2 text-sm text-status-success-foreground">
              {success}
            </div>
          )}
        </div>
      )}

      <ConfigSearchBar value={query} onChange={setQuery} />

      <div className="grid gap-4 lg:grid-cols-[220px_minmax(0,1fr)]">
        <ConfigSectionRail active={active} flags={flags} visibleSections={railSections} />

        <div className="min-w-0 space-y-3 rounded-xl border border-border bg-surface-raised p-4">
          {searching ? (
            <div className="space-y-3">
              <p className="text-sm font-medium text-text-primary">
                {results.length} result{results.length === 1 ? "" : "s"} for “{query.trim()}”
              </p>
              {results.length === 0 ? (
                <p className="text-sm text-text-muted">No switch matches. Try another word.</p>
              ) : null}
              {results.map((spec) => {
                const section = CONFIG_SECTIONS.find((s) => s.id === spec.section);
                return (
                  <ConfigSwitch
                    key={spec.key}
                    spec={spec}
                    checked={isFlagChecked(flags, spec)}
                    disabled={isFlagDisabled(flags, spec)}
                    note={`${section?.title ?? spec.section}${tierVisible(spec.tier, tier) ? "" : ` · ${FEATURE_TIER_LABEL[spec.tier]} level`}`}
                    onChange={(checked) => onToggle(spec, checked)}
                  />
                );
              })}
            </div>
          ) : (
            <>
              <div>
                <h3 className="text-base font-semibold text-text-primary">{sectionMeta.title}</h3>
                <p className="text-xs text-text-muted">{sectionMeta.description}</p>
              </div>
              {renderSection()}
            </>
          )}
        </div>
      </div>

      <ConfigStickySaveBar dirty={dirty} saving={saving} disabled={!baseline} onSave={handleSave} onDiscard={handleDiscard} />
    </div>
  );
}

/**
 * Pure helpers for Settings → Configuration (no React), so they are easy to test.
 * NOTE: do not import runtime values from ../featureTiers here (featureTiers imports this file).
 */
import { CONFIG_CATALOG, CONFIG_SECTIONS, FLAG_BY_KEY } from "./configCatalog";
import type { ConfigFlagSpec, ConfigSectionId, FlagMap } from "./configTypes";

export const DEFAULT_SECTION: ConfigSectionId = "company-profile";

/** Old / short names that may appear in ?section= or ?tab= links. */
export const SECTION_ALIASES: Record<string, ConfigSectionId> = {
  company: "company-profile",
  profile: "company-profile",
  merch: "merchandising",
  purchasing: "procurement",
  materials: "material-control",
  "material-control-hub": "material-control",
  production: "production-units",
  units: "production-units",
  "prod-control-center": "production-control-center",
  "control-tower": "control-tower-intelligence",
  intelligence: "control-tower-intelligence",
  mfg: "control-tower-intelligence",
  "execution-spine": "order-execution-spine",
  spine: "order-execution-spine",
  finance: "finance-core",
  vouchers: "finance-advanced-vouchers",
  "finance-v2": "finance-v2-analytics",
  analytics: "finance-v2-analytics",
  ai: "ai-intelligence",
  hr: "hr-payroll-manpower",
  payroll: "hr-payroll-manpower",
  manpower: "hr-payroll-manpower",
  authority: "authority-governance",
  governance: "authority-governance",
  mobile: "mobile-integrations",
  integrations: "mobile-integrations",
  statutory: "statutory-ocr-ai",
  ocr: "statutory-ocr-ai",
};

const SECTION_IDS = new Set<string>(CONFIG_SECTIONS.map((s) => s.id));

export function normalizeSectionId(raw: string | null | undefined): ConfigSectionId | null {
  if (!raw) return null;
  const v = raw.trim().toLowerCase();
  if (SECTION_IDS.has(v)) return v as ConfigSectionId;
  return SECTION_ALIASES[v] ?? null;
}

/** ON/OFF for one switch, honouring strictTrue (missing = off) vs defaultOn (missing = on). */
export function isFlagChecked(flags: Record<string, unknown>, spec: ConfigFlagSpec): boolean {
  const value = flags[spec.key];
  return spec.checkedMode === "defaultOn" ? value !== false : value === true;
}

/** True while the switch this one depends on is still OFF. */
export function isFlagDisabled(flags: Record<string, unknown>, spec: ConfigFlagSpec): boolean {
  if (!spec.dependsOn) return false;
  const parent = FLAG_BY_KEY[spec.dependsOn];
  if (!parent) return false;
  return !isFlagChecked(flags, parent);
}

/** New flag map after toggling one switch (turning off a parent also turns off its `cascadeOff` children). */
export function applyFlagChange(flags: FlagMap, spec: ConfigFlagSpec, checked: boolean): FlagMap {
  const next: FlagMap = { ...flags, [spec.key]: checked };
  if (!checked && spec.cascadeOff) {
    for (const child of spec.cascadeOff) next[child] = false;
  }
  return next;
}

/** Case-insensitive search over title, help, key and keywords. Every word must match. */
export function searchConfigCatalog(query: string, catalog: ConfigFlagSpec[] = CONFIG_CATALOG): ConfigFlagSpec[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length === 0) return [];
  return catalog.filter((spec) => {
    const hay = [spec.title, spec.help, spec.key, spec.key.replace(/_/g, " "), ...(spec.keywords ?? [])]
      .join(" ")
      .toLowerCase();
    return words.every((w) => hay.includes(w));
  });
}

export type DeepLink = {
  section: ConfigSectionId;
  highlight: string | null;
  /** Visit-only tier to show (never saved). */
  tier: "essential" | "more" | "all" | null;
};

/** Reads ?section / ?tab / ?highlight / ?tier. A ?highlight=<flag key> also picks its section and tier. */
export function resolveDeepLink(params: URLSearchParams): DeepLink {
  const rawTier = params.get("tier");
  let tier: DeepLink["tier"] = rawTier === "essential" || rawTier === "more" || rawTier === "all" ? rawTier : null;
  const rawHighlight = params.get("highlight")?.trim() || null;
  const spec = rawHighlight ? FLAG_BY_KEY[rawHighlight] : undefined;
  const highlight = spec ? spec.key : null;

  let section = normalizeSectionId(params.get("section")) ?? normalizeSectionId(params.get("tab"));
  if (!section && spec) section = spec.section;
  if (spec && !tier && spec.tier !== "essential") tier = spec.tier;
  return { section: section ?? DEFAULT_SECTION, highlight, tier };
}

export type ConfigDraft = {
  form: object;
  flags: Record<string, unknown>;
};

function stable(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(stable).join(",")}]`;
  if (value && typeof value === "object") {
    const obj = value as Record<string, unknown>;
    return `{${Object.keys(obj)
      .sort()
      .map((k) => `${JSON.stringify(k)}:${stable(obj[k])}`)
      .join(",")}}`;
  }
  return JSON.stringify(value ?? null);
}

/** True when the draft differs from what was last loaded/saved. */
export function isConfigDirty(baseline: ConfigDraft | null, draft: ConfigDraft): boolean {
  if (!baseline) return false;
  return stable(baseline) !== stable(draft);
}

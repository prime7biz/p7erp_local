/**
 * Types for the catalog-driven Settings → Configuration page.
 * Every on/off switch lives in `configCatalog.ts` as one `ConfigFlagSpec`.
 */
import type { FeatureTier } from "../featureTiers";

export type ConfigSectionId =
  | "company-profile"
  | "merchandising"
  | "procurement"
  | "material-control"
  | "production-units"
  | "production-control-center"
  | "control-tower-intelligence"
  | "order-execution-spine"
  | "finance-core"
  | "finance-advanced-vouchers"
  | "finance-v2-analytics"
  | "ai-intelligence"
  | "hr-payroll-manpower"
  | "authority-governance"
  | "mobile-integrations"
  | "statutory-ocr-ai";

/**
 * How a switch reads its saved value:
 * - strictTrue: ON only when the saved value is exactly `true` (missing = OFF).
 * - defaultOn: ON unless the saved value is exactly `false` (missing = ON).
 */
export type CheckedMode = "strictTrue" | "defaultOn";

export type ConfigFlagSpec = {
  /** Key inside tenants.feature_flags (never rename). */
  key: string;
  section: ConfigSectionId;
  tier: FeatureTier;
  title: string;
  help: string;
  checkedMode: CheckedMode;
  /** Switch is disabled (greyed) until this other flag is ON. */
  dependsOn?: string;
  /** Flags forced to `false` when this switch is turned OFF. */
  cascadeOff?: string[];
  /** Extra words the search box should match. */
  keywords?: string[];
};

export type ConfigSectionMeta = {
  id: ConfigSectionId;
  title: string;
  description: string;
};

export type FlagValue = boolean | string | number | null;
export type FlagMap = Record<string, FlagValue>;

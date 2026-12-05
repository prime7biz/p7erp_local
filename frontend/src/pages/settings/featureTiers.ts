/**
 * Tally F11-style progressive features for Settings → Configuration.
 * "Essential" shows what most companies need; "More" and "All" reveal advanced switches.
 * Hidden switches keep their saved values — the tier only changes what is shown.
 */
import { CONFIG_CATALOG } from "./configuration/configCatalog";
import { isFlagChecked } from "./configuration/configLogic";

export type FeatureTier = "essential" | "more" | "all";

export const FEATURE_TIER_LABEL: Record<FeatureTier, string> = {
  essential: "Essential",
  more: "More features",
  all: "All features",
};

const RANK: Record<FeatureTier, number> = { essential: 0, more: 1, all: 2 };

export function tierVisible(section: FeatureTier, view: FeatureTier): boolean {
  return RANK[section] <= RANK[view];
}

/** Switches that live in "More" and "All" (derived from the configuration catalog). */
export const TIER_KEYS: Record<Exclude<FeatureTier, "essential">, string[]> = {
  more: CONFIG_CATALOG.filter((s) => s.tier === "more").map((s) => s.key),
  all: CONFIG_CATALOG.filter((s) => s.tier === "all").map((s) => s.key),
};

/** How many switches are ON in sections the current view hides. */
export function hiddenEnabledCount(flags: Record<string, unknown>, view: FeatureTier): number {
  return CONFIG_CATALOG.filter((s) => !tierVisible(s.tier, view)).filter((s) => isFlagChecked(flags, s)).length;
}

const STORAGE_KEY = "p7_settings_feature_tier";

export function readStoredTier(): FeatureTier {
  const v = typeof localStorage !== "undefined" ? localStorage.getItem(STORAGE_KEY) : null;
  return v === "more" || v === "all" ? v : "essential";
}

export function storeTier(t: FeatureTier): void {
  try {
    localStorage.setItem(STORAGE_KEY, t);
  } catch {
    /* private mode — selection just isn't remembered */
  }
}

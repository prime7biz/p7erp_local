/**
 * Enterprise AI R1-5: the 7 provenance classes shown as a badge next to AI numbers.
 * The backend sends a free-text label (`Actual`, `Calculated`, ...); this maps it to one class.
 */
export type ProvenanceClass =
  | "verified_actual"
  | "calculated"
  | "estimated"
  | "forecast"
  | "hypothetical"
  | "recommendation"
  | "unavailable";

export const PROVENANCE_CLASSES: ProvenanceClass[] = [
  "verified_actual",
  "calculated",
  "estimated",
  "forecast",
  "hypothetical",
  "recommendation",
  "unavailable",
];

/** English fallback text (used when i18n is not loaded, e.g. in tests). */
export const PROVENANCE_DEFAULT_LABEL: Record<ProvenanceClass, string> = {
  verified_actual: "Verified actual",
  calculated: "Calculated",
  estimated: "Estimated",
  forecast: "Forecast",
  hypothetical: "Hypothetical scenario",
  recommendation: "Recommendation",
  unavailable: "Unavailable",
};

/** Tailwind classes per class (light theme only). */
export const PROVENANCE_BADGE_CLASS: Record<ProvenanceClass, string> = {
  verified_actual: "border-emerald-300 bg-emerald-50 text-emerald-800",
  calculated: "border-sky-300 bg-sky-50 text-sky-800",
  estimated: "border-amber-300 bg-amber-50 text-amber-800",
  forecast: "border-violet-300 bg-violet-50 text-violet-800",
  hypothetical: "border-orange-300 bg-orange-50 text-orange-800",
  recommendation: "border-indigo-300 bg-indigo-50 text-indigo-800",
  unavailable: "border-gray-300 bg-gray-100 text-gray-600",
};

/** Map a backend label to a class. Returns null for empty / unknown text (no badge is shown). */
export function normalizeProvenance(raw: unknown): ProvenanceClass | null {
  if (typeof raw !== "string") return null;
  const key = raw.trim().toLowerCase().replace(/[\s-]+/g, "_");
  if (!key) return null;
  if ((PROVENANCE_CLASSES as string[]).includes(key)) return key as ProvenanceClass;
  switch (key) {
    case "actual":
    case "verified":
    case "fact":
      return "verified_actual";
    case "deterministic":
    case "deterministically_calculated":
    case "computed":
      return "calculated";
    case "estimate":
    case "heuristic":
      return "estimated";
    case "predicted":
    case "prediction":
      return "forecast";
    case "scenario":
    case "what_if":
    case "hypothetical_scenario":
      return "hypothetical";
    case "suggestion":
    case "recommended":
      return "recommendation";
    case "blocked":
    case "not_available":
    case "n/a":
      return "unavailable";
    default:
      return null;
  }
}

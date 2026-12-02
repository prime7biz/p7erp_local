/** Pure helpers for P1-6 daily executive brief (`daily_executive_brief_v1`). */

export interface DailyBriefBullet {
  text: string;
  link: string;
}

export interface DailyBriefResponse {
  enabled: boolean;
  as_of?: string;
  generated_at?: string;
  facts?: Record<string, unknown>;
  bullets?: DailyBriefBullet[];
  narrative?: string;
  narrative_source?: "template" | "llm" | string;
  llm_rejected?: boolean;
  llm_error?: boolean;
  disclaimer?: string;
}

export function isDailyExecutiveBriefEnabled(featureFlags: Record<string, unknown> | null | undefined): boolean {
  return featureFlags?.daily_executive_brief_v1 === true;
}

export function isDailyBriefLlmEnabled(featureFlags: Record<string, unknown> | null | undefined): boolean {
  return featureFlags?.daily_brief_llm_v1 === true;
}

export function briefSourceLabel(source: string | null | undefined, llmRejected?: boolean, llmError?: boolean): string {
  if (source === "llm") return "AI wording (numbers checked against counts)";
  if (llmError) return "Template (AI rewrite failed — showing counts)";
  if (llmRejected) return "Template (AI rewrite rejected — numbers did not match)";
  return "From ERP counts (template)";
}

import type { AiToolInvocationResult } from "@/api/client";

/** P0-6: true when the tool result is a draft / simulation and nothing was saved to ERP. */
export function isPreviewNotSaved(item: AiToolInvocationResult): boolean {
  const data = item.data || {};
  if (data.simulation === true || data.committed === false) return true;
  const status = String(data.status || "").toUpperCase();
  if (status === "SIMULATION" || status === "PREVIEW") return true;
  const mode = String(data.execution_mode || "").toLowerCase();
  if (mode === "simulation" || mode === "preview") return true;
  return false;
}

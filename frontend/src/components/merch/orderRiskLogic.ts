import type { OrderRiskBand, TnaHeatmapResponse } from "@/api/models";

/** P1-3 display helpers (pure, no API). The score and band always come from the server. */

export function bandLabel(band: OrderRiskBand): string {
  if (band === "HIGH") return "High";
  if (band === "MEDIUM") return "Medium";
  return "Low";
}

export function bandChipClass(band: OrderRiskBand): string {
  if (band === "HIGH") return "border-status-danger/30 bg-status-danger-subtle text-status-danger-foreground";
  if (band === "MEDIUM") return "border-status-warning/30 bg-status-warning-subtle/25 text-text-primary";
  return "border-border bg-surface-subtle text-text-secondary";
}

/** Heatmap cell colour. Overdue cells (the first column) use the danger tint for any count. */
export function heatCellClass(count: number, overdueColumn: boolean): string {
  if (count <= 0) return "bg-surface-subtle text-text-muted";
  if (overdueColumn) return "bg-status-danger-subtle text-status-danger-foreground font-semibold";
  if (count >= 3) return "bg-status-warning-subtle/40 text-text-primary font-semibold";
  return "bg-surface-raised text-text-primary";
}

export function orderListHref(orderCode: string): string {
  return `/app/orders?q=${encodeURIComponent(orderCode)}`;
}

/** Column totals across all phase rows, aligned with `columns`. */
export function heatmapColumnTotals(data: TnaHeatmapResponse): number[] {
  const totals = data.columns.map(() => 0);
  for (const row of data.rows) {
    row.counts.forEach((count, index) => {
      totals[index] = (totals[index] ?? 0) + count;
    });
  }
  return totals;
}

/** Reasons are plain sentences from the server; join them for one table cell. */
export function reasonsText(reasons: string[]): string {
  return reasons.length ? reasons.join(" · ") : "No overdue milestones or near delivery";
}

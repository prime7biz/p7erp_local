import { useCallback, useEffect, useState } from "react";

import { api } from "@/api/client";
import type { OrderRiskListResponse, TnaHeatmapResponse } from "@/api/models";
import { RowActionsMenu } from "@/components/app/RowActionsMenu";
import { logApiError } from "@/utils/logApiError";

import {
  bandChipClass,
  bandLabel,
  heatCellClass,
  heatmapColumnTotals,
  orderListHref,
  reasonsText,
} from "./orderRiskLogic";

/**
 * P1-3 "Top risk orders" and TNA overdue heatmap on the merch control tower.
 * Renders nothing unless the server reports enabled (tenant flag order_risk_score_enabled).
 * Read-only: the score comes from the server; the actions only open existing pages.
 */
export function OrderRiskPanel() {
  const [risk, setRisk] = useState<OrderRiskListResponse | null>(null);
  const [heat, setHeat] = useState<TnaHeatmapResponse | null>(null);
  const [openId, setOpenId] = useState<number | null>(null);

  // Load both independently so one failure does not hide the other. Failures stay quiet on the page
  // (tenants with the flag off must see nothing) and are logged for support.
  const load = useCallback(async () => {
    const [riskResult, heatResult] = await Promise.allSettled([api.getOrderRiskList(20), api.getTnaHeatmap(8)]);
    if (riskResult.status === "fulfilled") {
      setRisk(riskResult.value);
    } else {
      logApiError("OrderRiskPanel.getOrderRiskList", riskResult.reason);
    }
    if (heatResult.status === "fulfilled") {
      setHeat(heatResult.value);
    } else {
      logApiError("OrderRiskPanel.getTnaHeatmap", heatResult.reason);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  if (!risk?.enabled) {
    return null;
  }

  const totals = heat ? heatmapColumnTotals(heat) : [];

  return (
    <section className="space-y-6" aria-label="Order risk">
      <div className="rounded-xl border border-border bg-surface-raised p-4">
        <h2 className="text-base font-semibold text-text-primary">Top risk orders</h2>
        <p className="mt-1 text-xs text-text-secondary">
          Heuristic score from overdue TNA milestones, time to delivery and (when the production forecast is on) the
          latest delivery forecast. Material is not included yet. Scores are advisory and do not change any order.
        </p>
        <div className="mt-3 overflow-x-auto">
          <table className="min-w-full text-sm">
            <thead className="bg-surface-subtle text-left text-text-secondary">
              <tr>
                <th className="px-3 py-2">Order</th>
                <th className="px-3 py-2">Buyer</th>
                <th className="px-3 py-2">Delivery</th>
                <th className="px-3 py-2">Risk</th>
                <th className="px-3 py-2">Why</th>
                <th className="px-3 py-2 text-right">Actions</th>
              </tr>
            </thead>
            <tbody>
              {risk.items.map((item) => (
                <tr key={item.order_id} className="border-t border-border">
                  <td className="px-3 py-2 font-medium text-text-primary">{item.order_code}</td>
                  <td className="px-3 py-2 text-text-secondary">{item.buyer_name ?? "—"}</td>
                  <td className="px-3 py-2 tabular-nums">{item.delivery_date ?? "—"}</td>
                  <td className="px-3 py-2">
                    <span className={`inline-flex rounded-full border px-2 py-0.5 text-xs font-medium ${bandChipClass(item.band)}`}>
                      {bandLabel(item.band)} · {Math.round(item.score * 100)}
                    </span>
                  </td>
                  <td className="px-3 py-2 text-xs text-text-secondary">{reasonsText(item.reasons)}</td>
                  <td className="px-3 py-2 text-right">
                    <RowActionsMenu
                      rowId={item.order_id}
                      openId={openId}
                      onOpenChange={(id) => setOpenId(id === null ? null : Number(id))}
                      menuPortal
                      items={[
                        { key: "order", label: "Open order", href: orderListHref(item.order_code) },
                        { key: "tna", label: "Open TNA / follow-up", href: "/app/followup" },
                      ]}
                    />
                  </td>
                </tr>
              ))}
              {risk.items.length === 0 ? (
                <tr>
                  <td className="px-3 py-6 text-center text-text-muted" colSpan={6}>
                    No open orders with a delivery date.
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
      </div>

      {heat ? (
      <div className="rounded-xl border border-border bg-surface-raised p-4">
        <h2 className="text-base font-semibold text-text-primary">TNA heatmap (open milestones)</h2>
        <p className="mt-1 text-xs text-text-secondary">
          Open TNA milestones on open orders, by phase. The first column is overdue (planned before today); the others
          are weeks starting Monday.
        </p>
        <div className="mt-3 overflow-x-auto">
          <table className="min-w-full text-center text-xs">
            <thead className="bg-surface-subtle text-text-secondary">
              <tr>
                <th className="px-3 py-2 text-left">Phase</th>
                {heat.columns.map((col) => (
                  <th key={col.key} className="px-3 py-2 font-medium">
                    {col.label}
                  </th>
                ))}
                <th className="px-3 py-2">Total</th>
              </tr>
            </thead>
            <tbody>
              {heat.rows.map((row) => (
                <tr key={row.phase} className="border-t border-border">
                  <td className="px-3 py-2 text-left font-medium text-text-primary">{row.phase}</td>
                  {row.counts.map((count, index) => (
                    <td key={`${row.phase}-${heat.columns[index]?.key ?? index}`} className={`px-3 py-2 tabular-nums ${heatCellClass(count, index === 0)}`}>
                      {count}
                    </td>
                  ))}
                  <td className="px-3 py-2 tabular-nums font-semibold text-text-primary">{row.total}</td>
                </tr>
              ))}
              {heat.rows.length === 0 ? (
                <tr>
                  <td className="px-3 py-6 text-text-muted" colSpan={heat.columns.length + 2}>
                    No open TNA milestones in this window.
                  </td>
                </tr>
              ) : (
                <tr className="border-t border-border bg-surface-subtle/60 font-semibold text-text-primary">
                  {/* When phases are cut off, the totals cover only the shown rows, so say so. */}
                  <td className="px-3 py-2 text-left">{heat.truncated ? "Shown phases" : "All phases"}</td>
                  {totals.map((total, index) => (
                    <td key={heat.columns[index]?.key ?? index} className="px-3 py-2 tabular-nums">
                      {total}
                    </td>
                  ))}
                  <td className="px-3 py-2 tabular-nums">{totals.reduce((a, b) => a + b, 0)}</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        {heat.truncated ? (
          <p className="mt-2 text-xs text-text-muted">Showing the busiest phases only.</p>
        ) : null}
      </div>
      ) : null}
    </section>
  );
}

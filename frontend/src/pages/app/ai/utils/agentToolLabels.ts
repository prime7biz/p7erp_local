import type { AiToolInvocationResult } from "@/api/client";

/** Friendly names for the read-only tools the AI agent can use (backend `agent/catalog.py`). */
const AGENT_TOOL_LABELS: Record<string, string> = {
  expand_domain_tools: "More ERP tools",
  search_records: "Record search",
  get_record_summary: "Record details",
  search_sales_orders: "Orders",
  get_pending_approvals: "Pending approvals",
  get_dashboard_summary: "Dashboard",
  finance_statement_summary: "Finance report summary",
  get_inventory_snapshot: "Stock",
  search_inventory_shortages: "Stock shortages",
  get_production_summary: "Production",
  prod_control_floor_board: "Floor board",
  search_production_issues: "Production issues",
  search_repeated_late_vendors: "Late vendors",
  get_vendor_scorecard: "Vendor scorecard",
  get_buyer_ar_scorecard: "Buyer AR scorecard",
  get_financial_summary: "Finance",
  get_stock_valuation: "Stock value",
  get_ar_ap_due: "AR/AP due",
  get_salary_cost: "Salary cost",
  get_mfg_capacity: "Capacity",
  metric_open_orders: "Open orders",
  metric_pending_approvals: "Pending approvals",
  suggest_bom_from_similar_style: "Similar BOMs",
  suggest_items_for_bom_line: "Items",
  suggest_vendor_for_item: "Vendors for item",
  suggest_orders_with_shortage: "Material shortages",
  calendar_summary: "Factory calendar",
  calendar_impact: "Calendar impact",
  analyze_structured_metrics: "Analysis",
  search_notes: "Notes",
  search_quotations: "Quotations",
  get_quotation_summary: "Quotation details",
  search_help_articles: "Help articles",
  search_tutorials: "Tutorials",
  search_commercial: "Commercial search",
  get_commercial_summary: "Commercial details",
  search_inventory_docs: "Inventory documents",
  get_inventory_doc_summary: "Inventory document",
  get_employee_ops_summary: "Employee summary",
  stock_aging_summary: "Stock aging",
  mfg_cost_at_completion: "Cost at completion",
  mfg_cash_requirement: "Cash requirement",
  mgmt_performance_summary: "Management performance",
  mfg_delivery_forecast: "Delivery forecast",
  mfg_bottlenecks: "Production bottlenecks",
  mfg_supplier_lateness: "Supplier lateness",
  get_budget_vs_actual: "Budget vs actual",
  get_cash_runway: "Cash runway",
  get_finance_health_score: "Finance health score",
  get_stock_availability: "Stock availability",
  get_order_tna_heatmap: "TNA heatmap",
  get_party_aging: "Party aging",
  get_overdue_amounts: "Overdue amounts",
  get_lc_exposure: "LC exposure",
  get_period_close_readiness: "Period close readiness",
  get_entity_profit: "Profit by order, style or buyer",
  get_abc_analysis: "ABC analysis",
  get_low_stock: "Low stock items",
  get_style_control: "Style control sheet",
  get_budget_watchlist: "Material leak watchlist",
  get_material_variance: "Material variance",
  get_customer_360: "Customer 360",
  get_merch_control_tower: "Merch control tower",
  get_costing_variance: "Costing variance",
  get_pi_outstanding: "PI outstanding",
  get_ci_outstanding: "Invoice outstanding",
  get_line_loading: "Line loading",
  get_order_readiness: "Order readiness",
  get_empirical_efficiency: "Line efficiency (actual)",
  get_mfg_anomalies: "Production anomalies",
  get_crew_gap_ot: "Crew gap and overtime",
  get_daily_attendance_manpower: "Attendance vs manpower",
  get_smv_ratios: "SMV and manpower ratios",};

export function agentToolLabel(toolName: string): string {
  return AGENT_TOOL_LABELS[toolName] ?? toolName.replace(/_/g, " ");
}

/** Unique labels of the tools that returned data, in the order they were used. */
export function checkedToolLabels(results: AiToolInvocationResult[]): string[] {
  const out: string[] = [];
  for (const r of results) {
    if (r.status !== "SUCCESS") continue;
    const label = agentToolLabel(r.tool_name);
    if (!out.includes(label)) out.push(label);
  }
  return out;
}

/** Number of tool calls the user was not allowed to make (shown as a short note). */
export function blockedToolCount(results: AiToolInvocationResult[]): number {
  return results.filter((r) => r.status === "BLOCKED").length;
}

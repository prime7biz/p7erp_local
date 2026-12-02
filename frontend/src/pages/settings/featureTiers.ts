/**
 * Tally F11-style progressive features for Settings → Configuration.
 * "Essential" shows what most companies need; "More" and "All" reveal advanced switches.
 * Hidden switches keep their saved values — the tier only changes what is shown.
 */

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

/** Switch keys that live in "More" and "All" sections (used to warn about switches that are on but hidden). */
export const TIER_KEYS: Record<Exclude<FeatureTier, "essential">, string[]> = {
  more: [
    "require_master_contract_for_rm",
    "knitting_enabled",
    "inbound_job_work_v1",
    "inquiry_workbench_v1",
    "quotation_costing_accuracy_v1",
    "structured_tech_pack_v1",
    "outbound_webhooks_v1",
    "material_control_hub_v1",
    "material_inbound_v2",
    "material_alloc_ud_v1",
    "material_conversion_v1",
    "material_physical_v1",
    "material_returns_v1",
    "material_budget_plan_v1",
    "material_landed_cost_v1",
    "material_commitment_block_v1",
    "control_tower_enabled",
    "manufacturing_intelligence_v1",
    "planning_math_v2",
    "mfg_order_bom_readiness_v2",
    "mfg_material_allocation_v1",
    "mfg_integrated_planning_v1",
    "mfg_plan_four_eyes",
    "mfg_cost_intelligence_v1",
    "mfg_financial_readiness_v1",
    "mfg_predictive_intelligence_v1",
    "mfg_predictive_ai_text_v1",
    "mfg_advanced_planning_v1",
    "auto_line_booking_enabled",
    "credit_debit_note_enabled",
    "stock_transfer_voucher_enabled",
    "memorandum_voucher_enabled",
    "optional_voucher_enabled",
    "post_dated_voucher_enabled",
    "recurring_voucher_enabled",
    "voucher_class_enabled",
    "direct_post_vouchers",
    "tna_event_sync",
    "require_order_id_on_shop_floor",
    "line_allocation_confirm_enabled",
    "sample_approval_gates_for_po",
    "capa_blocks_challan",
    "prod_control_center_v1",
    "tna_auto_plan_v1",
    "mfg_machine_match_v1",
    "cutting_loss_control_v1",
    "floor_live_monitor_v1",
    "finishing_stage_wip_v1",
    "procurement_cs_enabled",
    "payroll_auto_calculate_enabled",
    "payroll_four_eyes_approval",
    "hr_month_end_attendance_override_v1",
    "hr_employee_change_approval",
    "user_authority_classes_v1",
    "mobile_ui_v2",
    "finance_hubs_v2",
    "finance_statements_v2",
    "finance_control_tower_v2",
    "finance_budget_analytics_v2",
    "finance_ai_insights_v2",
    "mgmt_performance_v1",
    "kpi_engine_v1",
    "kpi_predictive_v1",
  ],
  all: [
    "tds_system_enabled",
    "statutory_payroll_enabled",
    "compliance_tracking_enabled",
    "age_verification_required",
    "medical_certificate_tracking_enabled",
    "ocr_cv_extraction_enabled",
    "ocr_id_extraction_enabled",
    "ocr_medical_extraction_enabled",
    "auto_document_generation_enabled",
    "hr_onboarding_workspace_v2",
    "ai_attendance_analysis_enabled",
    "ai_turnover_prediction_enabled",
    "ai_payroll_anomaly_detection_enabled",
    "ai_compliance_risk_prediction_enabled",
  ],
};

/** How many switches are ON in sections the current view hides. */
export function hiddenEnabledCount(flags: Record<string, unknown>, view: FeatureTier): number {
  const hidden = (["more", "all"] as const).filter((t) => !tierVisible(t, view)).flatMap((t) => TIER_KEYS[t]);
  return hidden.filter((k) => flags[k] === true).length;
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

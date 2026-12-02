/**
 * Recommended Setup presets for Settings → Configuration.
 * Each preset only toggles flags that already exist in tenant_feature_keys / ConfigurationPage.
 * Applying a preset MERGES these `true` values into current flags (does not turn other flags off).
 */

export type FeaturePresetId =
  | "garment_manufacturer_starter"
  | "full_factory_suite"
  | "buying_house_merchandising";

export type FeaturePreset = {
  id: FeaturePresetId;
  title: string;
  description: string;
  /** Flag keys set to true when this preset is applied. */
  enableFlags: readonly string[];
};

/**
 * Garment Manufacturer Starter enables:
 * - mobile_ui_v2 — simpler phone layout
 * - inquiry_workbench_v1 — 5-step inquiry create/edit
 * - quotation_costing_accuracy_v1 — dozen-first costing
 * - tna_event_sync — auto-complete TNA from GRN / sample / challan
 * - require_order_id_on_shop_floor — shop-floor rows must name an order
 * - control_tower_enabled — Operations Control Tower
 */
export const FEATURE_PRESETS: readonly FeaturePreset[] = [
  {
    id: "garment_manufacturer_starter",
    title: "Garment Manufacturer Starter",
    description: "Phone-friendly layout, inquiry workbench, accurate quotation costing, TNA sync, and Control Tower.",
    enableFlags: [
      "mobile_ui_v2",
      "inquiry_workbench_v1",
      "quotation_costing_accuracy_v1",
      "tna_event_sync",
      "require_order_id_on_shop_floor",
      "control_tower_enabled",
    ],
  },
  /**
   * Full Factory Suite enables Starter flags plus:
   * - material_control_hub_v1 + material_inbound_v2 — style-first material hub
   * - prod_control_center_v1 + floor_live_monitor_v1 — production hub + live floor
   * - manufacturing_intelligence_v1 + planning_math_v2 + mfg_order_bom_readiness_v2
   * - mfg_material_allocation_v1 + mfg_integrated_planning_v1 — Materials / Plan changes tabs
   * - knitting_enabled + inbound_job_work_v1 — optional factory units
   */
  {
    id: "full_factory_suite",
    title: "Full Factory Suite",
    description:
      "Starter plus Material Control, Production Control Center, manufacturing intelligence, knitting and inbound job work.",
    enableFlags: [
      "mobile_ui_v2",
      "inquiry_workbench_v1",
      "quotation_costing_accuracy_v1",
      "tna_event_sync",
      "require_order_id_on_shop_floor",
      "control_tower_enabled",
      "material_control_hub_v1",
      "material_inbound_v2",
      "prod_control_center_v1",
      "floor_live_monitor_v1",
      "manufacturing_intelligence_v1",
      "planning_math_v2",
      "mfg_order_bom_readiness_v2",
      "mfg_material_allocation_v1",
      "mfg_integrated_planning_v1",
      "knitting_enabled",
      "inbound_job_work_v1",
    ],
  },
  /**
   * Buying House / Merchandising enables:
   * - mobile_ui_v2, inquiry_workbench_v1, quotation_costing_accuracy_v1
   * - control_tower_enabled + manufacturing_intelligence_v1 (read-only ops view)
   * - credit_debit_note_enabled — commercial adjustments
   */
  {
    id: "buying_house_merchandising",
    title: "Buying House / Merchandising",
    description: "Inquiry workbench, dozen-first costing, Control Tower intelligence, and credit/debit notes.",
    enableFlags: [
      "mobile_ui_v2",
      "inquiry_workbench_v1",
      "quotation_costing_accuracy_v1",
      "control_tower_enabled",
      "manufacturing_intelligence_v1",
      "credit_debit_note_enabled",
    ],
  },
];

/** Merge preset flags as `true` into a copy of current flags (does not disable other keys). */
export function applyFeaturePreset(
  current: Record<string, boolean | string | number | null>,
  preset: FeaturePreset,
): Record<string, boolean | string | number | null> {
  const next = { ...current };
  for (const key of preset.enableFlags) {
    next[key] = true;
  }
  return next;
}

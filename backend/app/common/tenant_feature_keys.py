"""Stable keys and helpers for ``tenants.feature_flags`` JSON."""

from __future__ import annotations

from typing import Any, Literal

# When true, PO/GRN paths that tie to an order require Order.master_contract_id (409 if missing).
REQUIRE_MASTER_CONTRACT_FOR_RM = "require_master_contract_for_rm"

# When true, Knitting APIs and UI are enabled (optional production unit hub + finance hooks).
KNITTING_ENABLED = "knitting_enabled"

# RBAC rollout mode: "off" (no checks), "shadow" (log-only), "enforce" (deny on miss).
RBAC_ENFORCEMENT = "rbac_enforcement"
RBAC_MODE_OFF: Literal["off"] = "off"
RBAC_MODE_SHADOW: Literal["shadow"] = "shadow"
RBAC_MODE_ENFORCE: Literal["enforce"] = "enforce"
RBAC_MODES: tuple[str, str, str] = (RBAC_MODE_OFF, RBAC_MODE_SHADOW, RBAC_MODE_ENFORCE)

# Internal single-session policy toggle.
SINGLE_SESSION_ENFORCED = "single_session_enforced"

# true: finance.* / hr.* fine-grained keys need an explicit grant (manager-type roles bypass)
# instead of "missing key = allowed". Default off; turn on per tenant after granting roles.
STRICT_SENSITIVE_PERMISSIONS = "strict_sensitive_permissions"

# When true, read stock summary rows from `inventory_stock_balance_snapshots` if populated (see stock_snapshot_service).
STOCK_SNAPSHOT_READS = "stock_snapshot_reads"

# Order execution spine (default off — additive / reversible).
TNA_EVENT_SYNC = "tna_event_sync"
REQUIRE_ORDER_ID_ON_SHOP_FLOOR = "require_order_id_on_shop_floor"
LINE_ALLOCATION_CONFIRM_ENABLED = "line_allocation_confirm_enabled"
SAMPLE_APPROVAL_GATES_FOR_PO = "sample_approval_gates_for_po"
CAPA_BLOCKS_CHALLAN = "capa_blocks_challan"

# When true, payroll run auto-calculate apply is allowed (default off — strict True check).
PAYROLL_AUTO_CALCULATE_ENABLED = "payroll_auto_calculate_enabled"

# When true, the user who finalized a payroll run cannot approve it (default off — strict True check).
PAYROLL_FOUR_EYES_APPROVAL = "payroll_four_eyes_approval"

# When true, every change to an existing employee needs Tier 1 then Tier 2 approval (default off — strict True).
HR_EMPLOYEE_CHANGE_APPROVAL = "hr_employee_change_approval"

# Phase 1.5 demo mode banner + seed marker (seed writes marker object; banner uses bool).
DEMO_MODE_ENABLED = "demo_mode_enabled"
DEMO_SEED_PHASE1_V1 = "demo_seed_phase1_v1"

# Budget posting enforcement: "off" | "warn" | "block" (default off).
BUDGET_ENFORCEMENT_MODE = "budget_enforcement_mode"
BUDGET_MODE_OFF: Literal["off"] = "off"
BUDGET_MODE_WARN: Literal["warn"] = "warn"
BUDGET_MODE_BLOCK: Literal["block"] = "block"
BUDGET_ENFORCEMENT_MODES: tuple[str, str, str] = (BUDGET_MODE_OFF, BUDGET_MODE_WARN, BUDGET_MODE_BLOCK)
# How warn / block measures spend (default ON — explicit False = the old rule). ON: same numbers as
# Budget vs Actual (base currency, debit - credit, each budget line's own month / quarter / year) and
# only the budget lines this voucher adds spend to can warn or block. OFF: voucher-currency debits of
# the voucher month only; any over-budget line with a cost centre on the voucher blocked it.
BUDGET_ENFORCEMENT_V2 = "budget_enforcement_v2"

# When not explicitly false, auto-post WIP journals from inventory/manufacturing paths (default on).
AUTO_POST_WIP_JOURNAL = "auto_post_wip_journal"

# Bill-wise party ledger (Sprint 1) — master flag default off.
PARTY_LEDGER_ENABLED = "party_ledger_enabled"
# When parent enabled: auto-allocate RECEIPT/PAYMENT FIFO unless explicitly false.
PARTY_LEDGER_AUTO_ALLOCATE = "party_ledger_auto_allocate"
# Interest accrual on overdue bills (default off).
PARTY_LEDGER_INTEREST_CALC = "party_ledger_interest_calc"

# Optional interest on Asset / Liability chart-of-accounts ledgers (default OFF, strict true).
COA_LEDGER_INTEREST_V1 = "coa_ledger_interest_v1"

# Person/source tracking and draft-safe Tally references (default OFF, strict true).
FINANCE_SUB_LEDGER_TRACKING_V1 = "finance_sub_ledger_tracking_v1"

# Sprint 2 stock hierarchy / batch / godown (default off).
STOCK_HIERARCHY_ENABLED = "stock_hierarchy_enabled"
BATCH_TRACKING_ENABLED = "batch_tracking_enabled"

# Sprint 3 GST / tax ledger (default off).
GST_SYSTEM_ENABLED = "gst_system_enabled"
AUTO_TAX_CALCULATION = "auto_tax_calculation"
GST_SETTINGS_KEY = "gst_settings"

# Sprint 4 advanced vouchers (all default off).
CREDIT_DEBIT_NOTE_ENABLED = "credit_debit_note_enabled"
STOCK_TRANSFER_VOUCHER_ENABLED = "stock_transfer_voucher_enabled"
MEMORANDUM_VOUCHER_ENABLED = "memorandum_voucher_enabled"
OPTIONAL_VOUCHER_ENABLED = "optional_voucher_enabled"
POST_DATED_VOUCHER_ENABLED = "post_dated_voucher_enabled"
RECURRING_VOUCHER_ENABLED = "recurring_voucher_enabled"
VOUCHER_CLASS_ENABLED = "voucher_class_enabled"

# Sprint 5 statutory compliance (default off).
TDS_SYSTEM_ENABLED = "tds_system_enabled"
STATUTORY_PAYROLL_ENABLED = "statutory_payroll_enabled"
# When true (default off), posting a PAYMENT with auto TDS splits it inside the payment:
# Dr Vendor (gross) / Cr Bank (net) / Cr TDS payable (tds).
TDS_SPLIT_IN_PAYMENT = "tds_split_in_payment"
# When true (default off), payroll posting books gross salary: Dr Salary expense (gross + employer
# contributions) / Cr PF, ESI, PT and other deduction liabilities / Cr Salary payable (net).
PAYROLL_GROSS_POSTING = "payroll_gross_posting"
# Loss of pay in payroll auto-calculate (default ON — explicit False switches off): fixed salary is
# prorated by payable days (unpaid absences / unpaid leave / joining or leaving mid-period).
# Runs that were already auto-calculated without it keep their old numbers.
PAYROLL_LOP_ENABLED = "payroll_lop_enabled"
# Overtime priced from salary in payroll auto-calculate (default OFF — changes pay): each approved
# OT entry pays hours x (monthly base salary / hr_ot_hours_per_month) x multiplier.
# Runs that were already auto-calculated without it keep their old numbers.
PAYROLL_OT_FROM_SALARY_ENABLED = "payroll_ot_from_salary_enabled"
# Bangladesh salary income tax (TDS) deducted in payroll auto-calculate (default OFF, strict True).
# Managed flag: changed only through PUT /hr/localization/bd-rmg/salary-tds/enablement, which checks
# the signed approval record (bd_salary_tds_approval.json). Runs keep the mode of their first calculation.
HR_BD_SALARY_TDS_ENABLED = "hr_bd_salary_tds_enabled"
# Numeric HR settings stored in feature_flags (edited on HR -> HR Settings).
HR_OT_HOURS_PER_MONTH = "hr_ot_hours_per_month"
HR_OT_MULTIPLIER = "hr_ot_multiplier"
# Bangladesh Labour Act: hourly basic = monthly basic / 208, overtime paid at twice that rate.
DEFAULT_HR_OT_HOURS_PER_MONTH = 208
DEFAULT_HR_OT_MULTIPLIER = 2

# Sprint H1 compliance / OCR / AI / documents (all default off).
COMPLIANCE_TRACKING_ENABLED = "compliance_tracking_enabled"
AGE_VERIFICATION_REQUIRED = "age_verification_required"
MEDICAL_CERTIFICATE_TRACKING_ENABLED = "medical_certificate_tracking_enabled"
OCR_CV_EXTRACTION_ENABLED = "ocr_cv_extraction_enabled"
OCR_ID_EXTRACTION_ENABLED = "ocr_id_extraction_enabled"
OCR_MEDICAL_EXTRACTION_ENABLED = "ocr_medical_extraction_enabled"
AI_ATTENDANCE_ANALYSIS_ENABLED = "ai_attendance_analysis_enabled"
AI_TURNOVER_PREDICTION_ENABLED = "ai_turnover_prediction_enabled"
AI_PAYROLL_ANOMALY_DETECTION_ENABLED = "ai_payroll_anomaly_detection_enabled"
AI_COMPLIANCE_RISK_PREDICTION_ENABLED = "ai_compliance_risk_prediction_enabled"
AUTO_DOCUMENT_GENERATION_ENABLED = "auto_document_generation_enabled"
# Unified tabbed employee onboarding workspace (default OFF; never add to DEFAULT_ON_FEATURE_FLAGS).
HR_ONBOARDING_WORKSPACE_V2 = "hr_onboarding_workspace_v2"
# Month-end attendance override sheet (disaster recovery). Default OFF, strict true; never add to DEFAULT_ON_FEATURE_FLAGS.
HR_MONTH_END_ATTENDANCE_OVERRIDE_V1 = "hr_month_end_attendance_override_v1"
# Simpler phone / tablet menu and card lists (frontend only; default OFF; never add to DEFAULT_ON_FEATURE_FLAGS).
MOBILE_UI_V2 = "mobile_ui_v2"
# Finance sidebar shows 10 hub links with tabs (frontend only; default OFF; never add to DEFAULT_ON_FEATURE_FLAGS).
FINANCE_HUBS_V2 = "finance_hubs_v2"
# Tally-style statements API /finance/statements/* (default OFF, strict true; never add to DEFAULT_ON_FEATURE_FLAGS).
FINANCE_STATEMENTS_V2 = "finance_statements_v2"
# Finance Control Tower + GL-based profitability API (default OFF, strict true; never add to DEFAULT_ON_FEATURE_FLAGS).
FINANCE_CONTROL_TOWER_V2 = "finance_control_tower_v2"
# Budget analytics, expense analysis and expense controls (default OFF, strict true; never add to DEFAULT_ON_FEATURE_FLAGS).
FINANCE_BUDGET_ANALYTICS_V2 = "finance_budget_analytics_v2"
# Governed read-only finance AI: statement commentary, finance exception agent, AI report tool
# (default OFF, strict true; never add to DEFAULT_ON_FEATURE_FLAGS).
FINANCE_AI_INSIGHTS_V2 = "finance_ai_insights_v2"

# Sprint 6 MIS reports (default ON — read-only).
MIS_REPORTS_ENABLED = "mis_reports_enabled"

# Sprint I1 MRP / IDT / process loss (all default off).
MRP_ENGINE_ENABLED = "mrp_engine_enabled"
AUTO_REORDER_ENABLED = "auto_reorder_enabled"
INTER_DEPARTMENT_TRANSFER_ENABLED = "inter_department_transfer_enabled"
PROCESS_LOSS_TRACKING_ENABLED = "process_loss_tracking_enabled"
JOB_WORK_COSTING_ENABLED = "job_work_costing_enabled"

# Sprint I2 GRN quality inspection (default off).
GRN_QUALITY_INSPECTION_ENABLED = "grn_quality_inspection_enabled"

# Sprint I3 ABC / EOQ / aging / cycle count.
# ABC, EOQ, aging default ON when flag missing; cycle counting defaults OFF.
ABC_ANALYSIS_ENABLED = "abc_analysis_enabled"
EOQ_CALCULATION_ENABLED = "eoq_calculation_enabled"
STOCK_AGING_ENABLED = "stock_aging_enabled"
CYCLE_COUNTING_ENABLED = "cycle_counting_enabled"
# Optional numeric EOQ settings stored in feature_flags JSON
EOQ_ORDERING_COST = "eoq_ordering_cost"
EOQ_HOLDING_COST_RATE = "eoq_holding_cost_rate"

# Sprint I4 serial / kit / consignment (all default off).
SERIAL_TRACKING_ENABLED = "serial_tracking_enabled"
# Alert scans write one AlertScanLog row per scan run instead of one per rule (default OFF, strict True).
ALERT_SCAN_COMPACT_LOG = "alert_scan_compact_log"

# R4 RMG depth (default ON — a tenant can switch each one off with an explicit False).
ORDER_COLOR_SIZE_MATRIX_ENABLED = "order_color_size_matrix_enabled"
COMMISSION_ENGINE_ENABLED = "commission_engine_enabled"
TRACEABILITY_ENABLED = "traceability_enabled"
PACKING_LIST_CARTONS_ENABLED = "packing_list_cartons_enabled"
SHOP_FLOOR_SCAN_ENABLED = "shop_floor_scan_enabled"
BD_BOND_COMPLIANCE_ENABLED = "bd_bond_compliance_enabled"
PO_COLOR_SIZE_MATRIX_ENABLED = "po_color_size_matrix_enabled"

# R5 governed AI (default ON — explicit False switches off).
AI_EXCEPTION_AGENTS_ENABLED = "ai_exception_agents_enabled"
AI_DASHBOARD_CARDS_ENABLED = "ai_dashboard_cards_enabled"
# Read-only hints beside the voucher form (ledger balances, usual accounts, AI narration).
VOUCHER_ENTRY_ASSIST_ENABLED = "voucher_entry_assist_enabled"
# AI chat "agent mode": the model picks read-only ERP tools itself (default OFF, strict true;
# never add it to DEFAULT_ON_FEATURE_FLAGS).
AI_AGENT_MODE_ENABLED = "ai_agent_mode_enabled"
# Enterprise AI Phases 2-6 foundation. All default OFF, strict true; never add to DEFAULT_ON_FEATURE_FLAGS.
AI_SPEC_CACHE_V1 = "ai_spec_cache_v1"  # Phase 2: exact-key analytical spec cache
AI_ANALYTICAL_QUERY_V1 = "ai_analytical_query_v1"  # Phase 2: AnalyticalQuerySpec agent tool
AI_DIAGNOSTIC_ADVISOR_V1 = "ai_diagnostic_advisor_v1"  # Phase 2: diagnostic advisor blocks
AI_PREDICTIVE_FORECAST_V1 = "ai_predictive_forecast_v1"  # Phase 3: cash ladder + StatsForecast
AI_WHATIF_V1 = "ai_whatif_v1"  # Phase 4: in-memory What-If (no ERP writes)
AI_ORTOOLS_V1 = "ai_ortools_v1"  # Phase 4: bounded optimizer (no ERP writes)
AI_PROACTIVE_MONITORS_V1 = "ai_proactive_monitors_v1"  # Phase 5: proactive monitors
AI_EXEC_BRIEFING_V1 = "ai_exec_briefing_v1"  # Phase 5: daily briefing
AI_DECISION_LIFECYCLE_V1 = "ai_decision_lifecycle_v1"  # Phase 5: decision cases
AI_TOKEN_INVOICE_V1 = "ai_token_invoice_v1"  # Phase 6: token usage export
# Enterprise AI Phase 1: zero-token Instant Answer Box (Metric Registry KPIs). Default OFF, strict true;
# never add to DEFAULT_ON_FEATURE_FLAGS.
AI_INSTANT_ANSWER_V1 = "ai_instant_answer_v1"
# P1-10 structural defences on tool results sent to the agent (mask HR / payroll / bank keys, neutralise
# chat control tokens). Default OFF, strict true; never add to DEFAULT_ON_FEATURE_FLAGS.
AI_UNTRUSTED_TOOL_DATA_V1 = "ai_untrusted_tool_data_v1"
# P0-5 follow-up: charge agent run cost to the tenant's monthly AI budget and refuse new agent runs once the
# cap is reached (falls back to the legacy answer path). Default OFF, strict true; never add to
# DEFAULT_ON_FEATURE_FLAGS. Off = agent usage is only recorded (legacy behaviour).
AI_AGENT_BUDGET_CHARGE_V1 = "ai_agent_budget_charge_v1"
# P1-4 completion and shipment delay forecast (EWMA of daily good output; read-only GETs, no writes, no money).
# Default OFF, strict true; never add to DEFAULT_ON_FEATURE_FLAGS.
COMPLETION_FORECAST_V1 = "completion_forecast_v1"
# L3 suggestion chips in chat (open screen / draft hint). Default OFF, strict true; never add to
# DEFAULT_ON_FEATURE_FLAGS. Confirming drafts uses Automation — agent tools stay read-only.
AI_CHAT_SUGGESTIONS_V1 = "ai_chat_suggestions_v1"
# P2-11 / I6: Redis (or in-process) cache for identical legacy chat LLM rewrites. Default OFF, strict true;
# never add to DEFAULT_ON_FEATURE_FLAGS. Does not cache agent multi-tool answers.
AI_CHAT_RESPONSE_CACHE_V1 = "ai_chat_response_cache_v1"
# P2-11 / I5: SSE streaming of the finished chat answer (fetch-based). Default OFF, strict true;
# never add to DEFAULT_ON_FEATURE_FLAGS. Stream route can emit live OpenRouter deltas via on_llm_delta.
AI_CHAT_STREAMING_V1 = "ai_chat_streaming_v1"
# P2-13: tenant knowledge document upload + sync keyword ingest. Default OFF, strict true;
# never add to DEFAULT_ON_FEATURE_FLAGS. File upload + ClamAV + Celery ai.knowledge_embed_document shipped.
AI_TENANT_KNOWLEDGE_UPLOAD_V1 = "ai_tenant_knowledge_upload_v1"
# P2-1: MCP COMMIT_REQUIRED tools must match ERP_TOOL_SPECS (unified registry). Default OFF, strict true;
# never add to DEFAULT_ON_FEATURE_FLAGS. Flag OFF keeps dual TOOL_SAFETY / ErpToolSpec maps.
AI_UNIFIED_TOOL_REGISTRY_V1 = "ai_unified_tool_registry_v1"
# Authenticated MCP / WebMCP agent-catalog allowlist on HTTP /mcp. Default OFF, strict true;
# never add to DEFAULT_ON_FEATURE_FLAGS.
MCP_TENANT_READONLY_V1 = "mcp_tenant_readonly_v1"
# Finance/HR read tools on authenticated MCP (also needs RBAC AI keys). Default OFF, strict true;
# never add to DEFAULT_ON_FEATURE_FLAGS.
MCP_FINANCE_HR_READ_V1 = "mcp_finance_hr_read_v1"
# First-party document.modelContext bridge inside /app (Bearer JWT). Default OFF, strict true;
# never add to DEFAULT_ON_FEATURE_FLAGS.
WEBMCP_APP_BRIDGE_V1 = "webmcp_app_bridge_v1"
# P3-1 L4: approved artifact commit may create a real DRAFT sales inquiry. Default OFF, strict true;
# never add to DEFAULT_ON_FEATURE_FLAGS. Voucher post and goods receipt stay simulation forever here.
AI_L4_DRAFT_INQUIRY_V1 = "ai_l4_draft_inquiry_v1"
# Unified AI approvals inbox (artifacts + governance + draft actions list). Default OFF, strict true;
# never add to DEFAULT_ON_FEATURE_FLAGS. Old Automation tabs stay available either way.
AI_UNIFIED_APPROVALS_ENABLED = "ai_unified_approvals_enabled"
# P2-5 buyer AR overdue scorecard (read-only; not classic sales-turnover DSO). Default OFF, strict true;
# never add to DEFAULT_ON_FEATURE_FLAGS.
BUYER_AR_SCORECARD_V1 = "buyer_ar_scorecard_v1"
# P2-3 nightly supplier/buyer scorecard digest (Celery). Default OFF, strict true; never add to
# DEFAULT_ON_FEATURE_FLAGS. Read-only compute + once-per-day manager notify; no money/stock writes.
AI_SCORECARD_NIGHTLY_V1 = "ai_scorecard_nightly_v1"
# P1-1 generic prediction-outcome log. Default OFF, strict true; never add to DEFAULT_ON_FEATURE_FLAGS.
# Writers mirror from mfg.predictive_daily upsert_snapshots only (Phase 4 GET stays read-only).
AI_PREDICTION_LOG_V1 = "ai_prediction_log_v1"
# P1-2 BTB maturity vs cash coverage alert (reuses the MFG cash-requirement forecast; needs
# manufacturing_intelligence_v1 + mfg_financial_readiness_v1 too). Default OFF, strict true; never add to
# DEFAULT_ON_FEATURE_FLAGS. Read-only advisory alert; no money/stock/voucher writes.
BTB_CASH_COVERAGE_V1 = "btb_cash_coverage_v1"
# P1-3 unified order-risk score + TNA heatmap (read-only heuristic_v2 GETs on the merch control tower).
# Default OFF, strict true; never add to DEFAULT_ON_FEATURE_FLAGS. No money, no writes.
ORDER_RISK_SCORE_V1 = "order_risk_score_enabled"
# Manufacturing Intelligence Phase 1 (read-only). All default OFF, strict true; never add to
# DEFAULT_ON_FEATURE_FLAGS. See docs/manufacturing-intelligence/09-technical-architecture.md.
MANUFACTURING_INTELLIGENCE_V1 = "manufacturing_intelligence_v1"
PLANNING_MATH_V2 = "planning_math_v2"
MFG_ORDER_BOM_READINESS_V2 = "mfg_order_bom_readiness_v2"
# Manufacturing Intelligence Phase 2 (docs/manufacturing-intelligence/13-phase2-implementation-plan.md).
# All strict (only an explicit true switches them on), default OFF; never add to DEFAULT_ON_FEATURE_FLAGS.
MFG_MATERIAL_ALLOCATION_V1 = "mfg_material_allocation_v1"
MFG_INTEGRATED_PLANNING_V1 = "mfg_integrated_planning_v1"
MFG_PLAN_FOUR_EYES = "mfg_plan_four_eyes"
# Manufacturing Intelligence Phase 3 (docs/manufacturing-intelligence/14-phase3-implementation-plan.md, read-only).
# Strict, default OFF, need manufacturing_intelligence_v1; never add to DEFAULT_ON_FEATURE_FLAGS.
MFG_COST_INTELLIGENCE_V1 = "mfg_cost_intelligence_v1"
MFG_FINANCIAL_READINESS_V1 = "mfg_financial_readiness_v1"
# Manufacturing Intelligence Phase 4 (docs/manufacturing-intelligence/15-phase4-implementation-plan.md).
# Strict, default OFF, need manufacturing_intelligence_v1; never add to DEFAULT_ON_FEATURE_FLAGS.
# The AI text flag is a separate kill switch for sending (redacted) facts to an external LLM.
MFG_PREDICTIVE_INTELLIGENCE_V1 = "mfg_predictive_intelligence_v1"
MFG_PREDICTIVE_AI_TEXT_V1 = "mfg_predictive_ai_text_v1"
# Manufacturing Intelligence Phase 5 (docs/manufacturing-intelligence/16-phase5-implementation-plan.md): forward plan,
# scenarios. Strict, default OFF, needs manufacturing_intelligence_v1; never add to DEFAULT_ON_FEATURE_FLAGS.
MFG_ADVANCED_PLANNING_V1 = "mfg_advanced_planning_v1"
# Finance > Management Performance (docs/management-performance/): income vs expense, budget forecast and failure,
# break-even targets. Strict, default OFF; never add to DEFAULT_ON_FEATURE_FLAGS. While ON, FINAL budgets change only
# through an approved budget revision.
MGMT_PERFORMANCE_V1 = "mgmt_performance_v1"

# Factory Manpower & SMV Control (HR sanctioned strength + floor suggested + SMV/ratios).
# Strict, default OFF; never add to DEFAULT_ON_FEATURE_FLAGS. Nested flags need manpower_control_v1.
MANPOWER_CONTROL_V1 = "manpower_control_v1"
MANPOWER_QUOTA_ENFORCEMENT_V1 = "manpower_quota_enforcement_v1"
MANPOWER_FLOOR_SUGGESTED_V1 = "manpower_floor_suggested_v1"
# P2-7 read-only crew gap + advisory OT hours (no money). Default OFF, strict true; never add to
# DEFAULT_ON_FEATURE_FLAGS. Independent of floor suggested, but HR Manpower hub tab is useful with it.
CREW_GAP_OT_V1 = "crew_gap_ot_v1"
MANPOWER_SMV_PANEL_V1 = "manpower_smv_panel_v1"

# Fixed-class user authority (Super Admin + Class 1-4). Strict, default OFF;
# never add to DEFAULT_ON_FEATURE_FLAGS.
USER_AUTHORITY_CLASSES_V1 = "user_authority_classes_v1"

# HR class-request advanced pieces (need user_authority_classes_v1). Strict, default OFF;
# never add to DEFAULT_ON_FEATURE_FLAGS.
HR_REMINDERS_V1 = "hr_reminders_v1"
HR_ANALYTICS_V1 = "hr_analytics_v1"
HR_DELEGATION_V1 = "hr_delegation_v1"

# Governed KPI engine (docs/kpi-platform/). Strict, default OFF; never add to DEFAULT_ON_FEATURE_FLAGS.
KPI_ENGINE_V1 = "kpi_engine_v1"
# Rule-based KPI predictions (needs kpi_engine_v1). Strict, default OFF.
KPI_PREDICTIVE_V1 = "kpi_predictive_v1"

# Inbound Job Work / CMT (customer-supplied materials + CM billing). Strict, default OFF.
INBOUND_JOB_WORK_V1 = "inbound_job_work_v1"

# Guided Inquiry workbench (stepped create/edit, connected detail hub, upgraded list). Strict, default OFF.
# Never add to DEFAULT_ON_FEATURE_FLAGS.
INQUIRY_WORKBENCH_V1 = "inquiry_workbench_v1"

# Raw Material & Goods Control hub (Style Control Sheet, Action Queue, Genealogy). Strict, default OFF.
# Never add to DEFAULT_ON_FEATURE_FLAGS. See docs/raw-material-control/MASTER_PLAN.md Phase 1.
MATERIAL_CONTROL_HUB_V1 = "material_control_hub_v1"

# Phase 2A: style/colourway tags, job-work binding, Reuse-Before-Buy + BTB soft warn. Strict, default OFF.
MATERIAL_INBOUND_V2 = "material_inbound_v2"

# Phase 2B: FIFO-layer order allocation + UD utilization event ledger. Strict, default OFF.
MATERIAL_ALLOC_UD_V1 = "material_alloc_ud_v1"

# Phase 3 extras ride on hub + inbound; QC hold/DN draft also use existing QC flag.

# Phase 4: leftover return + Gate/Challan Class 3/4→2→1. Strict, default OFF.
MATERIAL_CONVERSION_V1 = "material_conversion_v1"

# Phase 5: physical count UX + job-work bond transfer + principal claim. Strict, default OFF.
MATERIAL_PHYSICAL_V1 = "material_physical_v1"

# Phase 6: RTV / exchange documents. Strict, default OFF.
MATERIAL_RETURNS_V1 = "material_returns_v1"

# Phase 7: budget plan + leak watchlist + roll/shade. Strict, default OFF.
MATERIAL_BUDGET_PLAN_V1 = "material_budget_plan_v1"

# Phase 7 sub: landed cost lite onto FIFO layers. Strict, default OFF (needs budget plan for UX).
MATERIAL_LANDED_COST_V1 = "material_landed_cost_v1"

# Phase 8: hard BTB/budget/UD/bonded blocks (policy). Strict, default OFF. Live sign-off required.
MATERIAL_COMMITMENT_BLOCK_V1 = "material_commitment_block_v1"

# Advanced Garment Production Control Center (docs plan). All strict, default OFF;
# never add to DEFAULT_ON_FEATURE_FLAGS. Nested flags need prod_control_center_v1 where noted.
PROD_CONTROL_CENTER_V1 = "prod_control_center_v1"
TNA_AUTO_PLAN_V1 = "tna_auto_plan_v1"
MFG_MACHINE_MATCH_V1 = "mfg_machine_match_v1"
CUTTING_LOSS_CONTROL_V1 = "cutting_loss_control_v1"
FLOOR_LIVE_MONITOR_V1 = "floor_live_monitor_v1"
FINISHING_STAGE_WIP_V1 = "finishing_stage_wip_v1"

# Customer portal: buyers see SENT quotations and answer ACCEPT / REQUEST_REVISION (migration 337).
# Strict (only an explicit true switches it on), default OFF; never add to DEFAULT_ON_FEATURE_FLAGS.
CUSTOMER_PORTAL_QUOTATIONS_ENABLED = "customer_portal_quotations_enabled"

# Customer portal read-only Q&A over buyer-safe dashboard counts (Wave 1B).
# Strict (only an explicit true switches it on), default OFF; never add to DEFAULT_ON_FEATURE_FLAGS.
CUSTOMER_PORTAL_AI_QA_V1 = "customer_portal_ai_qa_v1"

# Trade document upload: optional field suggestions after upload (Wave 2). Never auto-transitions stages.
# Strict (only an explicit true switches it on), default OFF; never add to DEFAULT_ON_FEATURE_FLAGS.
TRADE_DOCUMENT_EXTRACT_V1 = "trade_document_extract_v1"

# Dozen-first quotation costing (materials + wastage, 3 CM modes, per-piece quoting, margin-on-FOB; migration 338).
# Strict (only an explicit true switches it on), default OFF; never add to DEFAULT_ON_FEATURE_FLAGS.
# Turn it on only after the downstream readers (revenue, invoices, profitability) are deployed and tested.
QUOTATION_COSTING_ACCURACY_V1 = "quotation_costing_accuracy_v1"

# Structured Tech Pack MVP (POM/measurements, construction notes, attachments, versioned PDF).
# Strict (only an explicit true switches it on), default OFF; never add to DEFAULT_ON_FEATURE_FLAGS.
STRUCTURED_TECH_PACK_V1 = "structured_tech_pack_v1"

# Tenant-scoped outbound HTTP webhooks (HMAC-signed event delivery via Celery).
# Strict (only an explicit true switches it on), default OFF; never add to DEFAULT_ON_FEATURE_FLAGS.
OUTBOUND_WEBHOOKS_V1 = "outbound_webhooks_v1"

# Flags that are on for every tenant (existing and new) unless explicitly set to False.
# API payloads read by the frontend (`/auth/me`, `/settings/config`) fill these in as True when missing.
DEFAULT_ON_FEATURE_FLAGS: tuple[str, ...] = (
    ORDER_COLOR_SIZE_MATRIX_ENABLED,
    COMMISSION_ENGINE_ENABLED,
    TRACEABILITY_ENABLED,
    PACKING_LIST_CARTONS_ENABLED,
    SHOP_FLOOR_SCAN_ENABLED,
    BD_BOND_COMPLIANCE_ENABLED,
    PO_COLOR_SIZE_MATRIX_ENABLED,
    AI_EXCEPTION_AGENTS_ENABLED,
    AI_DASHBOARD_CARDS_ENABLED,
    VOUCHER_ENTRY_ASSIST_ENABLED,
)

KITTING_ENABLED = "kitting_enabled"
CONSIGNMENT_STOCK_ENABLED = "consignment_stock_enabled"

# Benchmark roadmap item 8: requisition -> quotations -> comparative statement -> PO (default OFF).
PROCUREMENT_CS_ENABLED = "procurement_cs_enabled"

# Benchmark roadmap item 12: month (1-12) the financial year starts in; missing = 1 (calendar year).
# Bangladesh companies usually use 7 (July-June).
FISCAL_YEAR_START_MONTH = "fiscal_year_start_month"

# Benchmark roadmap item 13: company VAT Business Identification Number printed on Mushak forms.
VAT_BIN = "vat_bin"

# Benchmark roadmap item 15: Tally-style "save = post" for small teams (default OFF; maker-checker stays the default).
DIRECT_POST_VOUCHERS = "direct_post_vouchers"

# Printed QR codes on vouchers and inventory documents open a public, no-login verification page
# (company, document number, date, status, amount). Default OFF: an admin opts in per tenant.
PUBLIC_DOCUMENT_VERIFICATION_ENABLED = "public_document_verification_enabled"


def is_direct_post_vouchers_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, DIRECT_POST_VOUCHERS)


def is_public_document_verification_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, PUBLIC_DOCUMENT_VERIFICATION_ENABLED)


def _flag_true(feature_flags: Any, key: str) -> bool:
    if not isinstance(feature_flags, dict):
        return False
    return feature_flags.get(key) is True


def _flag_default_true(feature_flags: Any, key: str) -> bool:
    """Enabled unless explicitly set to False (Sprint I3 read-mostly flags)."""
    if not isinstance(feature_flags, dict):
        return True
    if key not in feature_flags:
        return True
    return feature_flags.get(key) is not False


def with_effective_default_flags(feature_flags: Any) -> dict[str, Any]:
    """Copy of ``feature_flags`` with each ``DEFAULT_ON_FEATURE_FLAGS`` key set to True when missing.

    The frontend checks these keys with ``=== true``; filling them here keeps that
    check correct without storing anything. Explicit False values are kept.
    """
    flags = dict(feature_flags) if isinstance(feature_flags, dict) else {}
    for key in DEFAULT_ON_FEATURE_FLAGS:
        if key not in flags:
            flags[key] = True
    # The frontend mirrors get_tenant_rbac_mode; report the effective mode when the tenant has none.
    if RBAC_ENFORCEMENT not in flags and default_rbac_mode() != RBAC_MODE_OFF:
        flags[RBAC_ENFORCEMENT] = default_rbac_mode()
    return flags


def is_order_color_size_matrix_enabled(feature_flags: Any) -> bool:
    return _flag_default_true(feature_flags, ORDER_COLOR_SIZE_MATRIX_ENABLED)


def is_shop_floor_scan_enabled(feature_flags: Any) -> bool:
    return _flag_default_true(feature_flags, SHOP_FLOOR_SCAN_ENABLED)


def is_bd_bond_compliance_enabled(feature_flags: Any) -> bool:
    return _flag_default_true(feature_flags, BD_BOND_COMPLIANCE_ENABLED)


def is_po_color_size_matrix_enabled(feature_flags: Any) -> bool:
    return _flag_default_true(feature_flags, PO_COLOR_SIZE_MATRIX_ENABLED)


def is_ai_exception_agents_enabled(feature_flags: Any) -> bool:
    return _flag_default_true(feature_flags, AI_EXCEPTION_AGENTS_ENABLED)


def is_ai_dashboard_cards_enabled(feature_flags: Any) -> bool:
    return _flag_default_true(feature_flags, AI_DASHBOARD_CARDS_ENABLED)


def is_voucher_entry_assist_enabled(feature_flags: Any) -> bool:
    return _flag_default_true(feature_flags, VOUCHER_ENTRY_ASSIST_ENABLED)


def is_ai_agent_mode_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, AI_AGENT_MODE_ENABLED)


def is_ai_spec_cache_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, AI_SPEC_CACHE_V1)


def is_ai_analytical_query_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, AI_ANALYTICAL_QUERY_V1)


def is_ai_diagnostic_advisor_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, AI_DIAGNOSTIC_ADVISOR_V1)


def is_ai_predictive_forecast_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, AI_PREDICTIVE_FORECAST_V1)


def is_ai_whatif_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, AI_WHATIF_V1)


def is_ai_ortools_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, AI_ORTOOLS_V1)


def is_ai_proactive_monitors_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, AI_PROACTIVE_MONITORS_V1)


def is_ai_exec_briefing_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, AI_EXEC_BRIEFING_V1)


def is_ai_decision_lifecycle_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, AI_DECISION_LIFECYCLE_V1)


def is_ai_token_invoice_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, AI_TOKEN_INVOICE_V1)


def is_ai_instant_answer_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, AI_INSTANT_ANSWER_V1)


def is_ai_untrusted_tool_data_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, AI_UNTRUSTED_TOOL_DATA_V1)


def is_ai_agent_budget_charge_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, AI_AGENT_BUDGET_CHARGE_V1)


def is_completion_forecast_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, COMPLETION_FORECAST_V1)


def is_ai_chat_suggestions_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, AI_CHAT_SUGGESTIONS_V1)


def is_ai_chat_response_cache_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, AI_CHAT_RESPONSE_CACHE_V1)


def is_ai_chat_streaming_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, AI_CHAT_STREAMING_V1)


def is_ai_tenant_knowledge_upload_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, AI_TENANT_KNOWLEDGE_UPLOAD_V1)


def is_ai_unified_tool_registry_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, AI_UNIFIED_TOOL_REGISTRY_V1)


def is_mcp_tenant_readonly_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, MCP_TENANT_READONLY_V1)


def is_mcp_finance_hr_read_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, MCP_FINANCE_HR_READ_V1)


def is_webmcp_app_bridge_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, WEBMCP_APP_BRIDGE_V1)


def is_ai_l4_draft_inquiry_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, AI_L4_DRAFT_INQUIRY_V1)


def is_ai_unified_approvals_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, AI_UNIFIED_APPROVALS_ENABLED)


def is_buyer_ar_scorecard_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, BUYER_AR_SCORECARD_V1)


def is_ai_scorecard_nightly_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, AI_SCORECARD_NIGHTLY_V1)


def is_ai_prediction_log_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, AI_PREDICTION_LOG_V1)


def is_btb_cash_coverage_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, BTB_CASH_COVERAGE_V1)


def is_order_risk_score_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, ORDER_RISK_SCORE_V1)


# P1-5 start readiness: material short before a line plan starts (read-only GET + alert rule; default OFF).
START_READINESS_ALERTS_V1 = "start_readiness_alerts_enabled"


def is_start_readiness_alerts_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, START_READINESS_ALERTS_V1)


# P1-6 daily executive briefing (deterministic facts + template; numeric guard). Default OFF, strict true.
DAILY_EXECUTIVE_BRIEF_V1 = "daily_executive_brief_v1"
# Optional LLM rewrite of the template; only used when the brief flag is also on. The rewrite must pass the
# numeric guard or the template is shown. Default OFF, strict true.
DAILY_BRIEF_LLM_V1 = "daily_brief_llm_v1"


def is_daily_executive_brief_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, DAILY_EXECUTIVE_BRIEF_V1)


def is_daily_brief_llm_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, DAILY_BRIEF_LLM_V1)


# P1-7 dead-stock action list (read-only rules on the stock aging report; no stock or GL writes). Default OFF, strict.
DEAD_STOCK_ACTIONS_V1 = "dead_stock_actions_v1"


def is_dead_stock_actions_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, DEAD_STOCK_ACTIONS_V1)


def is_manufacturing_intelligence_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, MANUFACTURING_INTELLIGENCE_V1)


def is_planning_math_v2_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, PLANNING_MATH_V2)


def is_mfg_order_bom_readiness_v2_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, MFG_ORDER_BOM_READINESS_V2)


def is_mfg_material_allocation_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, MFG_MATERIAL_ALLOCATION_V1)


def is_mfg_integrated_planning_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, MFG_INTEGRATED_PLANNING_V1)


def is_mfg_plan_four_eyes_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, MFG_PLAN_FOUR_EYES)


def is_mfg_cost_intelligence_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, MFG_COST_INTELLIGENCE_V1)


def is_mfg_financial_readiness_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, MFG_FINANCIAL_READINESS_V1)


def is_mfg_predictive_intelligence_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, MFG_PREDICTIVE_INTELLIGENCE_V1)


def is_mfg_predictive_ai_text_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, MFG_PREDICTIVE_AI_TEXT_V1)


def is_mfg_advanced_planning_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, MFG_ADVANCED_PLANNING_V1)


def is_mgmt_performance_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, MGMT_PERFORMANCE_V1)


def is_manpower_control_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, MANPOWER_CONTROL_V1)


def is_manpower_quota_enforcement_v1_enabled(feature_flags: Any) -> bool:
    """Nested: only on when master manpower_control_v1 is also strict-true."""
    return is_manpower_control_v1_enabled(feature_flags) and _flag_true(
        feature_flags, MANPOWER_QUOTA_ENFORCEMENT_V1
    )


def is_crew_gap_ot_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, CREW_GAP_OT_V1)


def is_manpower_floor_suggested_v1_enabled(feature_flags: Any) -> bool:
    return is_manpower_control_v1_enabled(feature_flags) and _flag_true(
        feature_flags, MANPOWER_FLOOR_SUGGESTED_V1
    )


def is_manpower_smv_panel_v1_enabled(feature_flags: Any) -> bool:
    return is_manpower_control_v1_enabled(feature_flags) and _flag_true(
        feature_flags, MANPOWER_SMV_PANEL_V1
    )


def is_user_authority_classes_v1_enabled(feature_flags: Any) -> bool:
    """Strict: only explicit True enables fixed-class authority (Super + Class 1-4)."""
    return _flag_true(feature_flags, USER_AUTHORITY_CLASSES_V1)


def is_hr_reminders_v1_enabled(feature_flags: Any) -> bool:
    """Strict: probation / contract / document expiry reminders (needs authority classes)."""
    return is_user_authority_classes_v1_enabled(feature_flags) and _flag_true(feature_flags, HR_REMINDERS_V1)


def is_hr_analytics_v1_enabled(feature_flags: Any) -> bool:
    """Strict: HR analytics panels (needs authority classes)."""
    return is_user_authority_classes_v1_enabled(feature_flags) and _flag_true(feature_flags, HR_ANALYTICS_V1)


def is_hr_delegation_v1_enabled(feature_flags: Any) -> bool:
    """Strict: Class 1/2 approval delegation (needs authority classes)."""
    return is_user_authority_classes_v1_enabled(feature_flags) and _flag_true(feature_flags, HR_DELEGATION_V1)


def is_kpi_engine_v1_enabled(feature_flags: Any) -> bool:
    """Strict: governed KPI engine (docs/kpi-platform/)."""
    return _flag_true(feature_flags, KPI_ENGINE_V1)


def is_kpi_predictive_v1_enabled(feature_flags: Any) -> bool:
    """Strict: KPI predictions; requires kpi_engine_v1."""
    return is_kpi_engine_v1_enabled(feature_flags) and _flag_true(feature_flags, KPI_PREDICTIVE_V1)


def is_quotation_costing_accuracy_v1_enabled(feature_flags: Any) -> bool:
    """Strict: dozen-first quotation costing engine; default OFF."""
    return _flag_true(feature_flags, QUOTATION_COSTING_ACCURACY_V1)


def is_customer_portal_quotations_enabled(feature_flags: Any) -> bool:
    """Strict: only an explicit ``true`` enables buyer quotation responses in the customer portal."""
    return _flag_true(feature_flags, CUSTOMER_PORTAL_QUOTATIONS_ENABLED)


def is_customer_portal_ai_qa_v1_enabled(feature_flags: Any) -> bool:
    """Strict: buyer portal Q&A over dashboard counts only; default OFF."""
    return _flag_true(feature_flags, CUSTOMER_PORTAL_AI_QA_V1)


def is_trade_document_extract_v1_enabled(feature_flags: Any) -> bool:
    """Strict: optional post-upload field suggestions on TradeDocument; default OFF."""
    return _flag_true(feature_flags, TRADE_DOCUMENT_EXTRACT_V1)


def is_inbound_job_work_v1_enabled(feature_flags: Any) -> bool:
    """Strict: inbound Job Work (CMT) hub; default OFF."""
    return _flag_true(feature_flags, INBOUND_JOB_WORK_V1)


def is_inquiry_workbench_v1_enabled(feature_flags: Any) -> bool:
    """Strict: guided Inquiry workbench UI; default OFF."""
    return _flag_true(feature_flags, INQUIRY_WORKBENCH_V1)


def is_structured_tech_pack_v1_enabled(feature_flags: Any) -> bool:
    """Strict: structured Tech Pack authoring + PDF; default OFF."""
    return _flag_true(feature_flags, STRUCTURED_TECH_PACK_V1)


def is_outbound_webhooks_v1_enabled(feature_flags: Any) -> bool:
    """Strict: outbound HMAC webhook delivery; default OFF."""
    return _flag_true(feature_flags, OUTBOUND_WEBHOOKS_V1)


def is_material_control_hub_v1_enabled(feature_flags: Any) -> bool:
    """Strict: Material Control hub (read-only Phase 1); default OFF."""
    return _flag_true(feature_flags, MATERIAL_CONTROL_HUB_V1)


def is_material_inbound_v2_enabled(feature_flags: Any) -> bool:
    """Strict: style tags / Reuse-Before-Buy / BTB warn / job-work binding; default OFF."""
    return _flag_true(feature_flags, MATERIAL_INBOUND_V2)


def is_material_alloc_ud_v1_enabled(feature_flags: Any) -> bool:
    """Strict: FIFO-layer allocation + UD event ledger; default OFF."""
    return _flag_true(feature_flags, MATERIAL_ALLOC_UD_V1)


def is_material_conversion_v1_enabled(feature_flags: Any) -> bool:
    """Strict: leftover return + Gate/Challan class chain; default OFF."""
    return _flag_true(feature_flags, MATERIAL_CONVERSION_V1)


def is_material_physical_v1_enabled(feature_flags: Any) -> bool:
    """Strict: physical count + JW bond transfer + principal claim; default OFF."""
    return _flag_true(feature_flags, MATERIAL_PHYSICAL_V1)


def is_material_returns_v1_enabled(feature_flags: Any) -> bool:
    """Strict: RTV / exchange docs; default OFF."""
    return _flag_true(feature_flags, MATERIAL_RETURNS_V1)


def is_material_budget_plan_v1_enabled(feature_flags: Any) -> bool:
    """Strict: budget plan UX + leak watchlist + roll/shade; default OFF."""
    return _flag_true(feature_flags, MATERIAL_BUDGET_PLAN_V1)


def is_material_landed_cost_v1_enabled(feature_flags: Any) -> bool:
    """Strict: allocate freight/duty onto GRN FIFO layers; default OFF."""
    return _flag_true(feature_flags, MATERIAL_LANDED_COST_V1)


def is_prod_control_center_v1_enabled(feature_flags: Any) -> bool:
    """Strict: unified Production Control Center hub; default OFF."""
    return _flag_true(feature_flags, PROD_CONTROL_CENTER_V1)


def is_tna_auto_plan_v1_enabled(feature_flags: Any) -> bool:
    """Strict: calendar-aware TNA re-plan + slip cascade; default OFF."""
    return _flag_true(feature_flags, TNA_AUTO_PLAN_V1)


def is_mfg_machine_match_v1_enabled(feature_flags: Any) -> bool:
    """Strict: OB vs line machine-content similarity; default OFF."""
    return _flag_true(feature_flags, MFG_MACHINE_MATCH_V1)


def is_cutting_loss_control_v1_enabled(feature_flags: Any) -> bool:
    """Strict: CAD/marker process-loss governance; default OFF."""
    return _flag_true(feature_flags, CUTTING_LOSS_CONTROL_V1)


def is_floor_live_monitor_v1_enabled(feature_flags: Any) -> bool:
    """Strict: live hourly floor + DHU board; default OFF."""
    return _flag_true(feature_flags, FLOOR_LIVE_MONITOR_V1)


def is_finishing_stage_wip_v1_enabled(feature_flags: Any) -> bool:
    """Strict: finishing/packing stage WIP ledger; default OFF."""
    return _flag_true(feature_flags, FINISHING_STAGE_WIP_V1)


def is_material_commitment_block_v1_enabled(feature_flags: Any) -> bool:
    """Strict: hard commitment / UD / bonded blocks; default OFF."""
    return _flag_true(feature_flags, MATERIAL_COMMITMENT_BLOCK_V1)


def is_packing_list_cartons_enabled(feature_flags: Any) -> bool:
    return _flag_default_true(feature_flags, PACKING_LIST_CARTONS_ENABLED)


def is_traceability_enabled(feature_flags: Any) -> bool:
    return _flag_default_true(feature_flags, TRACEABILITY_ENABLED)


def is_commission_engine_enabled(feature_flags: Any) -> bool:
    return _flag_default_true(feature_flags, COMMISSION_ENGINE_ENABLED)


def is_tna_event_sync_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, TNA_EVENT_SYNC)


def is_require_order_id_on_shop_floor(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, REQUIRE_ORDER_ID_ON_SHOP_FLOOR)


def is_line_allocation_confirm_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, LINE_ALLOCATION_CONFIRM_ENABLED)


def is_sample_approval_gates_for_po(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, SAMPLE_APPROVAL_GATES_FOR_PO)


def is_capa_blocks_challan(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, CAPA_BLOCKS_CHALLAN)


def is_payroll_auto_calculate_enabled(feature_flags: Any) -> bool:
    """Strict: only explicit True enables apply (missing / false / other → off)."""
    return _flag_true(feature_flags, PAYROLL_AUTO_CALCULATE_ENABLED)


def is_payroll_four_eyes_enabled(feature_flags: Any) -> bool:
    """Strict: only explicit True turns on the payroll maker-checker rule."""
    return _flag_true(feature_flags, PAYROLL_FOUR_EYES_APPROVAL)


def is_hr_employee_change_approval_enabled(feature_flags: Any) -> bool:
    """Strict: only explicit True routes employee amendments through Tier 1 / Tier 2 approval."""
    return _flag_true(feature_flags, HR_EMPLOYEE_CHANGE_APPROVAL)


def is_strict_sensitive_permissions(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, STRICT_SENSITIVE_PERMISSIONS)


def is_demo_mode_enabled(feature_flags: Any) -> bool:
    """Show Demo Mode banner when flag is explicitly true."""
    return _flag_true(feature_flags, DEMO_MODE_ENABLED)


def default_rbac_mode() -> Literal["off", "shadow", "enforce"]:
    """Mode for tenants without their own ``rbac_enforcement`` flag (env RBAC_DEFAULT_MODE, default off)."""
    from app.config import get_settings

    raw = str(getattr(get_settings(), "rbac_default_mode", "") or "").strip().lower()
    return raw if raw in RBAC_MODES else RBAC_MODE_OFF  # type: ignore[return-value]


def get_tenant_rbac_mode(feature_flags: Any) -> Literal["off", "shadow", "enforce"]:
    """Return normalized RBAC mode from tenant feature flags (fallback: ``default_rbac_mode()``)."""
    if not isinstance(feature_flags, dict):
        return default_rbac_mode()
    raw = feature_flags.get(RBAC_ENFORCEMENT)
    if isinstance(raw, str):
        normalized = raw.strip().lower()
        if normalized in RBAC_MODES:
            return normalized  # type: ignore[return-value]
    return default_rbac_mode()


def is_single_session_enforced(feature_flags: Any) -> bool:
    """Return True if single-session login enforcement applies (global setting or tenant flag)."""
    from app.config import get_settings

    if get_settings().single_session_global:
        return True
    if not isinstance(feature_flags, dict):
        return False
    return feature_flags.get(SINGLE_SESSION_ENFORCED) is True


def is_stock_snapshot_reads_enabled(feature_flags: Any) -> bool:
    """When True, inventory stock-summary helpers may read precomputed snapshot rows (default off)."""
    if not isinstance(feature_flags, dict):
        return False
    return feature_flags.get(STOCK_SNAPSHOT_READS) is True


def get_budget_enforcement_mode(feature_flags: Any) -> Literal["off", "warn", "block"]:
    """Return budget enforcement mode from tenant feature flags (safe default: off)."""
    if not isinstance(feature_flags, dict):
        return BUDGET_MODE_OFF
    raw = feature_flags.get(BUDGET_ENFORCEMENT_MODE)
    if isinstance(raw, str):
        normalized = raw.strip().lower()
        if normalized in BUDGET_ENFORCEMENT_MODES:
            return normalized  # type: ignore[return-value]
    return BUDGET_MODE_OFF


def is_budget_enforcement_v2_enabled(feature_flags: Any) -> bool:
    return _flag_default_true(feature_flags, BUDGET_ENFORCEMENT_V2)


# Bill-wise AR/AP source for "Sundry Debtors / Creditors due till today" (Ratio Analysis) and the Control Tower
# overdue receivable / payable cards (PLAN open question 8). An explicit value wins; unset = the standard bill-wise
# source chosen automatically (`resolve_finance_ar_ap_due_source`).
FINANCE_AR_AP_DUE_SOURCE = "finance_ar_ap_due_source"
AR_AP_DUE_SOURCE_OUTSTANDING_BILLS = "outstanding_bills"
AR_AP_DUE_SOURCE_PARTY_LEDGER = "party_ledger"
AR_AP_DUE_SOURCE_BILL_REFERENCES = "bill_references"
FINANCE_AR_AP_DUE_SOURCES: tuple[str, str, str] = (
    AR_AP_DUE_SOURCE_OUTSTANDING_BILLS,
    AR_AP_DUE_SOURCE_PARTY_LEDGER,
    AR_AP_DUE_SOURCE_BILL_REFERENCES,
)


def get_finance_ar_ap_due_source(feature_flags: Any) -> str | None:
    """The chosen AR/AP due source, or None when unset / not one of FINANCE_AR_AP_DUE_SOURCES."""
    if not isinstance(feature_flags, dict):
        return None
    raw = feature_flags.get(FINANCE_AR_AP_DUE_SOURCE)
    if isinstance(raw, str):
        normalized = raw.strip().lower()
        if normalized in FINANCE_AR_AP_DUE_SOURCES:
            return normalized
    return None


def resolve_finance_ar_ap_due_source(feature_flags: Any) -> tuple[str, bool]:
    """(source, automatic). The explicit setting wins; unset = party_ledger when the party ledger is strictly on,
    else outstanding_bills (the standard bill-wise source of each setup)."""
    explicit = get_finance_ar_ap_due_source(feature_flags)
    if explicit is not None:
        return explicit, False
    if is_party_ledger_enabled(feature_flags):
        return AR_AP_DUE_SOURCE_PARTY_LEDGER, True
    return AR_AP_DUE_SOURCE_OUTSTANDING_BILLS, True


def is_auto_post_wip_journal_enabled(feature_flags: Any) -> bool:
    """WIP→GL auto-post is on unless the flag is explicitly False (missing key ⇒ True)."""
    if not isinstance(feature_flags, dict):
        return True
    return feature_flags.get(AUTO_POST_WIP_JOURNAL) is not False


def is_party_ledger_enabled(feature_flags: Any) -> bool:
    """Strict: only explicit True enables party ledger (default off)."""
    return _flag_true(feature_flags, PARTY_LEDGER_ENABLED)


def is_party_ledger_auto_allocate(feature_flags: Any) -> bool:
    """FIFO auto-allocate when party ledger is enabled, unless auto_allocate is explicitly False."""
    if not is_party_ledger_enabled(feature_flags):
        return False
    if not isinstance(feature_flags, dict):
        return True
    return feature_flags.get(PARTY_LEDGER_AUTO_ALLOCATE) is not False


def is_party_ledger_interest_calc(feature_flags: Any) -> bool:
    """Interest calc only when both master flag and interest flag are True."""
    return is_party_ledger_enabled(feature_flags) and _flag_true(feature_flags, PARTY_LEDGER_INTEREST_CALC)


def is_coa_ledger_interest_v1_enabled(feature_flags: Any) -> bool:
    """COA Asset/Liability interest only when the flag is exactly True."""
    return _flag_true(feature_flags, COA_LEDGER_INTEREST_V1)


def is_finance_sub_ledger_tracking_v1_enabled(feature_flags: Any) -> bool:
    """Sub-accounts and draft bill references only when the flag is exactly True."""
    return _flag_true(feature_flags, FINANCE_SUB_LEDGER_TRACKING_V1)


def is_stock_hierarchy_enabled(feature_flags: Any) -> bool:
    """Strict: only explicit True enables stock hierarchy / godown matrix APIs (default off)."""
    return _flag_true(feature_flags, STOCK_HIERARCHY_ENABLED)


def is_batch_tracking_enabled(feature_flags: Any) -> bool:
    """Physical batch create/allocate on GRN/DC (default off). Independent of hierarchy flag."""
    return _flag_true(feature_flags, BATCH_TRACKING_ENABLED)


def is_gst_system_enabled(feature_flags: Any) -> bool:
    """Strict: only explicit True enables GST/tax ledger APIs (default off)."""
    return _flag_true(feature_flags, GST_SYSTEM_ENABLED)


def is_auto_tax_calculation(feature_flags: Any) -> bool:
    """Auto tax on voucher create/update when GST is enabled, unless explicitly False."""
    if not is_gst_system_enabled(feature_flags):
        return False
    if not isinstance(feature_flags, dict):
        return True
    return feature_flags.get(AUTO_TAX_CALCULATION) is not False


def get_gst_settings(feature_flags: Any) -> dict[str, Any]:
    """Tenant GST registration settings stored under feature_flags.gst_settings."""
    if not isinstance(feature_flags, dict):
        return {}
    raw = feature_flags.get(GST_SETTINGS_KEY)
    return dict(raw) if isinstance(raw, dict) else {}


def is_credit_debit_note_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, CREDIT_DEBIT_NOTE_ENABLED)


def is_stock_transfer_voucher_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, STOCK_TRANSFER_VOUCHER_ENABLED)


def is_memorandum_voucher_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, MEMORANDUM_VOUCHER_ENABLED)


def is_optional_voucher_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, OPTIONAL_VOUCHER_ENABLED)


def is_post_dated_voucher_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, POST_DATED_VOUCHER_ENABLED)


def is_recurring_voucher_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, RECURRING_VOUCHER_ENABLED)


def is_voucher_class_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, VOUCHER_CLASS_ENABLED)


def is_tds_system_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, TDS_SYSTEM_ENABLED)


def is_tds_split_in_payment_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, TDS_SPLIT_IN_PAYMENT)


def is_payroll_gross_posting_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, PAYROLL_GROSS_POSTING)


def is_payroll_lop_enabled(feature_flags: Any) -> bool:
    """Loss of pay is on unless the tenant explicitly sets ``payroll_lop_enabled`` to False."""
    return _flag_default_true(feature_flags, PAYROLL_LOP_ENABLED)


def is_payroll_ot_from_salary_enabled(feature_flags: Any) -> bool:
    """Strict: only explicit True prices overtime from salary (default off)."""
    return _flag_true(feature_flags, PAYROLL_OT_FROM_SALARY_ENABLED)


def is_hr_bd_salary_tds_enabled(feature_flags: Any) -> bool:
    """Strict: only an explicit True deducts Bangladesh salary TDS in payroll (default off)."""
    return _flag_true(feature_flags, HR_BD_SALARY_TDS_ENABLED)


def _positive_number_setting(feature_flags: Any, key: str, default: float) -> float:
    if not isinstance(feature_flags, dict):
        return default
    raw = feature_flags.get(key)
    if isinstance(raw, bool):
        return default
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


def get_hr_ot_hours_per_month(feature_flags: Any) -> float:
    """Hours in a month used to turn monthly salary into an hourly rate (default 208)."""
    return _positive_number_setting(feature_flags, HR_OT_HOURS_PER_MONTH, float(DEFAULT_HR_OT_HOURS_PER_MONTH))


def get_hr_ot_multiplier(feature_flags: Any) -> float:
    """Overtime multiplier when an OT entry has no overtime rule (default 2)."""
    return _positive_number_setting(feature_flags, HR_OT_MULTIPLIER, float(DEFAULT_HR_OT_MULTIPLIER))


def is_statutory_payroll_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, STATUTORY_PAYROLL_ENABLED)


def is_compliance_tracking_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, COMPLIANCE_TRACKING_ENABLED)


def is_age_verification_required(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, AGE_VERIFICATION_REQUIRED)


def is_medical_certificate_tracking_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, MEDICAL_CERTIFICATE_TRACKING_ENABLED)


def is_ocr_cv_extraction_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, OCR_CV_EXTRACTION_ENABLED)


def is_ocr_id_extraction_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, OCR_ID_EXTRACTION_ENABLED)


def is_ocr_medical_extraction_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, OCR_MEDICAL_EXTRACTION_ENABLED)


def is_ai_attendance_analysis_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, AI_ATTENDANCE_ANALYSIS_ENABLED)


def is_ai_turnover_prediction_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, AI_TURNOVER_PREDICTION_ENABLED)


def is_ai_payroll_anomaly_detection_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, AI_PAYROLL_ANOMALY_DETECTION_ENABLED)


def is_ai_compliance_risk_prediction_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, AI_COMPLIANCE_RISK_PREDICTION_ENABLED)


def is_auto_document_generation_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, AUTO_DOCUMENT_GENERATION_ENABLED)


def is_hr_onboarding_workspace_v2_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, HR_ONBOARDING_WORKSPACE_V2)


def is_hr_month_end_attendance_override_v1_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, HR_MONTH_END_ATTENDANCE_OVERRIDE_V1)


def is_mobile_ui_v2_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, MOBILE_UI_V2)


def is_finance_hubs_v2_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, FINANCE_HUBS_V2)


def is_finance_statements_v2_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, FINANCE_STATEMENTS_V2)


def is_finance_control_tower_v2_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, FINANCE_CONTROL_TOWER_V2)


def is_finance_budget_analytics_v2_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, FINANCE_BUDGET_ANALYTICS_V2)


def is_finance_ai_insights_v2_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, FINANCE_AI_INSIGHTS_V2)


def is_mis_reports_enabled(feature_flags: Any) -> bool:
    """MIS reports are on unless explicitly set to False (missing key ⇒ True)."""
    if not isinstance(feature_flags, dict):
        return True
    return feature_flags.get(MIS_REPORTS_ENABLED) is not False


def is_mrp_engine_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, MRP_ENGINE_ENABLED)


def is_procurement_cs_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, PROCUREMENT_CS_ENABLED)


def is_auto_reorder_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, AUTO_REORDER_ENABLED)


def is_inter_department_transfer_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, INTER_DEPARTMENT_TRANSFER_ENABLED)


def is_process_loss_tracking_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, PROCESS_LOSS_TRACKING_ENABLED)


def is_job_work_costing_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, JOB_WORK_COSTING_ENABLED)


def is_grn_quality_inspection_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, GRN_QUALITY_INSPECTION_ENABLED)


def is_abc_analysis_enabled(feature_flags: Any) -> bool:
    return _flag_default_true(feature_flags, ABC_ANALYSIS_ENABLED)


def is_eoq_calculation_enabled(feature_flags: Any) -> bool:
    return _flag_default_true(feature_flags, EOQ_CALCULATION_ENABLED)


def is_stock_aging_enabled(feature_flags: Any) -> bool:
    return _flag_default_true(feature_flags, STOCK_AGING_ENABLED)


def is_cycle_counting_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, CYCLE_COUNTING_ENABLED)


def is_serial_tracking_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, SERIAL_TRACKING_ENABLED)


def is_alert_scan_compact_log(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, ALERT_SCAN_COMPACT_LOG)


def is_kitting_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, KITTING_ENABLED)


def is_consignment_stock_enabled(feature_flags: Any) -> bool:
    return _flag_true(feature_flags, CONSIGNMENT_STOCK_ENABLED)


def get_eoq_ordering_cost(feature_flags: Any, default: float = 100.0) -> float:
    if not isinstance(feature_flags, dict):
        return default
    raw = feature_flags.get(EOQ_ORDERING_COST)
    try:
        v = float(raw)
        return v if v > 0 else default
    except (TypeError, ValueError):
        return default


def get_eoq_holding_cost_rate(feature_flags: Any, default: float = 0.10) -> float:
    if not isinstance(feature_flags, dict):
        return default
    raw = feature_flags.get(EOQ_HOLDING_COST_RATE)
    try:
        v = float(raw)
        return v if v > 0 else default
    except (TypeError, ValueError):
        return default


# --- Write-time validation -------------------------------------------------
# Whitelist of feature_flag keys whose value is an enum string. Writes go
# through ``normalize_feature_flags`` so the canonical form (``strip().lower()``)
# is what actually lands in the JSON column. Readers like
# ``get_tenant_rbac_mode`` keep tolerating legacy non-canonical values for
# backward compatibility, but new writes must be canonical.
ENUM_FEATURE_FLAG_VALUES: dict[str, frozenset[str]] = {
    RBAC_ENFORCEMENT: frozenset(RBAC_MODES),
    BUDGET_ENFORCEMENT_MODE: frozenset(BUDGET_ENFORCEMENT_MODES),
    FINANCE_AR_AP_DUE_SOURCE: frozenset(FINANCE_AR_AP_DUE_SOURCES),
}


def normalize_feature_flag_value(key: str, value: Any) -> Any:
    """Validate + canonicalize a single feature_flag value at write-time.

    For known enum keys (currently ``rbac_enforcement``), a string value is
    trimmed and lowercased before being checked against the allowed set.
    Anything else is rejected with ``ValueError`` so the caller can surface
    a 400. Unknown keys (e.g. brand-new flags this validator hasn't been
    taught about yet) and ``None`` values pass through untouched, which keeps
    feature rollouts forward-compatible.
    """
    if key == VAT_BIN and value is not None:
        cleaned = str(value).strip().replace("-", "").replace(" ", "")
        if cleaned == "":
            return None
        if not cleaned.isdigit() or not 9 <= len(cleaned) <= 13:
            raise ValueError(f"feature_flags['{key}'] must be a 9-13 digit BIN (got {value!r})")
        return cleaned
    if key == FISCAL_YEAR_START_MONTH and value is not None:
        try:
            month = int(value)
        except (TypeError, ValueError):
            raise ValueError(f"feature_flags['{key}'] must be a month number 1-12") from None
        if isinstance(value, bool) or not 1 <= month <= 12 or float(value) != month:
            raise ValueError(f"feature_flags['{key}'] must be a month number 1-12 (got {value!r})")
        return month
    allowed = ENUM_FEATURE_FLAG_VALUES.get(key)
    if allowed is None or value is None:
        return value
    if not isinstance(value, str):
        raise ValueError(
            f"feature_flags['{key}'] must be one of {sorted(allowed)} "
            f"(got {type(value).__name__})"
        )
    normalized = value.strip().lower()
    if normalized not in allowed:
        raise ValueError(
            f"feature_flags['{key}'] must be one of {sorted(allowed)} (got '{value}')"
        )
    return normalized


def normalize_feature_flags(payload: Any) -> dict[str, Any] | None:
    """Validate + canonicalize an entire feature_flags payload.

    Returns ``None`` when ``payload`` is ``None`` (caller didn't ask to
    change flags). Raises ``ValueError`` if the payload isn't a JSON object
    or any enum-keyed value is invalid.
    """
    if payload is None:
        return None
    if not isinstance(payload, dict):
        raise ValueError("feature_flags must be a JSON object")
    return {key: normalize_feature_flag_value(key, value) for key, value in payload.items()}

import type { LucideIcon } from "lucide-react";
import {
  LayoutDashboard,
  LayoutGrid,
  Package,
  Users,
  ClipboardList,
  ShoppingCart,
  Shirt,
  Calculator,
  FileText,
  Settings,
  TrendingUp,
  Calendar,
  Factory,
  Shield,
  Truck,
  DollarSign,
  BarChart3,
  CheckSquare,
  Clock,
  CreditCard,
  Target,
  FileBarChart,
  Globe,
  Banknote,
  FolderTree,
  BookOpen,
  Scissors,
  ClipboardCheck,
  Layers,
  AlertTriangle,
  ArrowRightLeft,
  Activity,
  Zap,
  UserCheck,
  Landmark,
  PieChart,
  FileSpreadsheet,
  Gauge,
  PackageCheck,
  Cog,
  FlaskConical,
  RotateCcw,
  ShieldCheck,
  ExternalLink,
  Wrench,
  UserCog,
  HardDrive,
  Building2,
  Boxes,
  Menu,
  SlidersHorizontal,
  Droplets,
  PlusCircle,
  Sparkles,
  LifeBuoy,
  Recycle,
  GitBranch,
  Percent,
  PenLine,
  Webhook,
} from "lucide-react";
import { getHrHub, hrHubHref, type HrHubId } from "@/components/hr/kit/hrHubs";
import { canSeeBulkTenantOnboarding } from "@/pages/settings/settingsNavConfig";

export type TenantTypeFilter = "manufacturer" | "buying_house" | "both";

export interface NavItem {
  icon: LucideIcon;
  label: string;
  href: string;
  /** When true, only `pathname === href` counts as active (see `isSidebarNavItemActive`). */
  exact?: boolean;
  /** Small label e.g. "Soon" for routes not yet implemented. */
  badge?: string;
  visibleFor?: TenantTypeFilter[];
  /** If set, link is shown only when this key is in tenant production settings (`enabled_optional_units`). */
  productionUnitKey?: string;
  /** Hide when `me.feature_flags.trade_enabled === false` (Export/Import trade + logistics). */
  hideWhenTradeDisabled?: boolean;
  /** Show only when `me.feature_flags[this key] === true` (e.g. `control_tower_enabled`). */
  requiresFeatureFlag?: string;
  /** Show when any of these feature flags is true (OR). */
  requiresAnyFeatureFlag?: string[];
  /** With `productionUnitKey: "knitting"`, also require `me.feature_flags.knitting_enabled === true` (hub page). */
  requiresKnittingTenantFeature?: boolean;
  /** Hide when `me.feature_flags[this key] === false` (default-on flags such as `mis_reports_enabled`). */
  hideWhenFeatureFlagFalse?: string;
  /** Show only for platform operators / platform-admin session (Bulk tenant onboarding). */
  platformAdminOnly?: boolean;
}

/** Nested groups under a section (e.g. HR sub-menus). */
export interface NavSubsection {
  label: string;
  items: NavItem[];
}

export interface MenuSection {
  section: string;
  icon: LucideIcon;
  directLink?: string;
  items: NavItem[];
  /** When set, render collapsible sub-groups instead of a flat item list. */
  subsections?: NavSubsection[];
  visibleFor?: TenantTypeFilter[];
  /**
   * Left out of the phone / tablet More menu when the tenant flag `mobile_ui_v2` is on.
   * Navigation only: the desktop sidebar, header search, routes and permissions are unchanged.
   */
  hideInMobileMenu?: boolean;
}

export interface BottomNavItem {
  key: string;
  icon: LucideIcon;
  label: string;
  href: string;
  exact?: boolean;
  matchPrefixes?: string[];
  visibleFor?: TenantTypeFilter[];
  isMore?: boolean;
  /** Same RBAC key as the matching sidebar section; checked only while RBAC is enforced. */
  permissionKey?: string;
  /** Sidebar section this tab belongs to; with `mobile_ui_v2` the tab shows only while that section is visible. */
  section?: string;
}

const PREFIX = "/app";

/** Sidebar link for an HR hub; label, icon and route come from `hrHubs.ts`. */
function hrHubNavItem(id: HrHubId): NavItem {
  const hub = getHrHub(id);
  return { icon: hub.icon, label: hub.label, href: hrHubHref(hub) };
}

/** Active state for sidebar links: avoids `/app/inventory` matching every inventory sub-route. */
/** Sidebar / mobile nav: tenant type + optional production unit entitlement. */
export function isNavItemVisibleForTenant(
  item: NavItem,
  tenantType: TenantTypeFilter,
  enabledOptionalProductionUnits: string[],
  featureFlags?: Record<string, boolean | string | number | null> | null,
  roleName?: string | null,
): boolean {
  const filter = item.visibleFor;
  if (filter && filter.length > 0) {
    if (tenantType !== "both" && !filter.includes(tenantType)) return false;
  }
  if (item.productionUnitKey && !enabledOptionalProductionUnits.includes(item.productionUnitKey)) return false;
  if (item.hideWhenTradeDisabled && featureFlags && featureFlags.trade_enabled === false) return false;
  if (item.requiresFeatureFlag) {
    if (!featureFlags || featureFlags[item.requiresFeatureFlag] !== true) return false;
  }
  if (item.requiresAnyFeatureFlag && item.requiresAnyFeatureFlag.length > 0) {
    if (!featureFlags || !item.requiresAnyFeatureFlag.some((k) => featureFlags[k] === true)) return false;
  }
  if (item.requiresKnittingTenantFeature) {
    if (!featureFlags || featureFlags.knitting_enabled !== true) return false;
  }
  if (item.hideWhenFeatureFlagFalse && featureFlags?.[item.hideWhenFeatureFlagFalse] === false) return false;
  if (item.platformAdminOnly && !canSeeBulkTenantOnboarding(roleName)) return false;
  return true;
}

export function isSidebarNavItemActive(pathname: string, href: string, exact?: boolean): boolean {
  if (exact) return pathname === href;
  if (pathname === href) return true;
  if (href === `${PREFIX}/inventory`) {
    return pathname === `${PREFIX}/inventory/items`;
  }
  if (href !== PREFIX && pathname.startsWith(`${href}/`)) return true;
  return false;
}

export const menuSections: MenuSection[] = [
  {
    section: "Dashboard",
    icon: LayoutDashboard,
    directLink: `${PREFIX}`,
    items: [],
  },
  {
    section: "Support",
    icon: LifeBuoy,
    items: [
      { icon: ClipboardList, label: "My tickets", href: `${PREFIX}/support/tickets` },
      { icon: PlusCircle, label: "New ticket", href: `${PREFIX}/support/tickets/new` },
    ],
  },
  {
    section: "Merchandising",
    icon: Shirt,
    items: [],
    subsections: [
      {
        label: "Sales",
        items: [
          { icon: Users, label: "Customers", href: `${PREFIX}/customers` },
          { icon: ClipboardList, label: "Inquiries", href: `${PREFIX}/inquiries` },
          { icon: FileText, label: "Quotations", href: `${PREFIX}/quotations` },
          { icon: ShoppingCart, label: "Orders", href: `${PREFIX}/orders` },
        ],
      },
      {
        label: "Planning",
        items: [
          { icon: Target, label: "Consumption Plans", href: `${PREFIX}/bom/orders` },
          { icon: Calculator, label: "BOM Builder", href: `${PREFIX}/bom` },
          { icon: TrendingUp, label: "Order Pipeline", href: `${PREFIX}/merchandising/pipeline` },
          {
            icon: ArrowRightLeft,
            label: "Consumption Recon",
            href: `${PREFIX}/merchandising/consumption-reconciliation`,
          },
        ],
      },
      {
        label: "Analytics",
        items: [
          {
            icon: BarChart3,
            label: "Pipeline Analytics",
            href: `${PREFIX}/merchandising/pipeline-analytics`,
          },
          { icon: DollarSign, label: "Order Profitability", href: `${PREFIX}/merch/profitability` },
          { icon: AlertTriangle, label: "Critical Alerts", href: `${PREFIX}/merchandising/alerts` },
          { icon: Recycle, label: "Wastage Report", href: `${PREFIX}/merchandising/wastage-report` },
        ],
      },
      {
        label: "Operations",
        items: [
          { icon: Shirt, label: "Garment Styles", href: `${PREFIX}/merchandising/styles` },
          { icon: FlaskConical, label: "Sample Development", href: `${PREFIX}/merchandising/samples` },
          { icon: LayoutGrid, label: "Control Tower", href: `${PREFIX}/merchandising/control-tower` },
          { icon: Activity, label: "Follow-up TNA", href: `${PREFIX}/followup` },
          { icon: Building2, label: "Parties", href: `${PREFIX}/parties` },
          { icon: GitBranch, label: "Document Flow", href: `${PREFIX}/flow` },
        ],
      },
    ],
  },
  {
    section: "Export & Import",
    icon: Globe,
    items: [
      { icon: Globe, label: "Commercial", href: `${PREFIX}/commercial`, exact: true, hideWhenTradeDisabled: true },
      { icon: Globe, label: "Export Cases", href: `${PREFIX}/commercial/export-cases`, hideWhenTradeDisabled: true },
      { icon: BookOpen, label: "Master Contracts", href: `${PREFIX}/commercial/master-contracts`, hideWhenTradeDisabled: true },
      { icon: FileText, label: "Proforma Invoices", href: `${PREFIX}/commercial/proforma-invoices`, hideWhenTradeDisabled: true },
      { icon: FileText, label: "Commercial Invoices", href: `${PREFIX}/commercial/invoices`, hideWhenTradeDisabled: true },
      { icon: ArrowRightLeft, label: "BTB LCs", href: `${PREFIX}/commercial/btb-lcs`, hideWhenTradeDisabled: true },
      { icon: Gauge, label: "LC Performance", href: `${PREFIX}/commercial/lc-performance`, hideWhenTradeDisabled: true },
      {
        icon: FileText,
        label: "Commission",
        href: `${PREFIX}/commercial/commission`,
        requiresFeatureFlag: "commission_engine_enabled",
        hideWhenTradeDisabled: true,
      },
      {
        icon: BookOpen,
        label: "Bond & VAT registers",
        href: `${PREFIX}/commercial/bd-compliance`,
        requiresFeatureFlag: "bd_bond_compliance_enabled",
      },
      {
        icon: FolderTree,
        label: "Trade Cases",
        href: `${PREFIX}/trade/cases`,
        visibleFor: ["buying_house", "both"],
        hideWhenTradeDisabled: true,
      },
      {
        icon: BarChart3,
        label: "Trade Control Tower",
        href: `${PREFIX}/trade/dashboard`,
        visibleFor: ["buying_house", "both"],
        hideWhenTradeDisabled: true,
      },
      {
        icon: Truck,
        label: "Logistics",
        href: `${PREFIX}/logistics`,
        visibleFor: ["buying_house", "both"],
        hideWhenTradeDisabled: true,
      },
    ],
  },
  {
    section: "Operations",
    icon: Gauge,
    items: [
      {
        icon: Gauge,
        label: "Control Tower",
        href: `${PREFIX}/operations/control-tower`,
        requiresFeatureFlag: "control_tower_enabled",
      },
      {
        icon: Gauge,
        label: "KPI cockpit",
        href: `${PREFIX}/kpi`,
        requiresFeatureFlag: "kpi_engine_v1",
      },
    ],
  },
  {
    section: "Inventory",
    icon: Package,
    items: [],
    subsections: [
      {
        label: "Master and setup",
        items: [
          { icon: Package, label: "Stock Master", href: `${PREFIX}/inventory` },
          { icon: FolderTree, label: "Stock Groups", href: `${PREFIX}/inventory/stock-groups` },
          {
            icon: Package,
            label: "Stock Items (hierarchy)",
            href: `${PREFIX}/inventory/stock-items`,
            requiresFeatureFlag: "stock_hierarchy_enabled",
          },
          {
            icon: Layers,
            label: "Godown Stock",
            href: `${PREFIX}/inventory/godown-stock`,
            requiresFeatureFlag: "stock_hierarchy_enabled",
          },
          { icon: Building2, label: "Vendors", href: `${PREFIX}/inventory/vendors` },
        ],
      },
      {
        label: "Procurement",
        items: [
          {
            icon: Boxes,
            label: "Material Control",
            href: `${PREFIX}/inventory/material-control`,
            requiresFeatureFlag: "material_control_hub_v1",
          },
          {
            icon: ClipboardList,
            label: "Requisitions & CS",
            href: `${PREFIX}/procurement/requisitions`,
            requiresFeatureFlag: "procurement_cs_enabled",
          },
          { icon: ShoppingCart, label: "Purchase Orders", href: `${PREFIX}/inventory/purchase-orders` },
          { icon: ClipboardCheck, label: "Goods Receiving", href: `${PREFIX}/inventory/goods-receiving` },
          { icon: Factory, label: "Process Orders", href: `${PREFIX}/inventory/process-orders` },
        ],
      },
      {
        label: "Planning & manufacturing",
        items: [
          {
            icon: Gauge,
            label: "MRP Run",
            href: `${PREFIX}/inventory/mrp`,
            requiresFeatureFlag: "mrp_engine_enabled",
          },
          {
            icon: AlertTriangle,
            label: "Reorder Suggestions",
            href: `${PREFIX}/inventory/reorder-suggestions`,
            requiresFeatureFlag: "auto_reorder_enabled",
          },
          {
            icon: ArrowRightLeft,
            label: "Inter-Dept Transfers",
            href: `${PREFIX}/inventory/idt`,
            requiresFeatureFlag: "inter_department_transfer_enabled",
          },
          {
            icon: ClipboardCheck,
            label: "Receive IDT",
            href: `${PREFIX}/inventory/idt-receive`,
            requiresFeatureFlag: "inter_department_transfer_enabled",
          },
          {
            icon: BarChart3,
            label: "Process Loss Report",
            href: `${PREFIX}/inventory/process-loss-report`,
            requiresFeatureFlag: "process_loss_tracking_enabled",
          },
          {
            icon: FileBarChart,
            label: "Post-Costing",
            href: `${PREFIX}/inventory/post-costing`,
            requiresFeatureFlag: "process_loss_tracking_enabled",
          },
          {
            icon: Settings,
            label: "Process Loss Standards",
            href: `${PREFIX}/inventory/process-loss-settings`,
            requiresFeatureFlag: "process_loss_tracking_enabled",
          },
          {
            icon: ClipboardCheck,
            label: "GRN Inspection",
            href: `${PREFIX}/inventory/grn-inspection`,
            requiresFeatureFlag: "grn_quality_inspection_enabled",
          },
          {
            icon: BarChart3,
            label: "Quality Dashboard",
            href: `${PREFIX}/inventory/quality-dashboard`,
            requiresFeatureFlag: "grn_quality_inspection_enabled",
          },
          {
            icon: TrendingUp,
            label: "Vendor Scorecard",
            href: `${PREFIX}/inventory/vendor-scorecard`,
            requiresFeatureFlag: "grn_quality_inspection_enabled",
          },
          {
            icon: BarChart3,
            label: "ABC Analysis",
            href: `${PREFIX}/inventory/abc-analysis`,
          },
          {
            icon: Calculator,
            label: "EOQ",
            href: `${PREFIX}/inventory/eoq`,
          },
          {
            icon: Clock,
            label: "Stock Aging",
            href: `${PREFIX}/inventory/stock-aging`,
          },
          {
            icon: ClipboardCheck,
            label: "Cycle Count",
            href: `${PREFIX}/inventory/cycle-count`,
            requiresFeatureFlag: "cycle_counting_enabled",
          },
          {
            icon: Package,
            label: "Serial Tracking",
            href: `${PREFIX}/inventory/serials`,
            requiresFeatureFlag: "serial_tracking_enabled",
          },
          {
            icon: Layers,
            label: "Kit Builder",
            href: `${PREFIX}/inventory/kits`,
            requiresFeatureFlag: "kitting_enabled",
          },
          {
            icon: Truck,
            label: "Consignment Stock",
            href: `${PREFIX}/inventory/consignment`,
            requiresFeatureFlag: "consignment_stock_enabled",
          },
        ],
      },
      {
        label: "Stock control",
        items: [
          { icon: ArrowRightLeft, label: "Transfers", href: `${PREFIX}/inventory/warehouse-transfers` },
          {
            icon: ArrowRightLeft,
            label: "Batch Stock Transfer",
            href: `${PREFIX}/inventory/stock-transfers`,
            requiresFeatureFlag: "stock_hierarchy_enabled",
          },
          { icon: ClipboardList, label: "Adjustments", href: `${PREFIX}/inventory/stock-adjustments` },
          { icon: Shield, label: "Consumption Control", href: `${PREFIX}/inventory/consumption-control` },
          { icon: FileBarChart, label: "Reconciliation", href: `${PREFIX}/inventory/reconciliation` },
        ],
      },
      {
        label: "Reports and analytics",
        items: [
          { icon: BarChart3, label: "Stock Summary", href: `${PREFIX}/inventory/stock-summary` },
          { icon: Layers, label: "Inventory Summary (FIFO)", href: `${PREFIX}/inventory/stock-inventory-summary` },
          { icon: Activity, label: "Dashboard", href: `${PREFIX}/inventory/stock-dashboard` },
          { icon: FileBarChart, label: "Ledger", href: `${PREFIX}/inventory/stock-ledger` },
          { icon: DollarSign, label: "Valuation", href: `${PREFIX}/inventory/stock-valuation` },
        ],
      },
      {
        label: "Outbound",
        items: [
          { icon: Truck, label: "Delivery Challans", href: `${PREFIX}/inventory/delivery-challans` },
          { icon: Shield, label: "Gate Passes", href: `${PREFIX}/inventory/enhanced-gate-passes` },
        ],
      },
      {
        label: "Traceability",
        items: [
          { icon: Package, label: "Lot Traceability", href: `${PREFIX}/inventory/lots` },
          {
            icon: ShieldCheck,
            label: "Certificates & order trace",
            href: `${PREFIX}/inventory/traceability`,
            requiresFeatureFlag: "traceability_enabled",
          },
        ],
      },
    ],
  },
  {
    section: "Manufacturing",
    icon: Factory,
    visibleFor: ["manufacturer", "both"],
    items: [],
    subsections: [
      {
        label: "Overview",
        items: [
          { icon: Factory, label: "Production Overview", href: `${PREFIX}/production`, exact: true },
          {
            icon: Gauge,
            label: "Control Center",
            href: `${PREFIX}/production/control-center`,
            requiresFeatureFlag: "prod_control_center_v1",
          },
          { icon: Package, label: "Manufacturing Orders", href: `${PREFIX}/production/manufacturing-orders` },
          { icon: Settings, label: "Production setup", href: `${PREFIX}/production/setup` },
          { icon: Calendar, label: "Factory calendar", href: `${PREFIX}/production/calendar` },
          { icon: Calendar, label: "Line plan board", href: `${PREFIX}/production/line-plan` },
          { icon: ClipboardList, label: "Planning", href: `${PREFIX}/production/planning` },
        ],
      },
      {
        label: "IE",
        items: [
          { icon: BookOpen, label: "Operations library", href: `${PREFIX}/production/ie/operations` },
          { icon: ClipboardList, label: "Operation bulletins", href: `${PREFIX}/production/ie/bulletins` },
          { icon: SlidersHorizontal, label: "Line balancing", href: `${PREFIX}/production/ie/line-balance` },
          { icon: Gauge, label: "IE & Efficiency", href: `${PREFIX}/production/ie` },
        ],
      },
      {
        label: "Shop floor",
        items: [
          { icon: Scissors, label: "Cutting (shop floor)", href: `${PREFIX}/production/cutting` },
          { icon: Scissors, label: "Cutting pipeline", href: `${PREFIX}/production/cutting/pipeline` },
          {
            icon: Activity,
            label: "Scan station",
            href: `${PREFIX}/production/scan-station`,
            requiresFeatureFlag: "shop_floor_scan_enabled",
          },
          { icon: Activity, label: "Hourly — Cutting", href: `${PREFIX}/production/hourly/cutting` },
          { icon: Cog, label: "Sewing (shop floor)", href: `${PREFIX}/production/sewing` },
          { icon: Activity, label: "Hourly — Sewing", href: `${PREFIX}/production/hourly/sewing` },
          { icon: Users, label: "Daily crew sheet", href: `${PREFIX}/production/crew-daily` },
          { icon: Calendar, label: "Weekly crew roster", href: `${PREFIX}/production/crew-roster` },
          { icon: ClipboardCheck, label: "Shop-floor QC", href: `${PREFIX}/production/quality` },
          { icon: Activity, label: "Hourly — Iron", href: `${PREFIX}/production/hourly/iron` },
          { icon: PackageCheck, label: "Finishing (shop floor)", href: `${PREFIX}/production/finishing-packing` },
          { icon: Activity, label: "Hourly — Finishing", href: `${PREFIX}/production/hourly/finishing` },
        ],
      },
      {
        label: "Units (optional)",
        items: [
          {
            icon: Shirt,
            label: "Knitting",
            href: `${PREFIX}/production/knitting`,
            productionUnitKey: "knitting",
            requiresKnittingTenantFeature: true,
          },
          {
            icon: Factory,
            label: "Inbound Job Work",
            href: `${PREFIX}/production/job-work`,
            requiresFeatureFlag: "inbound_job_work_v1",
          },
          {
            icon: Activity,
            label: "Hourly — Knitting",
            href: `${PREFIX}/production/hourly/knitting`,
            productionUnitKey: "knitting",
          },
          { icon: Droplets, label: "Dyeing", href: `${PREFIX}/production/dyeing`, productionUnitKey: "dyeing" },
          {
            icon: Activity,
            label: "Hourly — Dyeing",
            href: `${PREFIX}/production/hourly/dyeing`,
            productionUnitKey: "dyeing",
          },
          { icon: Layers, label: "Printing", href: `${PREFIX}/production/dept/printing`, productionUnitKey: "printing" },
          {
            icon: Activity,
            label: "Hourly — Printing",
            href: `${PREFIX}/production/hourly/printing`,
            productionUnitKey: "printing",
          },
          { icon: Layers, label: "AOP", href: `${PREFIX}/production/dept/aop`, productionUnitKey: "aop" },
          { icon: Activity, label: "Hourly — AOP", href: `${PREFIX}/production/hourly/aop`, productionUnitKey: "aop" },
          { icon: Layers, label: "Embroidery", href: `${PREFIX}/production/dept/embroidery`, productionUnitKey: "embroidery" },
          {
            icon: Activity,
            label: "Hourly — Embroidery",
            href: `${PREFIX}/production/hourly/embroidery`,
            productionUnitKey: "embroidery",
          },
          { icon: Layers, label: "Elastic", href: `${PREFIX}/production/dept/elastic`, productionUnitKey: "elastic" },
          {
            icon: Activity,
            label: "Hourly — Elastic",
            href: `${PREFIX}/production/hourly/elastic`,
            productionUnitKey: "elastic",
          },
          { icon: Layers, label: "Washing", href: `${PREFIX}/production/dept/washing`, productionUnitKey: "washing" },
          {
            icon: Activity,
            label: "Hourly — Washing",
            href: `${PREFIX}/production/hourly/washing`,
            productionUnitKey: "washing",
          },
        ],
      },
      {
        label: "Cost",
        items: [{ icon: DollarSign, label: "Cost & CM", href: `${PREFIX}/production/costs` }],
      },
      {
        label: "Samples & TNA",
        items: [
          { icon: Shirt, label: "Sample Requests", href: `${PREFIX}/samples/requests` },
          { icon: Clock, label: "TNA Dashboard", href: `${PREFIX}/tna/dashboard` },
          { icon: ClipboardList, label: "TNA Templates", href: `${PREFIX}/tna/templates` },
          { icon: Calendar, label: "TNA Plans", href: `${PREFIX}/tna/plans` },
        ],
      },
    ],
  },
  {
    section: "Quality",
    icon: ShieldCheck,
    items: [
      { icon: BarChart3, label: "QC Dashboard", href: `${PREFIX}/quality/dashboard` },
      { icon: ClipboardCheck, label: "Inspections", href: `${PREFIX}/quality/inspections` },
      { icon: FlaskConical, label: "Lab Tests", href: `${PREFIX}/quality/lab-tests` },
      { icon: AlertTriangle, label: "CAPA", href: `${PREFIX}/quality/capa` },
      { icon: RotateCcw, label: "Returns", href: `${PREFIX}/quality/returns` },
      { icon: CheckSquare, label: "QC (Classic)", href: `${PREFIX}/quality/qc` },
    ],
  },
  {
    section: "AI Tools",
    icon: Sparkles,
    hideInMobileMenu: true,
    items: [
      { icon: Sparkles, label: "AI Assistant", href: `${PREFIX}/ai/assistant` },
      { icon: Zap, label: "AI Automation", href: `${PREFIX}/ai/automation` },
      { icon: Activity, label: "AI Predictions", href: `${PREFIX}/ai/predictions` },
      { icon: ClipboardList, label: "Weekly AI reports", href: `${PREFIX}/ai/weekly-reports` },
      {
        icon: AlertTriangle,
        label: "Exception agents",
        href: `${PREFIX}/ai/agents`,
        requiresFeatureFlag: "ai_exception_agents_enabled",
      },
    ],
  },
  {
    section: "HR",
    icon: UserCheck,
    items: [],
    subsections: [
      {
        label: "Main",
        items: [
          { icon: LayoutDashboard, label: "HR Dashboard", href: `${PREFIX}/hr`, exact: true },
          { icon: UserCheck, label: "Employees", href: `${PREFIX}/hr/employees` },
          hrHubNavItem("my"),
          {
            ...hrHubNavItem("requests"),
            requiresFeatureFlag: "user_authority_classes_v1",
          },
        ],
      },
      {
        label: "Daily work",
        items: [hrHubNavItem("attendance"), hrHubNavItem("leave"), hrHubNavItem("gate"), hrHubNavItem("cases-exits")],
      },
      {
        label: "Payroll",
        items: [hrHubNavItem("payroll"), hrHubNavItem("payroll-extras")],
      },
      {
        label: "Talent",
        items: [hrHubNavItem("recruitment"), hrHubNavItem("performance")],
      },
      {
        label: "Setup",
        items: [
          hrHubNavItem("setup"),
          hrHubNavItem("attendance-setup"),
          hrHubNavItem("leave-payroll-setup"),
          { icon: BookOpen, label: "Bangladesh Rules", href: `${PREFIX}/hr/bangladesh-rules` },
        ],
      },
      {
        label: "Reports",
        items: [
          hrHubNavItem("insights"),
          { ...hrHubNavItem("manpower"), requiresFeatureFlag: "manpower_control_v1" },
        ],
      },
    ],
  },
  {
    section: "Finance",
    icon: DollarSign,
    items: [],
    subsections: [
      {
        label: "Setup",
        items: [
          { icon: SlidersHorizontal, label: "Advance Options", href: `${PREFIX}/accounts/advance-options` },
          { icon: FolderTree, label: "Account Groups", href: `${PREFIX}/accounts/groups` },
          { icon: DollarSign, label: "Chart of Accounts", href: `${PREFIX}/accounts` },
          { icon: Target, label: "Cost Centers", href: `${PREFIX}/accounts/cost-centers` },
          { icon: Banknote, label: "Multi-Currency", href: `${PREFIX}/accounts/currency` },
          { icon: Calendar, label: "Accounting Periods", href: `${PREFIX}/accounts/accounting-periods` },
        ],
      },
      {
        label: "Transactions",
        items: [
          { icon: CreditCard, label: "Vouchers", href: `${PREFIX}/accounts/vouchers` },
          { icon: FileSpreadsheet, label: "Voucher Print", href: `${PREFIX}/accounts/vouchers/print` },
          { icon: ClipboardList, label: "Voucher Approvals", href: `${PREFIX}/accounts/vouchers/approval-queue` },
          { icon: FileText, label: "Bills", href: `${PREFIX}/accounts/outstanding-bills` },
          {
            icon: BookOpen,
            label: "Sub-accounts",
            href: `${PREFIX}/finance/sub-ledger`,
            requiresFeatureFlag: "finance_sub_ledger_tracking_v1",
          },
          {
            icon: BookOpen,
            label: "Party Ledgers",
            href: `${PREFIX}/finance/party-ledgers`,
            requiresFeatureFlag: "party_ledger_enabled",
          },
          {
            icon: FileSpreadsheet,
            label: "Tax Ledgers",
            href: `${PREFIX}/finance/tax-ledgers`,
            requiresFeatureFlag: "gst_system_enabled",
          },
          {
            icon: FileBarChart,
            label: "GST Returns",
            href: `${PREFIX}/finance/gst/returns`,
            requiresFeatureFlag: "gst_system_enabled",
          },
          {
            icon: Settings,
            label: "Tax Settings",
            href: `${PREFIX}/finance/gst/settings`,
            requiresFeatureFlag: "gst_system_enabled",
          },
          {
            icon: SlidersHorizontal,
            label: "Voucher types (advanced)",
            href: `${PREFIX}/finance/voucher-types`,
          },
          {
            icon: Layers,
            label: "Voucher Classes",
            href: `${PREFIX}/finance/voucher-classes`,
            requiresFeatureFlag: "voucher_class_enabled",
          },
          {
            icon: RotateCcw,
            label: "Recurring Vouchers",
            href: `${PREFIX}/finance/recurring-vouchers`,
            requiresFeatureFlag: "recurring_voucher_enabled",
          },
          {
            icon: Calendar,
            label: "Post-dated Register",
            href: `${PREFIX}/finance/registers/post-dated`,
            requiresFeatureFlag: "post_dated_voucher_enabled",
          },
          {
            icon: FileText,
            label: "Memorandum Register",
            href: `${PREFIX}/finance/registers/memorandum`,
            requiresFeatureFlag: "memorandum_voucher_enabled",
          },
          {
            icon: PlusCircle,
            label: "Credit Note",
            href: `${PREFIX}/finance/credit-notes/new`,
            requiresFeatureFlag: "credit_debit_note_enabled",
          },
          {
            icon: FileSpreadsheet,
            label: "Debit Note",
            href: `${PREFIX}/finance/debit-notes/new`,
            requiresFeatureFlag: "credit_debit_note_enabled",
          },
          {
            icon: ArrowRightLeft,
            label: "Stock Transfer Voucher",
            href: `${PREFIX}/finance/stock-transfer-vouchers/new`,
            requiresFeatureFlag: "stock_transfer_voucher_enabled",
          },
          {
            icon: Percent,
            label: "TDS Settings",
            href: `${PREFIX}/finance/tds`,
            requiresFeatureFlag: "tds_system_enabled",
          },
          {
            icon: FileBarChart,
            label: "TDS Reports",
            href: `${PREFIX}/finance/tds/reports`,
            requiresFeatureFlag: "tds_system_enabled",
          },
          { icon: FileText, label: "Vendor bills (GRN)", href: `${PREFIX}/accounts/vendor-bills` },
          { icon: FileText, label: "Purchase & AP", href: `${PREFIX}/accounts/purchase-workflow` },
        ],
      },
      {
        label: "Banking",
        items: [
          { icon: Landmark, label: "Bank Accounts", href: `${PREFIX}/banking/accounts` },
          { icon: ArrowRightLeft, label: "Bank Reconciliation", href: `${PREFIX}/banking/reconciliation` },
          { icon: CreditCard, label: "Payment Runs", href: `${PREFIX}/banking/payment-runs` },
          { icon: FileText, label: "Payment Advice", href: `${PREFIX}/banking/payment-advice` },
          { icon: FileBarChart, label: "Settlement Audit", href: `${PREFIX}/banking/settlement-audit` },
          { icon: Banknote, label: "FX Receipts", href: `${PREFIX}/finance/fx-receipts` },
        ],
      },
      {
        label: "Reports",
        items: [
          // New finance pages (strict `true` flags). With finance_hubs_v2 ON the hub links replace this section.
          {
            icon: Gauge,
            label: "Finance Control Tower",
            href: `${PREFIX}/finance/control-tower`,
            requiresFeatureFlag: "finance_control_tower_v2",
          },
          {
            icon: FileBarChart,
            label: "Statements (Tally style)",
            href: `${PREFIX}/finance/statements/trial-balance`,
            requiresFeatureFlag: "finance_statements_v2",
          },
          { icon: BookOpen, label: "Day Book", href: `${PREFIX}/accounts/reports/day-book` },
          { icon: FileBarChart, label: "Trial Balance", href: `${PREFIX}/accounts/reports/trial-balance` },
          { icon: BarChart3, label: "Financial Statements", href: `${PREFIX}/accounts/reports/financial-statements` },
          { icon: TrendingUp, label: "Cash Flow", href: `${PREFIX}/accounts/reports/cash-flow` },
          { icon: FileText, label: "AR/AP Aging", href: `${PREFIX}/accounts/reports/ar-ap-aging` },
          { icon: BookOpen, label: "Ledger Activity", href: `${PREFIX}/accounts/reports/ledger-activity` },
          { icon: AlertTriangle, label: "Exception Reports", href: `${PREFIX}/accounts/reports/exceptions` },
          { icon: Activity, label: "Voucher Analytics", href: `${PREFIX}/accounts/reports/voucher-analytics` },
          { icon: PieChart, label: "Group Summary", href: `${PREFIX}/accounts/reports/group-summary` },
          { icon: Activity, label: "Ratio Analysis", href: `${PREFIX}/accounts/reports/ratio-analysis` },
          {
            icon: Gauge,
            label: "Financial MIS Dashboard",
            href: `${PREFIX}/finance/mis`,
            hideWhenFeatureFlagFalse: "mis_reports_enabled",
          },
          {
            icon: GitBranch,
            label: "Fund Flow",
            href: `${PREFIX}/finance/mis/fund-flow`,
            hideWhenFeatureFlagFalse: "mis_reports_enabled",
          },
          {
            icon: Activity,
            label: "MIS Ratios",
            href: `${PREFIX}/finance/mis/ratios`,
            hideWhenFeatureFlagFalse: "mis_reports_enabled",
          },
          {
            icon: FileSpreadsheet,
            label: "Comparative",
            href: `${PREFIX}/finance/mis/comparative`,
            hideWhenFeatureFlagFalse: "mis_reports_enabled",
          },
          {
            icon: TrendingUp,
            label: "Cash Scenarios",
            href: `${PREFIX}/finance/mis/cash-scenarios`,
            hideWhenFeatureFlagFalse: "mis_reports_enabled",
          },
        ],
      },
      {
        label: "Planning",
        items: [
          { icon: FileSpreadsheet, label: "Budgets", href: `${PREFIX}/accounts/budgets` },
          { icon: TrendingUp, label: "Cash Forecast", href: `${PREFIX}/finance/cash-forecast` },
          { icon: Calendar, label: "Cashflow Calendar", href: `${PREFIX}/cashflow/calendar` },
          { icon: Target, label: "Style Profitability", href: `${PREFIX}/finance/style-profitability` },
          { icon: Globe, label: "LC Profitability", href: `${PREFIX}/finance/lc-profitability` },
          { icon: BarChart3, label: "Costing Variance", href: `${PREFIX}/finance/costing-variance` },
          {
            icon: Gauge,
            label: "Management Performance",
            href: `${PREFIX}/finance/management-performance`,
            requiresFeatureFlag: "mgmt_performance_v1",
          },
          {
            icon: PieChart,
            label: "Budget analytics",
            href: `${PREFIX}/finance/budget-analytics`,
            requiresFeatureFlag: "finance_budget_analytics_v2",
          },
          {
            icon: BarChart3,
            label: "Expense analysis",
            href: `${PREFIX}/finance/expense-analysis`,
            requiresFeatureFlag: "finance_budget_analytics_v2",
          },
          {
            icon: AlertTriangle,
            label: "Expense controls",
            href: `${PREFIX}/finance/expense-controls`,
            requiresFeatureFlag: "finance_budget_analytics_v2",
          },
          {
            icon: TrendingUp,
            label: "Order P&L (GL)",
            href: `${PREFIX}/finance/profitability/orders`,
            requiresFeatureFlag: "finance_control_tower_v2",
          },
          {
            icon: Target,
            label: "Style / LC / Buyer P&L (GL)",
            href: `${PREFIX}/finance/profitability/entity`,
            requiresFeatureFlag: "finance_control_tower_v2",
          },
        ],
      },
      {
        label: "Loans & facilities",
        items: [
          { icon: Gauge, label: "Facilities dashboard", href: `${PREFIX}/finance/facilities/dashboard` },
          { icon: Landmark, label: "All facilities", href: `${PREFIX}/finance/facilities` },
          { icon: BarChart3, label: "Business overview", href: `${PREFIX}/finance/business-overview` },
        ],
      },
    ],
  },
  {
    section: "Workflow",
    icon: ClipboardCheck,
    items: [
      { icon: ClipboardCheck, label: "All Approvals", href: `${PREFIX}/approvals` },
    ],
  },
  {
    section: "Reports",
    icon: BarChart3,
    hideInMobileMenu: true,
    items: [
      { icon: BarChart3, label: "Analytics", href: `${PREFIX}/reports` },
      { icon: Shirt, label: "Merchandising", href: `${PREFIX}/reports/merchandising` },
      { icon: Shirt, label: "Style 360", href: `${PREFIX}/reports/style-360` },
      { icon: ShoppingCart, label: "Purchase Orders", href: `${PREFIX}/reports/purchase-orders` },
      { icon: PackageCheck, label: "GRN Summary", href: `${PREFIX}/reports/grn` },
      { icon: FileText, label: "Sales Orders", href: `${PREFIX}/reports/sales-orders` },
      { icon: Landmark, label: "LC Outstanding", href: `${PREFIX}/reports/lc-outstanding` },
      { icon: Banknote, label: "BTB LC Maturity", href: `${PREFIX}/reports/btb-maturity` },
      { icon: Factory, label: "Production Efficiency", href: `${PREFIX}/reports/production-efficiency` },
      { icon: CheckSquare, label: "QC Summary", href: `${PREFIX}/reports/qc-summary` },
      { icon: Users, label: "Employee Summary", href: `${PREFIX}/reports/employee` },
      { icon: DollarSign, label: "Payroll Summary", href: `${PREFIX}/reports/payroll` },
      { icon: Truck, label: "Shipment Tracking", href: `${PREFIX}/reports/shipments` },
      { icon: ClipboardList, label: "Gate Pass Register", href: `${PREFIX}/reports/gate-passes` },
      { icon: FileSpreadsheet, label: "Delivery Challans", href: `${PREFIX}/reports/challans` },
      { icon: ArrowRightLeft, label: "Data Reconciliation", href: `${PREFIX}/reports/reconciliation` },
      { icon: AlertTriangle, label: "Exceptions", href: `${PREFIX}/reports/exceptions` },
      { icon: Globe, label: "Trade overview", href: `${PREFIX}/reports/trade-overview`, visibleFor: ["buying_house", "both"], hideWhenTradeDisabled: true },
    ],
  },
  {
    section: "Settings",
    icon: Settings,
    hideInMobileMenu: true,
    items: [
      { icon: Settings, label: "Overview", href: `${PREFIX}/settings`, exact: true },
      { icon: Wrench, label: "Configuration", href: `${PREFIX}/settings/config` },
      { icon: UserCog, label: "Users", href: `${PREFIX}/settings/users` },
      { icon: PenLine, label: "My Signature", href: `${PREFIX}/my-signature` },
      { icon: Shield, label: "Roles & Permissions", href: `${PREFIX}/settings/roles` },
      { icon: ShieldCheck, label: "My Permissions", href: `${PREFIX}/settings/my-permissions` },
      { icon: Building2, label: "Tenant Profile", href: `${PREFIX}/settings/tenant` },
      { icon: DollarSign, label: "Pricing & Billing", href: `${PREFIX}/settings/pricing` },
      { icon: Activity, label: "Activity & Sessions", href: `${PREFIX}/settings/activity-logs` },
      { icon: ExternalLink, label: "External Access", href: `${PREFIX}/settings/external-access` },
      {
        icon: Webhook,
        label: "Outbound Webhooks",
        href: `${PREFIX}/settings/outbound-webhooks`,
        requiresFeatureFlag: "outbound_webhooks_v1",
      },
      { icon: DollarSign, label: "Currency", href: `${PREFIX}/settings/currency` },
      { icon: HardDrive, label: "Backup & Restore", href: `${PREFIX}/settings/backup` },
      { icon: ShieldCheck, label: "Statutory Compliance", href: `${PREFIX}/settings/statutory-compliance` },
      { icon: FileSpreadsheet, label: "Data Import", href: `${PREFIX}/settings/data-import` },
      { icon: FileText, label: "Cheque Templates", href: `${PREFIX}/settings/cheque-templates` },
      {
        icon: Building2,
        label: "Bulk Tenant Onboarding",
        href: `${PREFIX}/settings/bulk-tenant-onboarding`,
        platformAdminOnly: true,
      },
    ],
  },
];

const homeTab: BottomNavItem = {
  key: "home",
  icon: LayoutDashboard,
  label: "Home",
  href: `${PREFIX}`,
  exact: true,
};

const salesTab: BottomNavItem = {
  key: "sales",
  icon: ShoppingCart,
  label: "Sales",
  href: `${PREFIX}/orders`,
  permissionKey: "merch.access",
  section: "Merchandising",
  matchPrefixes: [
    `${PREFIX}/orders`,
    `${PREFIX}/inquiries`,
    `${PREFIX}/quotations`,
    `${PREFIX}/customers`,
    `${PREFIX}/merchandising`,
    `${PREFIX}/bom`,
    `${PREFIX}/commercial`,
    `${PREFIX}/trade`,
    `${PREFIX}/logistics`,
    `${PREFIX}/followup`,
    `${PREFIX}/parties`,
    `${PREFIX}/flow`,
  ],
};

const stockTab: BottomNavItem = {
  key: "inventory",
  icon: Package,
  label: "Stock",
  href: `${PREFIX}/inventory`,
  permissionKey: "inventory.access",
  section: "Inventory",
  matchPrefixes: [`${PREFIX}/inventory`],
};

const financeTab: BottomNavItem = {
  key: "finance",
  icon: DollarSign,
  label: "Finance",
  href: `${PREFIX}/accounts`,
  permissionKey: "finance.access",
  section: "Finance",
  matchPrefixes: [`${PREFIX}/accounts`, `${PREFIX}/banking`, `${PREFIX}/finance`, `${PREFIX}/cashflow`],
};

const productionTab: BottomNavItem = {
  key: "production",
  icon: Factory,
  label: "Production",
  href: `${PREFIX}/production`,
  permissionKey: "production.access",
  section: "Manufacturing",
  matchPrefixes: [`${PREFIX}/production`],
};

const hrTab: BottomNavItem = {
  key: "hr",
  icon: UserCheck,
  label: "HR",
  href: `${PREFIX}/hr`,
  permissionKey: "hr.access",
  section: "HR",
  matchPrefixes: [`${PREFIX}/hr`],
};

const moreTab: BottomNavItem = {
  key: "more",
  icon: Menu,
  label: "More",
  href: "#",
  isMore: true,
  matchPrefixes: [
    `${PREFIX}/hr`,
    `${PREFIX}/production`,
    `${PREFIX}/tna`,
    `${PREFIX}/quality`,
    `${PREFIX}/reports`,
    `${PREFIX}/settings`,
    `${PREFIX}/approvals`,
    `${PREFIX}/ai`,
    `${PREFIX}/tutorials`,
    `${PREFIX}/samples`,
  ],
};

export const bottomNavItems: BottomNavItem[] = [homeTab, salesTab, stockTab, financeTab, moreTab];

/**
 * With `mobile_ui_v2`: Home, then the first three of these whose section the user can see, then More.
 * Order is fixed so every user with the same access gets the same menu.
 */
export const MOBILE_TAB_CANDIDATES: BottomNavItem[] = [salesTab, stockTab, financeTab, productionTab, hrTab];
export const MOBILE_MAX_MODULE_TABS = 3;
export const mobileHomeTab = homeTab;
export const mobileMoreTab = moreTab;

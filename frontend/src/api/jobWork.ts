/**
 * Inbound Job Work (CMT) API.
 * Backend: backend/app/modules/job_work/ — flag inbound_job_work_v1 (default OFF).
 * Money and qty are decimal strings — display only; never float maths.
 */
import { request, requestWithTotal } from "@/api/core";
import type { MeResponse } from "@/api/models";

const BASE = "/api/v1/job-work";

function query(params: Record<string, string | number | boolean | null | undefined>): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "") continue;
    q.set(k, String(v));
  }
  const s = q.toString();
  return s ? `?${s}` : "";
}

export type JobWorkLookupOption = {
  id: number;
  code: string | null;
  name: string | null;
};

export type JobWorkAccountLookupKind = "cash_bank" | "receivable" | "revenue";

export type JobWorkContractListItem = {
  id: number;
  contract_no: string;
  customer_id: number;
  customer_name: string | null;
  status: string;
  cm_rate: string;
  currency: string;
  do_cutting: boolean;
  do_sewing: boolean;
  do_finishing: boolean;
  qty_ordered_total: string;
  qty_produced_total: string;
  qty_delivered_accepted: string;
  qty_billed: string;
  amount_billed: string;
  amount_received: string;
  contract_date: string | null;
  created_at: string;
};

export type JobWorkDeliverable = {
  id: number;
  style_ref: string | null;
  color: string | null;
  size: string | null;
  style_id?: number | null;
  colorway_id?: number | null;
  order_id?: number | null;
  qty_ordered: string;
  qty_produced: string;
  qty_delivered: string;
  qty_rejected: string;
  notes: string | null;
};

export type JobWorkMaterial = {
  id: number;
  item_id: number;
  item_code?: string | null;
  item_name?: string | null;
  style_id?: number | null;
  colorway_id?: number | null;
  consumption_per_unit: string;
  qty_planned: string;
  qty_received: string;
  qty_consumed: string;
  qty_returned: string;
  qty_remaining: string;
  notes: string | null;
};

export type JobWorkContractDetail = {
  id: number;
  contract_no: string;
  customer_id: number;
  customer_name: string | null;
  final_customer_id?: number | null;
  final_customer_name?: string | null;
  master_contract_id?: number | null;
  proforma_invoice_id?: number | null;
  principal_ud_ref?: string | null;
  status: string;
  cm_rate: string;
  currency: string;
  exchange_rate_default: string;
  vat_rate_pct: string;
  do_cutting: boolean;
  do_sewing: boolean;
  do_finishing: boolean;
  location_label: string | null;
  contract_date: string | null;
  due_date: string | null;
  notes: string | null;
  terms_and_conditions?: string[] | null;
  payment_terms?: string | null;
  our_signatory_name?: string | null;
  our_signatory_designation?: string | null;
  principal_signatory_name?: string | null;
  principal_signatory_designation?: string | null;
  contract_signed_date?: string | null;
  cost_center_id?: number | null;
  ar_account_id?: number | null;
  revenue_account_id?: number | null;
  cost_center_label?: string | null;
  ar_account_label?: string | null;
  revenue_account_label?: string | null;
  default_ar_account_label?: string | null;
  default_revenue_account_label?: string | null;
  has_active_bills?: boolean;
  linked_order_id?: number | null;
  linked_order_code?: string | null;
  linked_style_id?: number | null;
  qty_ordered_total: string;
  qty_produced_total: string;
  qty_delivered_accepted: string;
  qty_rejected_total: string;
  qty_billed: string;
  amount_billed: string;
  amount_received: string;
  billable_qty: string;
  deliverables: JobWorkDeliverable[];
  materials: JobWorkMaterial[];
  created_at: string;
  updated_at: string;
};

export type JobWorkDelivery = {
  id: number;
  delivery_no: string;
  delivery_date: string;
  reference_doc: string | null;
  notes: string | null;
  qty_delivered: string;
  qty_rejected: string;
  qty_accepted: string;
  lines: Array<{
    id: number;
    deliverable_id: number | null;
    style_ref: string | null;
    color: string | null;
    size: string | null;
    qty_delivered: string;
    qty_rejected: string;
  }>;
  created_at: string;
};

export type JobWorkBill = {
  id: number;
  bill_no: string;
  bill_date: string;
  qty_billed: string;
  cm_rate: string;
  currency: string;
  exchange_rate: string;
  vat_rate_pct: string;
  vat_amount: string;
  net_amount: string;
  gross_amount: string;
  amount_received: string;
  status: string;
  voucher_id: number | null;
  voucher_number?: string | null;
  reverse_voucher_id?: number | null;
  reverse_voucher_number?: string | null;
  outstanding_bill_id: number | null;
  ar_bill_no?: string | null;
  notes: string | null;
  created_at: string;
};

export type JobWorkReceipt = {
  id: number;
  bill_id: number;
  receipt_no: string;
  receipt_date: string;
  amount: string;
  currency: string;
  exchange_rate: string;
  cash_or_bank_account_id: number;
  cash_account_label?: string | null;
  status: string;
  voucher_id: number | null;
  voucher_number?: string | null;
  notes: string | null;
  created_at: string;
};

export type JobWorkCloseReport = {
  can_close: boolean;
  blockers: string[];
  warnings: string[];
  materials_remaining: string;
  open_ar: string;
  variance_notes: string[];
};

export type JobWorkDeliverableIn = {
  style_ref?: string | null;
  color?: string | null;
  size?: string | null;
  style_id?: number | null;
  colorway_id?: number | null;
  order_id?: number | null;
  qty_ordered?: string;
  notes?: string | null;
};

export type JobWorkMaterialIn = {
  item_id: number;
  style_id?: number | null;
  colorway_id?: number | null;
  consumption_per_unit?: string;
  qty_planned?: string;
  notes?: string | null;
};

export type JobWorkContractCreate = {
  customer_id: number;
  final_customer_id?: number | null;
  final_customer_name?: string | null;
  master_contract_id?: number | null;
  proforma_invoice_id?: number | null;
  principal_ud_ref?: string | null;
  cm_rate: string;
  currency?: string;
  exchange_rate_default?: string;
  vat_rate_pct?: string;
  do_cutting?: boolean;
  do_sewing?: boolean;
  do_finishing?: boolean;
  location_label?: string | null;
  contract_date?: string | null;
  due_date?: string | null;
  notes?: string | null;
  terms_and_conditions?: string[] | null;
  payment_terms?: string | null;
  our_signatory_name?: string | null;
  our_signatory_designation?: string | null;
  principal_signatory_name?: string | null;
  principal_signatory_designation?: string | null;
  contract_signed_date?: string | null;
  cost_center_id?: number | null;
  ar_account_id?: number | null;
  revenue_account_id?: number | null;
  deliverables?: JobWorkDeliverableIn[];
  materials?: JobWorkMaterialIn[];
};

export type JobWorkContractUpdate = Partial<Omit<JobWorkContractCreate, "customer_id">>;

export type JobWorkAccountingUpdate = {
  cost_center_id?: number | null;
  ar_account_id?: number | null;
  revenue_account_id?: number | null;
};

export type JobWorkMaterialLedgerRow = {
  id: number;
  material_id: number;
  movement_kind: string;
  qty: string;
  doc_no: string | null;
  movement_date: string;
  note: string | null;
  created_at: string;
};

export type JobWorkCmtTransfer = {
  order_id: number;
  order_code: string;
  style_id: number | null;
  already_transferred: boolean;
  followup_actions_created: number;
};

export type JobWorkContractPrint = {
  document_type: string;
  our_company: {
    name?: string | null;
    address?: string | null;
    phone?: string | null;
    logo?: string | null;
    company_code?: string | null;
  };
  principal_company: {
    id?: number | null;
    name?: string | null;
    legal_entity_name?: string | null;
    address?: string | null;
    phone?: string | null;
    code?: string | null;
  };
  final_buyer?: { id?: number; name?: string | null; code?: string | null } | null;
  contract: JobWorkContractDetail;
  estimated_cm: {
    qty_ordered_total: string;
    cm_rate: string;
    currency: string;
    net_amount: string;
    vat_amount: string;
    gross_amount: string;
    label: string;
  };
  note?: string;
};

export type JobWorkDeliveryPrint = {
  document_type: string;
  contract_no: string;
  delivery: JobWorkDelivery;
  customer_id: number;
  our_company: {
    name?: string | null;
    address?: string | null;
    phone?: string | null;
    logo?: string | null;
  };
  principal_company: {
    name?: string | null;
    legal_entity_name?: string | null;
    address?: string | null;
    phone?: string | null;
  };
  note?: string;
};

/** Matches backend assert_bill: role admin/manager, or exact job_work.bill === true (no * / job_work.*). */
export function canBillJobWork(me: MeResponse | null | undefined): boolean {
  if (!me) return false;
  const role = (me.role_name || "").toLowerCase().trim();
  if (role === "admin" || role === "manager") {
    return true;
  }
  const perms = me.role_permissions || {};
  return perms["job_work.bill"] === true;
}

export function jobWorkLookupLabel(opt: JobWorkLookupOption): string {
  const parts = [opt.code, opt.name].filter((p) => p && String(p).trim());
  return parts.length ? parts.join(" · ") : `#${opt.id}`;
}

type LookupParams = { q?: string; limit?: number; offset?: number; id?: number };

export const jobWorkApi = {
  lookupCustomers: (params?: LookupParams) =>
    requestWithTotal<JobWorkLookupOption>(`${BASE}/lookups/customers${query(params ?? {})}`),
  lookupItems: (params?: LookupParams) =>
    requestWithTotal<JobWorkLookupOption>(`${BASE}/lookups/items${query(params ?? {})}`),
  lookupStyles: (params?: LookupParams) =>
    requestWithTotal<JobWorkLookupOption>(`${BASE}/lookups/styles${query(params ?? {})}`),
  lookupCostCenters: (params?: LookupParams) =>
    requestWithTotal<JobWorkLookupOption>(`${BASE}/lookups/cost-centers${query(params ?? {})}`),
  lookupAccounts: (
    params: LookupParams & { kind: JobWorkAccountLookupKind; customer_id?: number | null },
  ) => requestWithTotal<JobWorkLookupOption>(`${BASE}/lookups/accounts${query(params)}`),

  listContracts: (params?: { status?: string; q?: string; limit?: number; offset?: number }) =>
    requestWithTotal<JobWorkContractListItem>(`${BASE}/contracts${query(params ?? {})}`),
  getContract: (id: number) => request<JobWorkContractDetail>(`${BASE}/contracts/${id}`),
  createContract: (body: JobWorkContractCreate) =>
    request<JobWorkContractDetail>(`${BASE}/contracts`, { method: "POST", body: JSON.stringify(body) }),
  updateContract: (id: number, body: JobWorkContractUpdate) =>
    request<JobWorkContractDetail>(`${BASE}/contracts/${id}`, { method: "PUT", body: JSON.stringify(body) }),
  updateAccounting: (id: number, body: JobWorkAccountingUpdate) =>
    request<JobWorkContractDetail>(`${BASE}/contracts/${id}/accounting`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  getContractPrint: (id: number) => request<JobWorkContractPrint>(`${BASE}/contracts/${id}/print`),
  confirmContract: (id: number) =>
    request<JobWorkContractDetail>(`${BASE}/contracts/${id}/confirm`, { method: "POST" }),
  transferToCmtOrder: (id: number) =>
    request<JobWorkCmtTransfer>(`${BASE}/contracts/${id}/transfer-to-order`, { method: "POST" }),

  receiveMaterial: (
    id: number,
    body: { material_id: number; qty: string; doc_no?: string; note?: string; movement_date?: string },
  ) =>
    request<JobWorkContractDetail>(`${BASE}/contracts/${id}/materials/receive`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  receiveMaterialsBatch: (
    id: number,
    body: {
      doc_no?: string | null;
      movement_date?: string | null;
      note?: string | null;
      lines: Array<{ material_id: number; qty: string }>;
    },
  ) =>
    request<JobWorkContractDetail>(`${BASE}/contracts/${id}/materials/receive-batch`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  consumeMaterial: (id: number, body: { material_id: number; qty: string; note?: string }) =>
    request<JobWorkContractDetail>(`${BASE}/contracts/${id}/materials/consume`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  returnMaterial: (id: number, body: { material_id: number; qty: string; note?: string }) =>
    request<JobWorkContractDetail>(`${BASE}/contracts/${id}/materials/return`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  listMaterialLedger: (id: number, params?: { limit?: number; offset?: number }) =>
    requestWithTotal<JobWorkMaterialLedgerRow>(
      `${BASE}/contracts/${id}/materials/ledger${query(params ?? {})}`,
    ),

  produce: (id: number, lines: Array<{ deliverable_id: number; qty_produced: string }>) =>
    request<JobWorkContractDetail>(`${BASE}/contracts/${id}/produce`, {
      method: "POST",
      body: JSON.stringify({ lines }),
    }),
  listDeliveries: (id: number) => request<JobWorkDelivery[]>(`${BASE}/contracts/${id}/deliveries`),
  createDelivery: (
    id: number,
    body: {
      delivery_date?: string;
      reference_doc?: string;
      notes?: string;
      lines: Array<{
        deliverable_id?: number | null;
        style_ref?: string | null;
        color?: string | null;
        size?: string | null;
        qty_delivered: string;
        qty_rejected?: string;
      }>;
    },
  ) =>
    request<JobWorkDelivery>(`${BASE}/contracts/${id}/deliveries`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  getDeliveryPrint: (contractId: number, deliveryId: number) =>
    request<JobWorkDeliveryPrint>(`${BASE}/contracts/${contractId}/deliveries/${deliveryId}/print`),
  /** @deprecated use getDeliveryPrint */
  printDelivery: (contractId: number, deliveryId: number) =>
    request<JobWorkDeliveryPrint>(`${BASE}/contracts/${contractId}/deliveries/${deliveryId}/print`),

  listBills: (id: number) => request<JobWorkBill[]>(`${BASE}/contracts/${id}/bills`),
  createBill: (
    id: number,
    body?: {
      qty_billed?: string;
      bill_date?: string;
      vat_rate_pct?: string;
      exchange_rate?: string;
      request_id?: string;
      notes?: string;
    },
  ) =>
    request<JobWorkBill>(`${BASE}/contracts/${id}/bills`, {
      method: "POST",
      body: JSON.stringify(body ?? {}),
    }),
  cancelBill: (contractId: number, billId: number) =>
    request<JobWorkBill>(`${BASE}/contracts/${contractId}/bills/${billId}/cancel`, { method: "POST" }),
  listReceipts: (id: number) => request<JobWorkReceipt[]>(`${BASE}/contracts/${id}/receipts`),
  createReceipt: (
    id: number,
    body: {
      bill_id: number;
      amount: string;
      cash_or_bank_account_id: number;
      receipt_date?: string;
      exchange_rate?: string;
      request_id?: string;
      notes?: string;
    },
  ) =>
    request<JobWorkReceipt>(`${BASE}/contracts/${id}/receipts`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  closePreview: (id: number) => request<JobWorkCloseReport>(`${BASE}/contracts/${id}/close-preview`),
  closeContract: (id: number) =>
    request<JobWorkContractDetail>(`${BASE}/contracts/${id}/close`, { method: "POST" }),
};

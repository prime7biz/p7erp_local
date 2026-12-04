import type {
  JobWorkContractCreate,
  JobWorkContractDetail,
  JobWorkContractUpdate,
  JobWorkDeliverableIn,
  JobWorkMaterialIn,
} from "@/api/jobWork";

export type JobWorkFormState = {
  customerId: number;
  finalCustomerId: number | null;
  finalCustomerName: string;
  masterContractId: number | null;
  proformaInvoiceId: number | null;
  principalUdRef: string;
  cmRate: string;
  currency: string;
  fx: string;
  vatPct: string;
  paymentTerms: string;
  contractDate: string;
  dueDate: string;
  doCutting: boolean;
  doSewing: boolean;
  doFinishing: boolean;
  deliverables: JobWorkDeliverableIn[];
  materials: JobWorkMaterialIn[];
  terms: string[];
  ourSignatoryName: string;
  ourSignatoryDesignation: string;
  principalSignatoryName: string;
  principalSignatoryDesignation: string;
  contractSignedDate: string;
  costCenterId: number | null;
  arAccountId: number | null;
  revenueAccountId: number | null;
  locationLabel: string;
  notes: string;
};

export function emptyJobWorkForm(): JobWorkFormState {
  return {
    customerId: 0,
    finalCustomerId: null,
    finalCustomerName: "",
    masterContractId: null,
    proformaInvoiceId: null,
    principalUdRef: "",
    cmRate: "",
    currency: "BDT",
    fx: "1",
    vatPct: "",
    paymentTerms: "",
    contractDate: "",
    dueDate: "",
    doCutting: true,
    doSewing: true,
    doFinishing: false,
    deliverables: [{ style_ref: "", color: "", size: "", qty_ordered: "0", notes: "" }],
    materials: [],
    terms: [],
    ourSignatoryName: "",
    ourSignatoryDesignation: "",
    principalSignatoryName: "",
    principalSignatoryDesignation: "",
    contractSignedDate: "",
    costCenterId: null,
    arAccountId: null,
    revenueAccountId: null,
    locationLabel: "",
    notes: "",
  };
}

export function formFromDetail(d: JobWorkContractDetail): JobWorkFormState {
  return {
    customerId: d.customer_id,
    finalCustomerId: d.final_customer_id ?? null,
    finalCustomerName: d.final_customer_name ?? "",
    masterContractId: d.master_contract_id ?? null,
    proformaInvoiceId: d.proforma_invoice_id ?? null,
    principalUdRef: d.principal_ud_ref ?? "",
    cmRate: d.cm_rate,
    currency: d.currency || "BDT",
    fx: d.exchange_rate_default || "1",
    vatPct: d.vat_rate_pct === "0" || d.vat_rate_pct === "0.00" ? "" : d.vat_rate_pct,
    paymentTerms: d.payment_terms ?? "",
    contractDate: d.contract_date ?? "",
    dueDate: d.due_date ?? "",
    doCutting: d.do_cutting,
    doSewing: d.do_sewing,
    doFinishing: d.do_finishing,
    deliverables:
      d.deliverables.length > 0
        ? d.deliverables.map((line) => ({
            style_ref: line.style_ref,
            color: line.color,
            size: line.size,
            style_id: line.style_id ?? null,
            colorway_id: line.colorway_id ?? null,
            order_id: line.order_id ?? null,
            qty_ordered: line.qty_ordered,
            notes: line.notes,
          }))
        : [{ style_ref: "", color: "", size: "", qty_ordered: "0", notes: "" }],
    materials: d.materials.map((m) => ({
      item_id: m.item_id,
      style_id: m.style_id ?? null,
      colorway_id: m.colorway_id ?? null,
      consumption_per_unit: m.consumption_per_unit,
      qty_planned: m.qty_planned,
      notes: m.notes,
    })),
    terms: Array.isArray(d.terms_and_conditions) ? [...d.terms_and_conditions] : [],
    ourSignatoryName: d.our_signatory_name ?? "",
    ourSignatoryDesignation: d.our_signatory_designation ?? "",
    principalSignatoryName: d.principal_signatory_name ?? "",
    principalSignatoryDesignation: d.principal_signatory_designation ?? "",
    contractSignedDate: d.contract_signed_date ?? "",
    costCenterId: d.cost_center_id ?? null,
    arAccountId: d.ar_account_id ?? null,
    revenueAccountId: d.revenue_account_id ?? null,
    locationLabel: d.location_label ?? "",
    notes: d.notes ?? "",
  };
}

export function toCreateBody(form: JobWorkFormState): JobWorkContractCreate {
  const terms = form.terms.map((t) => t.trim()).filter(Boolean);
  return {
    customer_id: form.customerId,
    final_customer_id: form.finalCustomerId,
    final_customer_name: form.finalCustomerName.trim() || null,
    master_contract_id: form.masterContractId,
    proforma_invoice_id: form.proformaInvoiceId,
    principal_ud_ref: form.principalUdRef.trim() || null,
    cm_rate: form.cmRate,
    currency: form.currency || "BDT",
    exchange_rate_default: form.fx || "1",
    vat_rate_pct: form.vatPct || "0",
    do_cutting: form.doCutting,
    do_sewing: form.doSewing,
    do_finishing: form.doFinishing,
    location_label: form.locationLabel.trim() || null,
    contract_date: form.contractDate || null,
    due_date: form.dueDate || null,
    notes: form.notes.trim() || null,
    terms_and_conditions: terms.length ? terms : null,
    payment_terms: form.paymentTerms.trim() || null,
    our_signatory_name: form.ourSignatoryName.trim() || null,
    our_signatory_designation: form.ourSignatoryDesignation.trim() || null,
    principal_signatory_name: form.principalSignatoryName.trim() || null,
    principal_signatory_designation: form.principalSignatoryDesignation.trim() || null,
    contract_signed_date: form.contractSignedDate || null,
    cost_center_id: form.costCenterId,
    ar_account_id: form.arAccountId,
    revenue_account_id: form.revenueAccountId,
    deliverables: form.deliverables.map((d) => ({
      style_ref: d.style_ref?.trim() || null,
      color: d.color?.trim() || null,
      size: d.size?.trim() || null,
      style_id: d.style_id ?? null,
      colorway_id: d.colorway_id ?? null,
      order_id: d.order_id ?? null,
      qty_ordered: d.qty_ordered || "0",
      notes: d.notes?.trim() || null,
    })),
    materials: form.materials
      .filter((m) => m.item_id > 0)
      .map((m) => ({
        item_id: m.item_id,
        style_id: m.style_id ?? null,
        colorway_id: m.colorway_id ?? null,
        consumption_per_unit: m.consumption_per_unit || "0",
        qty_planned: m.qty_planned || "0",
        notes: m.notes?.trim() || null,
      })),
  };
}

export function toUpdateBody(form: JobWorkFormState): JobWorkContractUpdate {
  const { customer_id: _omit, ...rest } = toCreateBody(form);
  void _omit;
  return rest;
}

/** Standard RMG subcontract clauses for the Load standard CMT terms button. */
export const STANDARD_CMT_TERMS: string[] = [
  "The Principal shall supply all free-issue fabric, trims and accessories required for the contracted processes at zero value. Title to unused materials remains with the Principal.",
  "The Contractor (our factory) shall perform only the processes marked on this Contract (Cutting / Sewing / Finishing) and shall not create a valued purchase order or Order BOM against this work.",
  "CM charges are payable at the agreed CM rate × accepted delivered quantity (delivered less rejected). Estimated CM on ordered qty is indicative only and is not a bill.",
  "Rejected pieces attributable to Contractor workmanship may be reworked or deducted from billable quantity as agreed in writing between the parties.",
  "Unused free-issue materials shall be returned to the Principal (or accounted for on the job-work material ledger) before the Contract is closed.",
  "Payment terms stated on this Contract apply. Delayed payment may pause further deliveries until arrears are cleared.",
  "Neither party may assign this Contract without prior written consent of the other party.",
  "This Contract is governed by the laws of Bangladesh. Disputes shall first be attempted to be settled amicably, then by competent courts / arbitration as agreed.",
];

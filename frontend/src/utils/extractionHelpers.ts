import type {
  CustomerAiEnrichResponse,
  InquiryAiEnrichResponse,
  InquiryCreate,
  VendorAiEnrichResponse,
} from "@/api/client";
import type {
  CustomerExtractionResponse,
  FieldApplyState,
  FieldConfidence,
  InquiryExtractionResponse,
  LcExtractionResponse,
  ShippingDocExtractionResponse,
  VendorExtractionResponse,
} from "@/types/extraction";

export const CONFIDENCE_HIGH = 0.85;
export const CONFIDENCE_MEDIUM = 0.6;

export function deriveConfidenceLevel(score: number): FieldConfidence {
  if (score >= CONFIDENCE_HIGH) return "high";
  if (score >= CONFIDENCE_MEDIUM) return "medium";
  return "low";
}

export function formatExtractedValue(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "number") return String(value);
  return String(value);
}

export const CUSTOMER_FIELD_LABELS: Record<string, string> = {
  legalEntityName: "Legal entity name",
  tradeName: "Trade name",
  taxIdVatNumber: "Tax ID / VAT",
  website: "Website",
  primaryContactName: "Primary contact",
  designation: "Designation",
  contactEmail: "Contact email",
  countryCode: "Country code",
  contactPhone: "Phone",
  billingAddressLine1: "Billing address",
  billingCity: "Billing city",
  billingPostalCode: "Billing postal code",
  billingCountry: "Billing country",
  shippingAddressLine1: "Shipping address",
  shippingCity: "Shipping city",
  shippingPostalCode: "Shipping postal code",
  shippingCountry: "Shipping country",
  paymentTerms: "Payment terms",
  defaultIncoterm: "Default Incoterm",
  typicalLeadTimeDays: "Typical lead time (days)",
  industrySegment: "Industry segment",
  complianceLevel: "Compliance level",
  creditLimit: "Credit limit",
  notes: "Notes",
};

export const INQUIRY_FIELD_LABELS: Record<string, string> = {
  customer_name_candidate: "Customer (extracted text)",
  customer_code_candidate: "Customer code (extracted)",
  style_name_candidate: "Style name (extracted)",
  style_ref: "Style ref",
  season: "Season",
  department: "Department",
  quantity: "Quantity",
  target_price: "Target price",
  target_price_currency: "Target price currency",
  currency: "Currency",
  exchange_rate: "Exchange rate",
  expected_delivery_date: "Expected delivery",
  shipping_term: "Shipping term",
  intermediary_name: "Intermediary",
  commission_mode: "Commission mode",
  commission_type: "Commission type",
  commission_value: "Commission value",
  notes: "Notes",
};

export const LC_FIELD_LABELS: Record<string, string> = {
  reference: "Reference",
  lc_number: "LC number",
  contract_type: "Contract type",
  amount: "Amount",
  currency: "Currency",
  buyer_name: "Buyer name",
  bank_name: "Issuing bank",
  contract_date: "Contract date",
  issue_date: "Issue date",
  expiry_date: "Expiry date",
  applicant: "Applicant",
  beneficiary: "Beneficiary",
  incoterms: "Incoterms",
  notes: "Notes",
};

export const PI_FIELD_LABELS: Record<string, string> = {
  reference: "Reference",
  invoice_date: "Invoice date",
  amount: "Amount",
  currency: "Currency",
  buyer_name: "Buyer name",
  buyer_address: "Buyer address",
  consignee_name: "Consignee name",
  consignee_address: "Consignee address",
  terms_of_shipping: "Terms of shipping",
  terms_of_payment: "Terms of payment",
  shipping_country: "Shipping country",
  destination_port_or_airport: "Destination port",
  shipment_port: "Shipment port",
  documents_to_provide: "Documents to provide",
  incoterms: "Incoterms",
  notes: "Notes",
};

export const SHIPPING_FIELD_LABELS: Record<string, string> = {
  reference: "Reference",
  carrier: "Carrier",
  booking_ref: "Booking ref",
  bl_awb: "BL / AWB",
  etd: "ETD",
  eta: "ETA",
  origin_port: "Origin port",
  dest_port: "Destination port",
  container_number: "Container number",
  charges: "Freight / charges amount",
  duty_amount: "Duty amount",
  notes: "Notes",
};

/** Subset used on Landed Cost draft prefill (confirm-first; never auto-allocate). */
export const LANDED_COST_EXTRACT_LABELS: Record<string, string> = {
  charges: "Freight / charges amount",
  duty_amount: "Duty amount",
  reference: "Bill / BL reference",
};

const LANDED_COST_KEYS = Object.keys(LANDED_COST_EXTRACT_LABELS);

const CUSTOMER_KEYS = Object.keys(CUSTOMER_FIELD_LABELS);
const INQUIRY_KEYS = Object.keys(INQUIRY_FIELD_LABELS);
const LC_KEYS = Object.keys(LC_FIELD_LABELS);
const PI_KEYS = Object.keys(PI_FIELD_LABELS);
const SHIPPING_KEYS = Object.keys(SHIPPING_FIELD_LABELS);

export function buildCustomerFieldApplyStates(
  res: CustomerExtractionResponse,
  current: Record<string, string>,
): FieldApplyState[] {
  const out: FieldApplyState[] = [];
  for (const key of CUSTOMER_KEYS) {
    const ef = res.fields[key];
    if (!ef || ef.value === null || ef.value === undefined) continue;
    const extractedDisplay = formatExtractedValue(ef.value);
    if (!extractedDisplay.trim()) continue;
    const cur = current[key] ?? "";
    const conf = typeof ef.confidence === "number" ? ef.confidence : 0;
    const level = deriveConfidenceLevel(conf);
    const hasConflict = cur.trim().length > 0 && cur.trim() !== extractedDisplay.trim();
    out.push({
      fieldKey: key,
      label: CUSTOMER_FIELD_LABELS[key] ?? key,
      extractedValue: extractedDisplay,
      extractedDisplay,
      currentValue: cur,
      applied: false,
      skipped: false,
      hasConflict,
      confidence: conf,
      confidenceLevel: level,
    });
  }
  return out;
}

export function buildCustomerEnrichApplyStates(
  enrich: CustomerAiEnrichResponse,
  current: Record<string, string>,
): FieldApplyState[] {
  const out: FieldApplyState[] = [];
  const sugg = enrich.suggestions ?? {};
  for (const key of CUSTOMER_KEYS) {
    const s = sugg[key];
    if (!s || s.value === null || s.value === undefined) continue;
    const extractedDisplay = formatExtractedValue(s.value);
    if (!extractedDisplay.trim()) continue;
    const cur = current[key] ?? "";
    const conf = typeof s.confidence === "number" ? s.confidence : 0;
    const level = deriveConfidenceLevel(conf);
    const hasConflict = cur.trim().length > 0 && cur.trim() !== extractedDisplay.trim();
    out.push({
      fieldKey: key,
      label: CUSTOMER_FIELD_LABELS[key] ?? key,
      extractedValue: extractedDisplay,
      extractedDisplay,
      currentValue: cur,
      applied: false,
      skipped: false,
      hasConflict,
      confidence: conf,
      confidenceLevel: level,
    });
  }
  return out;
}

export function buildInquiryFieldApplyStates(
  res: InquiryExtractionResponse,
  current: Record<string, string>,
): FieldApplyState[] {
  const out: FieldApplyState[] = [];
  for (const key of INQUIRY_KEYS) {
    const ef = res.fields[key];
    if (!ef || ef.value === null || ef.value === undefined) continue;
    const extractedDisplay = formatExtractedValue(ef.value);
    if (!extractedDisplay.trim() && key !== "notes") continue;
    const cur = current[key] ?? "";
    const conf = typeof ef.confidence === "number" ? ef.confidence : 0;
    const level = deriveConfidenceLevel(conf);
    const hasConflict = cur.trim().length > 0 && cur.trim() !== extractedDisplay.trim();
    out.push({
      fieldKey: key,
      label: INQUIRY_FIELD_LABELS[key] ?? key,
      extractedValue: extractedDisplay,
      extractedDisplay,
      currentValue: cur,
      applied: false,
      skipped: false,
      hasConflict,
      confidence: conf,
      confidenceLevel: level,
    });
  }
  return out;
}

export function buildInquiryEnrichApplyStates(
  enrich: InquiryAiEnrichResponse,
  current: Record<string, string>,
): FieldApplyState[] {
  const out: FieldApplyState[] = [];
  const sugg = enrich.suggestions ?? {};
  for (const key of INQUIRY_KEYS) {
    const s = sugg[key];
    if (!s || s.value === null || s.value === undefined) continue;
    const extractedDisplay = formatExtractedValue(s.value);
    if (!extractedDisplay.trim()) continue;
    const cur = current[key] ?? "";
    const conf = typeof s.confidence === "number" ? s.confidence : 0;
    const level = deriveConfidenceLevel(conf);
    const hasConflict = cur.trim().length > 0 && cur.trim() !== extractedDisplay.trim();
    out.push({
      fieldKey: key,
      label: INQUIRY_FIELD_LABELS[key] ?? key,
      extractedValue: extractedDisplay,
      extractedDisplay,
      currentValue: cur,
      applied: false,
      skipped: false,
      hasConflict,
      confidence: conf,
      confidenceLevel: level,
    });
  }
  return out;
}

/** Snapshot of inquiry form fields comparable to extraction field keys (candidates not stored on form). */
export const VENDOR_FIELD_LABELS: Record<string, string> = {
  vendorDisplayName: "Display name",
  legalName: "Legal name",
  tradeName: "Trade name",
  contactPerson: "Contact person",
  designation: "Designation",
  email: "Email",
  phone: "Phone",
  mobile: "Mobile",
  website: "Website",
  address: "Address",
  addressLine1: "Address line 1",
  city: "City",
  stateOrRegion: "State / region",
  postalCode: "Postal code",
  country: "Country",
  taxId: "Tax ID",
  registrationNumber: "Registration number",
  vendorType: "Vendor type",
  defaultCurrency: "Currency",
  paymentTermsDays: "Payment terms (days)",
  paymentTerms: "Payment terms (text)",
  incoterms: "Incoterms",
  shippingTerms: "Shipping terms",
  leadTimeNotes: "Lead time notes",
  bankName: "Bank name",
  bankAccountTitle: "Account title",
  bankAccountNo: "Account number",
  swiftCode: "SWIFT",
  iban: "IBAN",
  complianceStatus: "Compliance status",
  complianceReferenceNumbers: "Compliance references",
  certificationsSummary: "Certifications",
  onboardingStatus: "Onboarding status",
  remarks: "Remarks",
};

const VENDOR_KEYS = Object.keys(VENDOR_FIELD_LABELS);

export function buildVendorFieldApplyStates(
  res: VendorExtractionResponse,
  current: Record<string, string>,
): FieldApplyState[] {
  const out: FieldApplyState[] = [];
  for (const key of VENDOR_KEYS) {
    const ef = res.fields[key];
    if (!ef || ef.value === null || ef.value === undefined) continue;
    const extractedDisplay = formatExtractedValue(ef.value);
    if (!extractedDisplay.trim()) continue;
    const cur = current[key] ?? "";
    const conf = typeof ef.confidence === "number" ? ef.confidence : 0;
    const level = deriveConfidenceLevel(conf);
    const hasConflict = cur.trim().length > 0 && cur.trim() !== extractedDisplay.trim();
    out.push({
      fieldKey: key,
      label: VENDOR_FIELD_LABELS[key] ?? key,
      extractedValue: extractedDisplay,
      extractedDisplay,
      currentValue: cur,
      applied: false,
      skipped: false,
      hasConflict,
      confidence: conf,
      confidenceLevel: level,
    });
  }
  return out;
}

export function buildVendorEnrichApplyStates(
  enrich: VendorAiEnrichResponse,
  current: Record<string, string>,
): FieldApplyState[] {
  const out: FieldApplyState[] = [];
  const sugg = enrich.suggestions ?? {};
  for (const key of VENDOR_KEYS) {
    const s = sugg[key];
    if (!s || s.value === null || s.value === undefined) continue;
    const extractedDisplay = formatExtractedValue(s.value);
    if (!extractedDisplay.trim()) continue;
    const cur = current[key] ?? "";
    const conf = typeof s.confidence === "number" ? s.confidence : 0;
    const level = deriveConfidenceLevel(conf);
    const hasConflict = cur.trim().length > 0 && cur.trim() !== extractedDisplay.trim();
    out.push({
      fieldKey: key,
      label: VENDOR_FIELD_LABELS[key] ?? key,
      extractedValue: extractedDisplay,
      extractedDisplay,
      currentValue: cur,
      applied: false,
      skipped: false,
      hasConflict,
      confidence: conf,
      confidenceLevel: level,
    });
  }
  return out;
}

export function inquiryFormSnapshot(form: InquiryCreate): Record<string, string> {
  return {
    customer_id: form.customer_id ? String(form.customer_id) : "",
    style_id: form.style_id != null ? String(form.style_id) : "",
    customer_intermediary_id:
      form.customer_intermediary_id != null ? String(form.customer_intermediary_id) : "",
    customer_name_candidate: "",
    customer_code_candidate: "",
    style_name_candidate: "",
    style_ref: form.style_ref ?? "",
    season: form.season ?? "",
    department: form.department ?? "",
    quantity: form.quantity != null ? String(form.quantity) : "",
    target_price: form.target_price ?? "",
    target_price_currency: form.target_price_currency ?? "",
    currency: form.currency ?? "",
    exchange_rate: form.exchange_rate ?? "",
    expected_delivery_date: form.expected_delivery_date ?? "",
    shipping_term: form.shipping_term ?? "",
    intermediary_name: "",
    commission_mode: form.commission_mode ?? "",
    commission_type: form.commission_type ?? "",
    commission_value: form.commission_value != null ? String(form.commission_value) : "",
    notes: form.notes ?? "",
  };
}

function buildFieldApplyStatesFromMap(
  keys: string[],
  labels: Record<string, string>,
  fields: Record<string, { value?: unknown; confidence?: number }>,
  current: Record<string, string>,
): FieldApplyState[] {
  const out: FieldApplyState[] = [];
  for (const key of keys) {
    const ef = fields[key];
    if (!ef || ef.value === null || ef.value === undefined) continue;
    const extractedDisplay = formatExtractedValue(ef.value);
    if (!extractedDisplay.trim() && key !== "notes") continue;
    const cur = current[key] ?? "";
    const conf = typeof ef.confidence === "number" ? ef.confidence : 0;
    const level = deriveConfidenceLevel(conf);
    const hasConflict = cur.trim().length > 0 && cur.trim() !== extractedDisplay.trim();
    out.push({
      fieldKey: key,
      label: labels[key] ?? key,
      extractedValue: extractedDisplay,
      extractedDisplay,
      currentValue: cur,
      applied: false,
      skipped: false,
      hasConflict,
      confidence: conf,
      confidenceLevel: level,
    });
  }
  return out;
}

export function buildLcFieldApplyStates(
  res: LcExtractionResponse,
  current: Record<string, string>,
): FieldApplyState[] {
  return buildFieldApplyStatesFromMap(LC_KEYS, LC_FIELD_LABELS, res.fields, current);
}

export function buildPiFieldApplyStates(
  res: import("@/types/extraction").PiExtractionResponse,
  current: Record<string, string>,
): FieldApplyState[] {
  return buildFieldApplyStatesFromMap(PI_KEYS, PI_FIELD_LABELS, res.fields, current);
}

export function buildShippingFieldApplyStates(
  res: ShippingDocExtractionResponse,
  current: Record<string, string>,
): FieldApplyState[] {
  return buildFieldApplyStatesFromMap(SHIPPING_KEYS, SHIPPING_FIELD_LABELS, res.fields, current);
}

export function buildLandedCostFieldApplyStates(
  res: ShippingDocExtractionResponse,
  current: Record<string, string>,
): FieldApplyState[] {
  return buildFieldApplyStatesFromMap(LANDED_COST_KEYS, LANDED_COST_EXTRACT_LABELS, res.fields, current);
}

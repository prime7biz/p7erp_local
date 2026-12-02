/** Which record is open on screen, so the AI assistant can answer "this order" questions. */
export type ScreenRecordType =
  | "order"
  | "customer"
  | "style"
  | "voucher"
  | "employee"
  | "inquiry"
  | "quotation"
  | "proforma_invoice"
  | "master_contract"
  | "goods_receiving"
  | "delivery_challan"
  | "purchase_order"
  | "btb_lc";

export type ScreenContext = {
  route: string;
  record_type: ScreenRecordType;
  record_id: number;
};

const PATTERNS: { type: ScreenRecordType; re: RegExp; noun: string }[] = [
  { type: "order", re: /\/app\/orders\/(\d+)(?:\/|$)/, noun: "order" },
  { type: "customer", re: /\/app\/customers\/(\d+)(?:\/|$)/, noun: "customer" },
  { type: "style", re: /\/app\/merchandising\/styles\/(\d+)(?:\/|$)/, noun: "style" },
  { type: "voucher", re: /\/app\/accounts\/vouchers\/(\d+)(?:\/|$)/, noun: "voucher" },
  { type: "employee", re: /\/app\/hr\/employees\/(\d+)(?:\/|$)/, noun: "employee" },
  { type: "inquiry", re: /\/app\/inquiries\/(\d+)(?:\/|$)/, noun: "inquiry" },
  { type: "quotation", re: /\/app\/quotations\/(\d+)(?:\/|$)/, noun: "quotation" },
  {
    type: "proforma_invoice",
    re: /\/app\/commercial\/proforma-invoices\/(\d+)(?:\/|$)/,
    noun: "proforma invoice",
  },
  {
    type: "master_contract",
    re: /\/app\/commercial\/master-contracts\/(\d+)(?:\/|$)/,
    noun: "master contract",
  },
  {
    type: "goods_receiving",
    re: /\/app\/inventory\/goods-receiving\/(\d+)(?:\/|$)/,
    noun: "GRN",
  },
  {
    type: "delivery_challan",
    re: /\/app\/inventory\/delivery-challans\/(\d+)(?:\/|$)/,
    noun: "delivery challan",
  },
  {
    type: "purchase_order",
    re: /\/app\/inventory\/purchase-orders\/(\d+)(?:\/|$)/,
    noun: "purchase order",
  },
  // BTB LCs are list-only today (`/app/commercial/btb-lcs`); use screenContextForRecord + Ask AI chip.
];

export function screenContextFromPath(pathname: string): ScreenContext | null {
  for (const p of PATTERNS) {
    const m = p.re.exec(pathname);
    if (m) {
      const id = Number(m[1]);
      if (Number.isSafeInteger(id) && id > 0) return { route: pathname.slice(0, 300), record_type: p.type, record_id: id };
    }
  }
  return null;
}

export function screenRecordNoun(type: ScreenRecordType): string {
  if (type === "btb_lc") return "BTB LC";
  return PATTERNS.find((p) => p.type === type)?.noun ?? "record";
}

/** Build a screen context for list rows that have no detail URL (e.g. PO Ask AI chip). */
export function screenContextForRecord(
  record_type: ScreenRecordType,
  record_id: number,
  routeHint?: string,
): ScreenContext | null {
  if (!Number.isSafeInteger(record_id) || record_id < 1) return null;
  const route =
    routeHint?.slice(0, 300) ||
    (record_type === "purchase_order"
      ? `/app/inventory/purchase-orders/${record_id}/print`
      : record_type === "btb_lc"
        ? `/app/commercial/btb-lcs?highlight=${record_id}`
        : `/app/${record_type}/${record_id}`);
  return { route, record_type, record_id };
}

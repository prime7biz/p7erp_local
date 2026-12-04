import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  canBillJobWork,
  jobWorkApi,
  jobWorkLookupLabel,
  type JobWorkBill,
  type JobWorkContractDetail,
  type JobWorkLookupOption,
  type JobWorkReceipt,
} from "@/api/jobWork";
import { LocalSearchSelect } from "@/components/app/LocalSearchSelect";
import { RemoteSearchSelect } from "@/components/app/RemoteSearchSelect";
import { RowActionsMenu } from "@/components/app/RowActionsMenu";
import { isMenuPermissionAllowed } from "@/components/shell/sidebarNavUtils";
import { useAuth } from "@/context/AuthContext";
import { formatMoney } from "@/lib/money";
import { logApiError } from "@/utils/logApiError";
import {
  fetchJobWorkCostCenterPage,
  hydrateJobWorkCostCenter,
  makeAccountHydrator,
  makeAccountPageFetcher,
} from "./jobWorkLookups";

type Props = {
  detail: JobWorkContractDetail;
  bills: JobWorkBill[];
  receipts: JobWorkReceipt[];
  receiptBillId: number;
  receiptAmount: string;
  cashAccountId: number;
  saving: boolean;
  onReceiptBillId: (id: number) => void;
  onReceiptAmount: (amount: string) => void;
  onCashAccountId: (id: number) => void;
  onAction: (fn: () => Promise<unknown>, ok: string) => Promise<void>;
};

function billOutstanding(b: JobWorkBill): string {
  const gross = Number(b.gross_amount);
  const received = Number(b.amount_received);
  if (!Number.isFinite(gross) || !Number.isFinite(received)) return "—";
  return (gross - received).toFixed(2);
}

/** CM bill (delivered × rate) and cash/bank receipts against AR. */
export function JobWorkBillingPanel({
  detail,
  bills,
  receipts,
  receiptBillId,
  receiptAmount,
  cashAccountId,
  saving,
  onReceiptBillId,
  onReceiptAmount,
  onCashAccountId,
  onAction,
}: Props) {
  const { me, hasPermission } = useAuth();
  const canBill = canBillJobWork(me);
  const authorityOn = me?.authority_classes_enabled === true;
  const canFinance = isMenuPermissionAllowed(
    "finance.access",
    me?.feature_flags ?? {},
    hasPermission,
    authorityOn,
  );
  const hasActiveBills = Boolean(detail.has_active_bills) || bills.some((b) => b.status !== "CANCELLED");
  const accountsLocked = hasActiveBills;

  const [editAccounts, setEditAccounts] = useState(false);
  const [costCenterId, setCostCenterId] = useState<number | null>(detail.cost_center_id ?? null);
  const [arAccountId, setArAccountId] = useState<number | null>(detail.ar_account_id ?? null);
  const [revenueAccountId, setRevenueAccountId] = useState<number | null>(detail.revenue_account_id ?? null);

  const [qtyBilled, setQtyBilled] = useState(detail.billable_qty || "");
  const [billDate, setBillDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [vatPct, setVatPct] = useState(detail.vat_rate_pct || "0");
  const [fx, setFx] = useState(detail.exchange_rate_default || "1");
  const [billNotes, setBillNotes] = useState("");

  const [cashOptions, setCashOptions] = useState<Array<{ value: number; label: string; meta?: JobWorkLookupOption }>>([]);
  const [receiptDate, setReceiptDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [receiptNotes, setReceiptNotes] = useState("");
  const [receiptFx, setReceiptFx] = useState(detail.exchange_rate_default || "1");
  const [openActionsId, setOpenActionsId] = useState<number | string | null>(null);

  useEffect(() => {
    setCostCenterId(detail.cost_center_id ?? null);
    setArAccountId(detail.ar_account_id ?? null);
    setRevenueAccountId(detail.revenue_account_id ?? null);
    setQtyBilled(detail.billable_qty || "");
    setVatPct(detail.vat_rate_pct || "0");
    setFx(detail.exchange_rate_default || "1");
  }, [detail]);

  useEffect(() => {
    void jobWorkApi
      .lookupAccounts({ kind: "cash_bank", limit: 100, offset: 0 })
      .then((res) =>
        setCashOptions(
          res.rows.map((r) => ({ value: r.id, label: jobWorkLookupLabel(r), meta: r })),
        ),
      )
      .catch((e) => logApiError("JobWorkBillingPanel.cashAccounts", e));
  }, []);

  const fetchAr = useMemo(
    () => makeAccountPageFetcher("receivable", detail.customer_id),
    [detail.customer_id],
  );
  const hydrateAr = useMemo(
    () => makeAccountHydrator("receivable", detail.customer_id),
    [detail.customer_id],
  );
  const fetchRev = useMemo(() => makeAccountPageFetcher("revenue"), []);
  const hydrateRev = useMemo(() => makeAccountHydrator("revenue"), []);

  const arLabel =
    detail.ar_account_label || detail.default_ar_account_label || "Trade Receivable (system default)";
  const revLabel =
    detail.revenue_account_label || detail.default_revenue_account_label || "Service Revenue (system default)";
  const ccLabel = detail.cost_center_label || "—";

  const preview = useMemo(() => {
    const qty = Number(qtyBilled || "0");
    const rate = Number(detail.cm_rate || "0");
    const vat = Number(vatPct || "0");
    if (!Number.isFinite(qty) || !Number.isFinite(rate) || !Number.isFinite(vat)) {
      return { net: "—", vatAmt: "—", gross: "—" };
    }
    const net = qty * rate;
    const vatAmt = (net * vat) / 100;
    const gross = net + vatAmt;
    return {
      net: net.toFixed(2),
      vatAmt: vatAmt.toFixed(2),
      gross: gross.toFixed(2),
    };
  }, [qtyBilled, detail.cm_rate, vatPct]);

  const openBills = bills.filter((b) => b.status === "OPEN" || b.status === "PARTIAL");

  useEffect(() => {
    const selected = openBills.find((b) => b.id === receiptBillId);
    if (selected && !receiptAmount) {
      onReceiptAmount(billOutstanding(selected));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only when bill selection changes
  }, [receiptBillId]);

  return (
    <div className="space-y-4">
      <div className="rounded-xl border border-gray-200 bg-white p-4 text-sm">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <p className="font-medium">Accounts tagging</p>
            <ul className="mt-2 space-y-1 text-gray-700">
              <li>Cost center: {ccLabel}</li>
              <li>AR ledger: {arLabel}</li>
              <li>CM revenue: {revLabel}</li>
              {Number(detail.vat_rate_pct || "0") > 0 ? <li>Output VAT: VAT Payable (system)</li> : null}
            </ul>
          </div>
          {canBill && !accountsLocked ? (
            <button
              type="button"
              className="rounded-lg border px-2.5 py-1 text-xs"
              onClick={() => setEditAccounts((v) => !v)}
            >
              {editAccounts ? "Hide editor" : "Edit accounts tagging"}
            </button>
          ) : null}
          {accountsLocked ? <p className="text-xs text-amber-800">Locked after first bill</p> : null}
        </div>
        {editAccounts && canBill && !accountsLocked ? (
          <div className="mt-3 grid gap-3 border-t pt-3 md:grid-cols-2">
            <label className="text-sm md:col-span-2">
              Cost center
              <div className="mt-1">
                <RemoteSearchSelect
                  value={costCenterId}
                  onChange={(v) => setCostCenterId(v ? Number(v) : null)}
                  fetchPage={fetchJobWorkCostCenterPage}
                  hydrateById={hydrateJobWorkCostCenter}
                  placeholder="Search cost center"
                  menuPortal
                  allowClear
                />
              </div>
            </label>
            <label className="text-sm">
              AR ledger
              <div className="mt-1">
                <RemoteSearchSelect
                  value={arAccountId}
                  onChange={(v) => setArAccountId(v ? Number(v) : null)}
                  fetchPage={fetchAr}
                  hydrateById={hydrateAr}
                  placeholder="Trade receivable"
                  menuPortal
                  allowClear
                />
              </div>
            </label>
            <label className="text-sm">
              CM revenue ledger
              <div className="mt-1">
                <RemoteSearchSelect
                  value={revenueAccountId}
                  onChange={(v) => setRevenueAccountId(v ? Number(v) : null)}
                  fetchPage={fetchRev}
                  hydrateById={hydrateRev}
                  placeholder="Service revenue"
                  menuPortal
                  allowClear
                />
              </div>
            </label>
            <button
              type="button"
              disabled={saving}
              className="rounded-lg bg-brand-primary px-3 py-2 text-white md:col-span-2"
              onClick={() =>
                void onAction(
                  () =>
                    jobWorkApi.updateAccounting(detail.id, {
                      cost_center_id: costCenterId,
                      ar_account_id: arAccountId,
                      revenue_account_id: revenueAccountId,
                    }),
                  "Accounts tagging saved",
                ).then(() => setEditAccounts(false))
              }
            >
              Save accounts tagging
            </button>
          </div>
        ) : null}
      </div>

      <div className="rounded-xl border border-gray-200 bg-white p-4 text-sm">
        <p className="font-medium">
          Raise CM bill · Billable qty {detail.billable_qty} · CM {formatMoney(detail.cm_rate)} {detail.currency}
        </p>
        {detail.status !== "CLOSED" && detail.status !== "DRAFT" ? (
          <div className="mt-3 grid gap-3 md:grid-cols-2">
            <label>
              Qty to bill
              <input
                className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-2"
                value={qtyBilled}
                onChange={(e) => setQtyBilled(e.target.value)}
              />
            </label>
            <label>
              Bill date
              <input
                type="date"
                className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-2"
                value={billDate}
                onChange={(e) => setBillDate(e.target.value)}
              />
            </label>
            <label>
              VAT %
              <input
                className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-2"
                value={vatPct}
                onChange={(e) => setVatPct(e.target.value)}
              />
            </label>
            <label>
              Exchange rate
              <input
                className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-2"
                value={fx}
                onChange={(e) => setFx(e.target.value)}
              />
            </label>
            <label className="md:col-span-2">
              Notes
              <input
                className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-2"
                value={billNotes}
                onChange={(e) => setBillNotes(e.target.value)}
              />
            </label>
            <div className="rounded-lg border border-sky-100 bg-sky-50 p-3 text-xs text-sky-950 md:col-span-2">
              <p className="font-medium">Live accounting entry preview</p>
              <p className="mt-1">
                Dr [{arLabel}] = {preview.gross} {detail.currency}
              </p>
              <p>
                Cr [{revLabel}] = {preview.net} {detail.currency}
              </p>
              {Number(preview.vatAmt) > 0 ? (
                <p>
                  Cr [VAT Output] = {preview.vatAmt} {detail.currency}
                </p>
              ) : null}
              <p>Cost center: {ccLabel}</p>
            </div>
            <button
              type="button"
              disabled={saving}
              className="rounded-lg bg-brand-primary px-3 py-2 text-white md:col-span-2"
              onClick={() =>
                void onAction(
                  () =>
                    jobWorkApi.createBill(detail.id, {
                      qty_billed: qtyBilled || undefined,
                      bill_date: billDate || undefined,
                      vat_rate_pct: vatPct || "0",
                      exchange_rate: fx || undefined,
                      notes: billNotes || undefined,
                      request_id: `bill-${detail.id}-${Date.now()}`,
                    }),
                  "Bill posted",
                )
              }
            >
              Post CM bill
            </button>
          </div>
        ) : null}
      </div>

      <div className="overflow-x-auto rounded-xl border border-gray-200 bg-white p-4 text-sm">
        <p className="font-medium">Bills</p>
        <table className="mt-2 min-w-full text-left">
          <thead className="bg-gray-50 text-xs uppercase text-gray-500">
            <tr>
              <th className="px-2 py-2">Bill</th>
              <th className="px-2 py-2">Date</th>
              <th className="px-2 py-2">Qty</th>
              <th className="px-2 py-2">Net</th>
              <th className="px-2 py-2">VAT</th>
              <th className="px-2 py-2">Gross</th>
              <th className="px-2 py-2">Received</th>
              <th className="px-2 py-2">Outstanding</th>
              <th className="px-2 py-2">Status</th>
              <th className="px-2 py-2">Voucher</th>
              <th className="px-2 py-2">AR bill</th>
              <th className="px-2 py-2">Actions</th>
            </tr>
          </thead>
          <tbody>
            {bills.map((b) => {
              const voucherLabel = b.voucher_number || (b.voucher_id ? `#${b.voucher_id}` : "—");
              return (
                <tr key={b.id} className="border-t">
                  <td className="px-2 py-2">{b.bill_no}</td>
                  <td className="px-2 py-2">{b.bill_date}</td>
                  <td className="px-2 py-2">{b.qty_billed}</td>
                  <td className="px-2 py-2">{formatMoney(b.net_amount)}</td>
                  <td className="px-2 py-2">{formatMoney(b.vat_amount)}</td>
                  <td className="px-2 py-2">{formatMoney(b.gross_amount)}</td>
                  <td className="px-2 py-2">{formatMoney(b.amount_received)}</td>
                  <td className="px-2 py-2">{billOutstanding(b)}</td>
                  <td className="px-2 py-2">{b.status}</td>
                  <td className="px-2 py-2">
                    {b.voucher_id && canFinance ? (
                      <Link className="text-brand-primary hover:underline" to={`/app/accounts/vouchers/${b.voucher_id}`}>
                        {voucherLabel}
                      </Link>
                    ) : (
                      voucherLabel
                    )}
                  </td>
                  <td className="px-2 py-2">{b.ar_bill_no || "—"}</td>
                  <td className="px-2 py-2">
                    <RowActionsMenu
                      rowId={b.id}
                      openId={openActionsId}
                      onOpenChange={setOpenActionsId}
                      items={[
                        ...(b.voucher_id && canFinance
                          ? [
                              {
                                key: "voucher",
                                label: "View voucher",
                                href: `/app/accounts/vouchers/${b.voucher_id}`,
                              },
                            ]
                          : []),
                        ...(b.status !== "CANCELLED" && b.amount_received === "0.00"
                          ? [
                              {
                                key: "cancel",
                                label: "Cancel bill",
                                danger: true,
                                onClick: () =>
                                  void onAction(() => jobWorkApi.cancelBill(detail.id, b.id), "Bill cancelled"),
                              },
                            ]
                          : []),
                      ]}
                    />
                  </td>
                </tr>
              );
            })}
            {bills.length === 0 ? (
              <tr>
                <td colSpan={12} className="px-2 py-3 text-gray-500">
                  No bills yet
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>

      <div className="rounded-xl border border-gray-200 bg-white p-4 text-sm">
        <p className="mb-2 font-medium">Cash / bank receipt</p>
        <div className="grid gap-2 md:grid-cols-2">
          <label>
            Open bill
            <select
              value={receiptBillId}
              onChange={(e) => {
                const id = Number(e.target.value);
                onReceiptBillId(id);
                const bill = openBills.find((b) => b.id === id);
                if (bill) onReceiptAmount(billOutstanding(bill));
              }}
              className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-2"
            >
              <option value={0}>Select bill</option>
              {openBills.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.bill_no} · due {billOutstanding(b)} {b.currency}
                </option>
              ))}
            </select>
          </label>
          <label>
            Amount
            <input
              value={receiptAmount}
              onChange={(e) => onReceiptAmount(e.target.value)}
              className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-2"
            />
          </label>
          <label>
            Cash / bank ledger
            <div className="mt-1">
              <LocalSearchSelect
                value={cashAccountId || null}
                onChange={(v) => onCashAccountId(Number(v || 0))}
                options={cashOptions}
                placeholder="Search cash / bank"
                menuPortal
              />
            </div>
          </label>
          <label>
            Receipt date
            <input
              type="date"
              value={receiptDate}
              onChange={(e) => setReceiptDate(e.target.value)}
              className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-2"
            />
          </label>
          <label>
            Exchange rate
            <input
              value={receiptFx}
              onChange={(e) => setReceiptFx(e.target.value)}
              className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-2"
            />
          </label>
          <label>
            Notes
            <input
              value={receiptNotes}
              onChange={(e) => setReceiptNotes(e.target.value)}
              className="mt-1 w-full rounded-lg border border-gray-300 px-2 py-2"
            />
          </label>
        </div>
        <button
          type="button"
          disabled={saving || !receiptBillId || !cashAccountId}
          className="mt-3 rounded-lg border px-3 py-2"
          onClick={() =>
            void onAction(
              () =>
                jobWorkApi.createReceipt(detail.id, {
                  bill_id: receiptBillId,
                  amount: receiptAmount,
                  cash_or_bank_account_id: cashAccountId,
                  receipt_date: receiptDate || undefined,
                  exchange_rate: receiptFx || undefined,
                  notes: receiptNotes || undefined,
                  request_id: `rcpt-${receiptBillId}-${Date.now()}`,
                }),
              "Receipt posted",
            )
          }
        >
          Post receipt
        </button>
        <div className="mt-3 space-y-2">
          {receipts.map((r) => {
            const voucherLabel = r.voucher_number || (r.voucher_id ? `#${r.voucher_id}` : "—");
            return (
              <p key={r.id} className="border-t pt-2">
                {r.receipt_no} · {formatMoney(r.amount)} {r.currency} · {r.status}
                {r.cash_account_label ? ` · ${r.cash_account_label}` : ""}
                {" · Voucher "}
                {r.voucher_id && canFinance ? (
                  <Link className="text-brand-primary hover:underline" to={`/app/accounts/vouchers/${r.voucher_id}`}>
                    {voucherLabel}
                  </Link>
                ) : (
                  voucherLabel
                )}
              </p>
            );
          })}
        </div>
      </div>
    </div>
  );
}

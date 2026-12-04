import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams, useMatch } from "react-router-dom";
import {
  jobWorkApi,
  type JobWorkBill,
  type JobWorkCloseReport,
  type JobWorkContractDetail,
  type JobWorkDelivery,
  type JobWorkReceipt,
} from "@/api/jobWork";
import { AppPageHeader } from "@/components/app/AppPageHeader";
import { LinkedRecordsSection } from "@/components/app/LinkedRecordsSection";
import { WorkflowSummaryStrip } from "@/components/app/WorkflowSummaryStrip";
import { mobilePageStickyActionsClass } from "@/components/app/listPageLayout";
import { isMenuPermissionAllowed } from "@/components/shell/sidebarNavUtils";
import { useAuth } from "@/context/AuthContext";
import { useUnsavedChangesGuard } from "@/hooks/useUnsavedChangesGuard";
import { formatMoney } from "@/lib/money";
import { logApiError } from "@/utils/logApiError";
import { JobWorkBillingPanel } from "./components/JobWorkBillingPanel";
import { JobWorkCreateForm } from "./components/JobWorkCreateForm";
import { JobWorkDeliverablesPanel } from "./components/JobWorkDeliverablesPanel";
import { JobWorkMaterialsPanel } from "./components/JobWorkMaterialsPanel";
import {
  emptyJobWorkForm,
  formFromDetail,
  toCreateBody,
  toUpdateBody,
  type JobWorkFormState,
} from "./components/jobWorkFormState";

type TabId = "contract" | "materials" | "production" | "delivery" | "billing";

export function InboundJobWorkDetailPage() {
  const navigate = useNavigate();
  const { me, hasPermission } = useAuth();
  const { jobId } = useParams<{ jobId: string }>();
  const isNew = Boolean(useMatch({ path: "/app/production/job-work/new", end: true }));
  const idNum = jobId && jobId !== "new" ? Number(jobId) : NaN;

  const [tab, setTab] = useState<TabId>("contract");
  const [detail, setDetail] = useState<JobWorkContractDetail | null>(null);
  const [deliveries, setDeliveries] = useState<JobWorkDelivery[]>([]);
  const [bills, setBills] = useState<JobWorkBill[]>([]);
  const [receipts, setReceipts] = useState<JobWorkReceipt[]>([]);
  const [closeReport, setCloseReport] = useState<JobWorkCloseReport | null>(null);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [loading, setLoading] = useState(!isNew);
  const [saving, setSaving] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [form, setForm] = useState<JobWorkFormState>(emptyJobWorkForm);

  const [matQty, setMatQty] = useState("1");
  const [matLineId, setMatLineId] = useState(0);
  const [prodQty, setProdQty] = useState<Record<number, string>>({});
  const [delQty, setDelQty] = useState<Record<number, string>>({});
  const [rejQty, setRejQty] = useState<Record<number, string>>({});
  const [receiptAmount, setReceiptAmount] = useState("");
  const [receiptBillId, setReceiptBillId] = useState(0);
  const [cashAccountId, setCashAccountId] = useState(0);

  useUnsavedChangesGuard(dirty && (isNew || tab === "contract"));

  const authorityOn = me?.authority_classes_enabled === true;
  const canMerch = isMenuPermissionAllowed(
    "merch.access",
    me?.feature_flags ?? {},
    hasPermission,
    authorityOn,
  );
  const canFinance = isMenuPermissionAllowed(
    "finance.access",
    me?.feature_flags ?? {},
    hasPermission,
    authorityOn,
  );

  const load = useCallback(async () => {
    if (!Number.isFinite(idNum)) return;
    setLoading(true);
    setError("");
    try {
      const d = await jobWorkApi.getContract(idNum);
      setDetail(d);
      setForm(formFromDetail(d));
      setDirty(false);
      const [dels, bs, rs, preview] = await Promise.all([
        jobWorkApi.listDeliveries(idNum),
        jobWorkApi.listBills(idNum),
        jobWorkApi.listReceipts(idNum),
        jobWorkApi.closePreview(idNum).catch(() => null),
      ]);
      setDeliveries(dels);
      setBills(bs);
      setReceipts(rs);
      setCloseReport(preview);
      const pq: Record<number, string> = {};
      for (const line of d.deliverables) pq[line.id] = line.qty_produced;
      setProdQty(pq);
      if (d.materials[0]) setMatLineId(d.materials[0].id);
      if (bs[0]) setReceiptBillId(bs[0].id);
    } catch (e) {
      logApiError("InboundJobWorkDetailPage.load", e);
      setError(e instanceof Error ? e.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, [idNum]);

  useEffect(() => {
    if (!isNew) void load();
  }, [isNew, load]);

  const workflowItems = useMemo(() => {
    const status = (detail?.status || (isNew ? "DRAFT" : "")).toUpperCase();
    return [
      { label: "Status", value: status || "—" },
      { label: "Ordered", value: detail?.qty_ordered_total || "0" },
      { label: "Delivered", value: detail?.qty_delivered_accepted || "0" },
      { label: "Billable", value: detail?.billable_qty || "0" },
      { label: "Billed", value: detail ? `${formatMoney(detail.amount_billed)} ${detail.currency}` : "—" },
      { label: "Received", value: detail ? `${formatMoney(detail.amount_received)} ${detail.currency}` : "—" },
    ];
  }, [detail, isNew]);

  function updateForm(next: JobWorkFormState) {
    setForm(next);
    setDirty(true);
  }

  async function createContract() {
    setSaving(true);
    setError("");
    setSuccess("");
    try {
      if (!form.customerId || !form.cmRate || !(form.doCutting || form.doSewing || form.doFinishing)) {
        setError("Customer, CM rate and at least one process are required");
        return;
      }
      const created = await jobWorkApi.createContract(toCreateBody(form));
      setDirty(false);
      navigate(`/app/production/job-work/${created.id}`, { replace: true });
    } catch (e) {
      logApiError("InboundJobWorkDetailPage.create", e);
      setError(e instanceof Error ? e.message : "Create failed");
    } finally {
      setSaving(false);
    }
  }

  async function saveContractEdits() {
    if (!detail) return;
    setSaving(true);
    setError("");
    setSuccess("");
    try {
      if (!(form.doCutting || form.doSewing || form.doFinishing)) {
        setError("Select at least one process");
        return;
      }
      const updated = await jobWorkApi.updateContract(detail.id, toUpdateBody(form));
      setDetail(updated);
      setForm(formFromDetail(updated));
      setDirty(false);
      setSuccess("Contract saved");
      await load();
    } catch (e) {
      logApiError("InboundJobWorkDetailPage.update", e);
      setError(e instanceof Error ? e.message : "Update failed");
    } finally {
      setSaving(false);
    }
  }

  async function run(action: () => Promise<unknown>, ok: string) {
    setSaving(true);
    setError("");
    setSuccess("");
    try {
      await action();
      setSuccess(ok);
      await load();
    } catch (e) {
      logApiError("InboundJobWorkDetailPage.action", e);
      setError(e instanceof Error ? e.message : "Action failed");
    } finally {
      setSaving(false);
    }
  }

  const editableStatuses = detail?.status === "DRAFT" || detail?.status === "CONFIRMED";
  const showTransfer =
    detail &&
    detail.status !== "DRAFT" &&
    detail.status !== "CLOSED" &&
    canMerch;

  if (loading) {
    return <div className="p-6 text-sm text-gray-500">Loading…</div>;
  }

  if (isNew) {
    return (
      <div className="space-y-4 p-4 md:p-6">
        <AppPageHeader
          title="New inbound job work"
          description="Contract from another factory — they supply materials; you charge one CM rate on delivered pieces"
          backTo={{ label: "Job work list", to: "/app/production/job-work" }}
        />
        {error ? <p className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p> : null}
        <JobWorkCreateForm mode="create" form={form} onChange={updateForm} me={me} />
        <div className={mobilePageStickyActionsClass}>
          <button
            type="button"
            disabled={saving}
            onClick={() => void createContract()}
            className="rounded-lg bg-brand-primary px-4 py-2 text-sm font-medium text-white disabled:opacity-60"
          >
            {saving ? "Saving…" : "Create contract"}
          </button>
        </div>
      </div>
    );
  }

  if (!detail) {
    return (
      <div className="p-6">
        <p className="text-sm text-red-600">{error || "Contract not found"}</p>
        <Link to="/app/production/job-work" className="text-brand-primary">
          Back to list
        </Link>
      </div>
    );
  }

  const tabs: Array<{ id: TabId; label: string }> = [
    { id: "contract", label: "Contract" },
    { id: "materials", label: "Materials" },
    { id: "production", label: "Production" },
    { id: "delivery", label: "Delivery" },
    { id: "billing", label: "Billing & payment" },
  ];

  return (
    <div className="space-y-4 p-4 md:p-6">
      <AppPageHeader
        title={detail.contract_no}
        description={`${detail.customer_name || `Customer #${detail.customer_id}`} · ${detail.status} · CM ${formatMoney(detail.cm_rate)} ${detail.currency}`}
        backTo={{ label: "Job work list", to: "/app/production/job-work" }}
        actions={
          <div className="flex flex-wrap gap-2">
            <Link
              to={`/app/production/job-work/${detail.id}/print`}
              className="rounded-lg border border-gray-300 px-3 py-1.5 text-sm"
            >
              Print contract
            </Link>
            {detail.status === "DRAFT" ? (
              <button
                type="button"
                disabled={saving}
                className="rounded-lg border border-gray-300 px-3 py-1.5 text-sm"
                onClick={() => void run(() => jobWorkApi.confirmContract(detail.id), "Confirmed")}
              >
                Confirm
              </button>
            ) : null}
            {showTransfer && !detail.linked_order_id ? (
              <button
                type="button"
                disabled={saving}
                className="rounded-lg border border-sky-300 bg-sky-50 px-3 py-1.5 text-sm text-sky-900"
                onClick={() =>
                  void run(async () => {
                    const res = await jobWorkApi.transferToCmtOrder(detail.id);
                    setSuccess(
                      res.already_transferred
                        ? `Already linked to ${res.order_code}`
                        : `Transferred to ${res.order_code} (${res.followup_actions_created} TNA steps)`,
                    );
                  }, "CMT order ready")
                }
              >
                Transfer to CMT Order
              </button>
            ) : null}
            {detail.status !== "CLOSED" ? (
              <button
                type="button"
                disabled={saving || !(closeReport?.can_close)}
                className="rounded-lg bg-brand-primary px-3 py-1.5 text-sm text-white disabled:opacity-50"
                onClick={() => void run(() => jobWorkApi.closeContract(detail.id), "Closed")}
              >
                Close job
              </button>
            ) : null}
          </div>
        }
        belowTitle={<WorkflowSummaryStrip items={workflowItems} />}
      />

      {error ? <p className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p> : null}
      {success ? <p className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800">{success}</p> : null}

      {detail.linked_order_id ? (
        <div className="rounded-xl border border-sky-200 bg-sky-50 p-4 text-sm text-sky-950">
          <p className="font-medium">Linked CMT Order {detail.linked_order_code || `#${detail.linked_order_id}`}</p>
          <div className="mt-2 flex flex-wrap gap-2">
            <Link className="rounded-lg border border-sky-300 bg-white px-2.5 py-1 text-xs" to={`/app/orders/${detail.linked_order_id}`}>
              Open order
            </Link>
            <Link
              className="rounded-lg border border-sky-300 bg-white px-2.5 py-1 text-xs"
              to={`/app/followup?order_id=${detail.linked_order_id}`}
            >
              TNA / Follow-up
            </Link>
            {detail.linked_style_id ? (
              <Link
                className="rounded-lg border border-sky-300 bg-white px-2.5 py-1 text-xs"
                to={`/app/merchandising/styles/${detail.linked_style_id}`}
              >
                Style / Tech Pack
              </Link>
            ) : null}
          </div>
        </div>
      ) : null}

      <LinkedRecordsSection
        title="Linked records"
        columns={[
          {
            title: "Bills",
            rows: bills
              .filter((b) => b.voucher_id)
              .map((b) => ({
                id: b.id,
                label: b.bill_no,
                sub: `${formatMoney(b.gross_amount)} ${b.currency} · ${b.status}`,
                to: canFinance ? `/app/accounts/vouchers/${b.voucher_id}` : `/app/production/job-work/${detail.id}`,
              })),
          },
          {
            title: "Receipts",
            rows: receipts
              .filter((r) => r.voucher_id)
              .map((r) => ({
                id: r.id,
                label: r.receipt_no,
                sub: `${formatMoney(r.amount)} ${r.currency}`,
                to: canFinance ? `/app/accounts/vouchers/${r.voucher_id}` : `/app/production/job-work/${detail.id}`,
              })),
          },
          {
            title: "Deliveries",
            rows: deliveries.map((d) => ({
              id: d.id,
              label: d.delivery_no,
              sub: `Accepted ${d.qty_accepted}`,
              to: `/app/production/job-work/${detail.id}/deliveries/${d.id}/print`,
            })),
          },
        ]}
      />

      <div className="flex flex-wrap gap-2 border-b border-gray-200 pb-2">
        {tabs.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setTab(t.id)}
            className={`rounded-lg px-3 py-1.5 text-sm ${tab === t.id ? "bg-brand-primary text-white" : "bg-gray-100 text-gray-700"}`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === "contract" ? (
        <div className="space-y-4">
          {editableStatuses ? (
            <>
              <JobWorkCreateForm
                mode="edit"
                form={form}
                onChange={updateForm}
                me={me}
                hideCustomer
                accountsLocked={Boolean(detail.has_active_bills)}
              />
              <div className={mobilePageStickyActionsClass}>
                <button
                  type="button"
                  disabled={saving || !dirty}
                  onClick={() => void saveContractEdits()}
                  className="rounded-lg bg-brand-primary px-4 py-2 text-sm font-medium text-white disabled:opacity-60"
                >
                  {saving ? "Saving…" : "Save contract"}
                </button>
              </div>
            </>
          ) : (
            <div className="rounded-xl border border-gray-200 bg-white p-4 text-sm">
              <p>
                Processes: {[detail.do_cutting && "Cutting", detail.do_sewing && "Sewing", detail.do_finishing && "Finishing"]
                  .filter(Boolean)
                  .join(", ") || "—"}
              </p>
              <p className="mt-1">
                Ordered {detail.qty_ordered_total} · Produced {detail.qty_produced_total} · Accepted delivered{" "}
                {detail.qty_delivered_accepted} · Billable {detail.billable_qty}
              </p>
              <p className="mt-1">
                Billed {formatMoney(detail.amount_billed)} · Received {formatMoney(detail.amount_received)} {detail.currency}
              </p>
              {detail.payment_terms ? <p className="mt-1">Payment: {detail.payment_terms}</p> : null}
              {detail.notes ? <p className="mt-2 text-gray-600">{detail.notes}</p> : null}
              {detail.terms_and_conditions?.length ? (
                <ol className="mt-3 list-decimal space-y-1 pl-5 text-gray-700">
                  {detail.terms_and_conditions.map((t, i) => (
                    <li key={i}>{t}</li>
                  ))}
                </ol>
              ) : null}
            </div>
          )}
          {closeReport && !closeReport.can_close ? (
            <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-amber-900">
              <p className="font-medium">Cannot close yet</p>
              <ul className="mt-1 list-disc pl-5">
                {closeReport.blockers.map((b) => (
                  <li key={b}>{b}</li>
                ))}
              </ul>
            </div>
          ) : null}
          {closeReport?.warnings?.length ? (
            <ul className="list-disc pl-5 text-amber-800">
              {closeReport.warnings.map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}

      {tab === "materials" ? (
        <JobWorkMaterialsPanel
          detail={detail}
          matLineId={matLineId}
          matQty={matQty}
          saving={saving}
          onMatLineId={setMatLineId}
          onMatQty={setMatQty}
          onAction={run}
          onDetailRefresh={load}
        />
      ) : null}

      {tab === "production" ? (
        <JobWorkDeliverablesPanel
          mode="production"
          detail={detail}
          deliveries={deliveries}
          prodQty={prodQty}
          delQty={delQty}
          rejQty={rejQty}
          saving={saving}
          onProdQty={(id, qty) => setProdQty((p) => ({ ...p, [id]: qty }))}
          onDelQty={(id, qty) => setDelQty((p) => ({ ...p, [id]: qty }))}
          onRejQty={(id, qty) => setRejQty((p) => ({ ...p, [id]: qty }))}
          onAction={run}
        />
      ) : null}

      {tab === "delivery" ? (
        <JobWorkDeliverablesPanel
          mode="delivery"
          detail={detail}
          deliveries={deliveries}
          prodQty={prodQty}
          delQty={delQty}
          rejQty={rejQty}
          saving={saving}
          onProdQty={(id, qty) => setProdQty((p) => ({ ...p, [id]: qty }))}
          onDelQty={(id, qty) => setDelQty((p) => ({ ...p, [id]: qty }))}
          onRejQty={(id, qty) => setRejQty((p) => ({ ...p, [id]: qty }))}
          onAction={run}
        />
      ) : null}

      {tab === "billing" ? (
        <JobWorkBillingPanel
          detail={detail}
          bills={bills}
          receipts={receipts}
          receiptBillId={receiptBillId}
          receiptAmount={receiptAmount}
          cashAccountId={cashAccountId}
          saving={saving}
          onReceiptBillId={setReceiptBillId}
          onReceiptAmount={setReceiptAmount}
          onCashAccountId={setCashAccountId}
          onAction={run}
        />
      ) : null}
    </div>
  );
}

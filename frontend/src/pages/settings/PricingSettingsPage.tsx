import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, type SettingsPricingResponse } from "@/api/client";
import { downloadSettingsInvoicePdf, listSettingsInvoices, type SettingsInvoiceRow } from "@/api/freemium";
import { openOrSaveBlob } from "@/lib/fileSave";
import { logApiError } from "@/utils/logApiError";

export function PricingSettingsPage() {
  const [params] = useSearchParams();
  const upgradeHint = params.get("upgrade") || "";

  const [data, setData] = useState<SettingsPricingResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [selectedPlan, setSelectedPlan] = useState(upgradeHint);
  const [reference, setReference] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [message, setMessage] = useState("");
  const [downgradePreview, setDowngradePreview] = useState<Record<string, unknown> | null>(null);
  const [retainIds, setRetainIds] = useState<number[]>([]);
  const [billingCycle, setBillingCycle] = useState<"monthly" | "yearly">("monthly");
  const [invoices, setInvoices] = useState<SettingsInvoiceRow[]>([]);
  const [invoicesNote, setInvoicesNote] = useState("");
  const [openActionsId, setOpenActionsId] = useState<number | null>(null);

  const reload = () => {
    setLoading(true);
    api
      .getSettingsPricing()
      .then((res) => {
        setData(res);
        if (!selectedPlan && res.available_upgrades?.length) {
          setSelectedPlan(res.available_upgrades[0]?.code ?? "");
        }
      })
      .catch((e) => setError(e instanceof Error ? e.message : "Failed to load pricing"))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    listSettingsInvoices()
      .then(setInvoices)
      .catch((e) => {
        logApiError("settings invoices", e);
        setInvoicesNote("Invoices are not available yet.");
      });
    reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const seatPct = useMemo(() => {
    if (!data?.max_seats || data.max_seats <= 0) return 0;
    return Math.min(100, Math.round(((data.used_seats ?? 0) / data.max_seats) * 100));
  }, [data]);

  async function submitPayment() {
    if (!selectedPlan || !reference.trim()) {
      setMessage("Choose a plan and enter your bank/wire reference.");
      return;
    }
    setSubmitting(true);
    setMessage("");
    try {
      const res = await api.createBillingPaymentRequest({
        plan_code: selectedPlan,
        reference: reference.trim(),
        billing_cycle: billingCycle,
        request_id: `pay_${Date.now()}`,
      });
      setMessage(`Payment request #${res.payment_id} submitted (${res.currency} ${res.amount}). Waiting for verification.`);
      setReference("");
      reload();
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "Could not submit payment request");
    } finally {
      setSubmitting(false);
    }
  }

  async function downloadInvoice(inv: SettingsInvoiceRow) {
    setOpenActionsId(null);
    setMessage("");
    try {
      const blob = await downloadSettingsInvoicePdf(inv.id);
      await openOrSaveBlob(blob, `invoice-${inv.invoice_number || inv.id}.pdf`);
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "Could not download the invoice PDF");
    }
  }

  async function runDowngradePreview(planCode: string) {
    setMessage("");
    try {
      const preview = await api.previewBillingDowngrade(planCode);
      setDowngradePreview(preview);
      const must = (preview.must_retain_user_ids as number[] | undefined) || [];
      setRetainIds(must);
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "Downgrade preview failed");
    }
  }

  async function confirmDowngrade() {
    if (!downgradePreview) return;
    const planCode = String(downgradePreview.target_plan_code || "");
    setSubmitting(true);
    try {
      await api.applyBillingDowngrade({ plan_code: planCode, retain_user_ids: retainIds });
      setDowngradePreview(null);
      setMessage("Plan downgraded. Non-retained users were signed out.");
      reload();
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "Downgrade failed");
    } finally {
      setSubmitting(false);
    }
  }

  if (loading) return <p>Loading subscription...</p>;
  if (error) {
    return (
      <div className="rounded-lg bg-status-danger-subtle border border-status-danger/20 px-4 py-3 text-sm text-status-danger-foreground">
        {error}
      </div>
    );
  }

  const upgrades = data?.available_upgrades || [];
  const pending = data?.pending_payment_requests || [];

  return (
    <div className="space-y-6 max-w-3xl">
      <div>
        <h2 className="text-xl font-bold text-text-primary">Subscription &amp; Billing</h2>
        <p className="text-sm text-text-muted">Current plan, seats, and upgrade / downgrade for this company.</p>
      </div>

      {data && (
        <div className="rounded-xl border border-border bg-surface-raised p-6 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <p className="text-lg font-semibold text-text-primary">{data.display_name}</p>
              <p className="text-xs text-text-muted">
                Code: {data.plan}
                {data.subscription_status ? ` · ${data.subscription_status}` : ""}
                {data.billing_currency ? ` · ${data.billing_currency}` : ""}
              </p>
            </div>
            {data.max_seats != null && (
              <span className="text-sm text-text-muted">
                Seats {data.used_seats ?? 0} / {data.max_seats}
              </span>
            )}
          </div>

          {data.max_seats != null && data.max_seats > 0 && (
            <div>
              <div className="h-2 rounded-full bg-surface-subtle overflow-hidden">
                <div className="h-full bg-primary transition-all" style={{ width: `${seatPct}%` }} />
              </div>
              <p className="mt-1 text-xs text-text-muted">
                {data.active_users ?? 0} active users
                {data.pending_invitations ? ` · ${data.pending_invitations} pending invites` : ""}
              </p>
            </div>
          )}

          <ul className="space-y-1.5 text-sm text-text-secondary">
            {data.features.map((f, i) => (
              <li key={i} className="flex items-center gap-2">
                <span className="text-status-success-foreground">✓</span> {f}
              </li>
            ))}
          </ul>
        </div>
      )}

      {upgrades.length > 0 && (
        <div className="rounded-xl border border-border bg-surface-raised p-6 space-y-4">
          <h3 className="font-semibold text-text-primary">Upgrade</h3>
          <p className="text-sm text-text-muted">
            Pay by bank/wire using the instructions below, then submit your payment reference. Your plan
            upgrades only after Super Admin verifies the payment.
          </p>
          {data?.payment_instructions && (
            <pre className="whitespace-pre-wrap text-sm rounded-lg bg-surface-subtle border border-border p-3 text-text-secondary">
              {data.payment_instructions}
            </pre>
          )}
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="text-sm space-y-1">
              <span className="text-text-secondary">Plan</span>
              <select
                className="w-full rounded-lg border border-border bg-surface px-3 py-2"
                value={selectedPlan}
                onChange={(e) => setSelectedPlan(e.target.value)}
              >
                {upgrades.map((u) => (
                  <option key={u.code} value={u.code}>
                    {u.display_name}
                    {u.price_monthly_bdt ? ` · ৳${u.price_monthly_bdt}/mo` : ""}
                    {u.price_monthly_usd ? ` · $${u.price_monthly_usd}/mo` : ""}
                  </option>
                ))}
              </select>
            </label>
            <label className="text-sm space-y-1">
              <span className="text-text-secondary">Billing cycle</span>
              <select
                className="w-full rounded-lg border border-border bg-surface px-3 py-2"
                value={billingCycle}
                onChange={(e) => setBillingCycle(e.target.value as "monthly" | "yearly")}
              >
                <option value="monthly">Monthly</option>
                <option value="yearly">Yearly</option>
              </select>
            </label>
            <label className="text-sm space-y-1">
              <span className="text-text-secondary">Payment reference</span>
              <input
                className="w-full rounded-lg border border-border bg-surface px-3 py-2"
                value={reference}
                onChange={(e) => setReference(e.target.value)}
                placeholder="Bank / wire reference"
              />
            </label>
          </div>
          <button
            type="button"
            disabled={submitting}
            onClick={submitPayment}
            className="rounded-lg bg-primary px-4 py-2 text-sm font-medium text-white hover:bg-primary/90 disabled:opacity-60"
          >
            {submitting ? "Submitting..." : "Submit payment reference"}
          </button>
        </div>
      )}

      {pending.length > 0 && (
        <div className="rounded-xl border border-border bg-surface-raised p-6">
          <h3 className="font-semibold text-text-primary mb-3">Pending payment requests</h3>
          <ul className="space-y-2 text-sm">
            {pending.map((p) => (
              <li key={p.id} className="flex justify-between gap-2 border-b border-border-subtle pb-2">
                <span>
                  #{p.id} · {p.reference || "—"} · {p.amount}
                </span>
                <span className="text-text-muted">{p.status}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="rounded-xl border border-border bg-surface-raised p-6 space-y-3">
        <h3 className="font-semibold text-text-primary">Invoices</h3>
        {invoices.length === 0 ? (
          <p className="text-sm text-text-muted">{invoicesNote || "No invoices yet."}</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full text-sm">
              <thead className="text-left text-text-muted">
                <tr>
                  <th className="py-2 pr-4">Invoice</th>
                  <th className="py-2 pr-4">Status</th>
                  <th className="py-2 pr-4">Amount</th>
                  <th className="py-2 text-right">Actions</th>
                </tr>
              </thead>
              <tbody>
                {invoices.map((inv) => (
                  <tr key={inv.id} className="border-t border-border-subtle">
                    <td className="py-2 pr-4">{inv.invoice_number || `#${inv.id}`}</td>
                    <td className="py-2 pr-4">{inv.status}</td>
                    <td className="py-2 pr-4">
                      {inv.currency ?? ""} {inv.amount ?? "-"}
                    </td>
                    <td className="py-2 text-right">
                      <div className="relative inline-block text-left">
                        <button
                          type="button"
                          className="rounded-lg border border-gray-300 px-2.5 py-1 text-xs text-gray-700 hover:bg-gray-50"
                          aria-haspopup="menu"
                          aria-expanded={openActionsId === inv.id}
                          onClick={() => setOpenActionsId(openActionsId === inv.id ? null : inv.id)}
                        >
                          Actions
                        </button>
                        {openActionsId === inv.id && (
                          <div
                            role="menu"
                            className="absolute right-0 z-10 mt-1 w-36 rounded-lg border border-gray-200 bg-white p-1 shadow-lg"
                          >
                            <button
                              type="button"
                              role="menuitem"
                              className="block w-full rounded-md px-2 py-1.5 text-left text-xs text-gray-700 hover:bg-gray-50"
                              onClick={() => void downloadInvoice(inv)}
                            >
                              Download PDF
                            </button>
                          </div>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {data?.plan && data.plan !== "p7_free" && (
        <div className="rounded-xl border border-border bg-surface-raised p-6 space-y-3">
          <h3 className="font-semibold text-text-primary">Downgrade to Free</h3>
          <p className="text-sm text-text-muted">
            Preview seat and feature changes before applying. Business records are kept.
          </p>
          <button
            type="button"
            className="rounded-lg border border-border px-4 py-2 text-sm hover:bg-surface-subtle"
            onClick={() => runDowngradePreview("p7_free")}
          >
            Preview Free downgrade
          </button>
        </div>
      )}

      {downgradePreview && (
        <div className="rounded-xl border border-status-warning/30 bg-status-warning-subtle p-6 space-y-3">
          <h3 className="font-semibold text-text-primary">Downgrade preview</h3>
          <p className="text-sm">
            Target: {String(downgradePreview.target_plan_name)} · max seats{" "}
            {String(downgradePreview.target_max_users)} · over limit{" "}
            {String(downgradePreview.seats_over_limit)}
          </p>
          <p className="text-xs text-text-muted">
            Features turning off: {((downgradePreview.flags_turning_off as string[]) || []).join(", ") || "none"}
          </p>
          <div className="space-y-1 max-h-48 overflow-auto text-sm">
            {((downgradePreview.active_users as Array<{ id: number; email: string; is_tenant_super_admin?: boolean }>) || []).map(
              (u) => {
                const checked = retainIds.includes(u.id);
                const locked = Boolean(u.is_tenant_super_admin);
                return (
                  <label key={u.id} className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={checked}
                      disabled={locked}
                      onChange={(e) => {
                        setRetainIds((prev) =>
                          e.target.checked ? [...prev, u.id] : prev.filter((id) => id !== u.id),
                        );
                      }}
                    />
                    <span>
                      {u.email}
                      {locked ? " (must keep)" : ""}
                    </span>
                  </label>
                );
              },
            )}
          </div>
          <div className="flex gap-2">
            <button
              type="button"
              disabled={submitting}
              onClick={confirmDowngrade}
              className="rounded-lg bg-status-danger px-4 py-2 text-sm font-medium text-white disabled:opacity-60"
            >
              Confirm downgrade
            </button>
            <button
              type="button"
              onClick={() => setDowngradePreview(null)}
              className="rounded-lg border border-border px-4 py-2 text-sm"
            >
              Cancel
            </button>
          </div>
        </div>
      )}

      {message && <p className="text-sm text-text-secondary">{message}</p>}
    </div>
  );
}

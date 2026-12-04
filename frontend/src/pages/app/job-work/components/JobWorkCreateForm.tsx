import { useEffect, useMemo, useState } from "react";
import { api } from "@/api/client";
import type { MeResponse } from "@/api/models";
import { RemoteSearchSelect } from "@/components/app/RemoteSearchSelect";
import { LocalSearchSelect } from "@/components/app/LocalSearchSelect";
import { CustomerQuickCreateModal } from "@/components/quick-create/CustomerQuickCreateModal";
import { isMenuPermissionAllowed } from "@/components/shell/sidebarNavUtils";
import { useAuth } from "@/context/AuthContext";
import { logApiError } from "@/utils/logApiError";
import { JobWorkAccountsSection } from "./JobWorkAccountsSection";
import { JobWorkDeliverablesEditor } from "./JobWorkDeliverablesEditor";
import { JobWorkMaterialsEditor } from "./JobWorkMaterialsEditor";
import { JobWorkTermsSection } from "./JobWorkTermsSection";
import type { JobWorkFormState } from "./jobWorkFormState";
import { fetchJobWorkCustomerPage, hydrateJobWorkCustomer } from "./jobWorkLookups";

const CTL = "w-full rounded-lg border border-gray-300 px-3 py-2 text-sm";
const requiredBorder = "border-amber-400 bg-amber-50";

type Props = {
  mode: "create" | "edit";
  form: JobWorkFormState;
  onChange: (next: JobWorkFormState) => void;
  me?: MeResponse | null;
  disabled?: boolean;
  accountsLocked?: boolean;
  hideCustomer?: boolean;
};

export function JobWorkCreateForm({
  mode,
  form,
  onChange,
  me: meProp,
  disabled,
  accountsLocked,
  hideCustomer,
}: Props) {
  const { me: authMe, hasPermission } = useAuth();
  const me = meProp ?? authMe;
  const flags = me?.feature_flags ?? {};
  const authorityOn = me?.authority_classes_enabled === true;
  const canMerch = isMenuPermissionAllowed("merch.access", flags, hasPermission, authorityOn);
  const tradeEnabled = flags.trade_enabled !== false;
  const showCommercialLinks = canMerch && tradeEnabled;
  const materialInboundV2 = flags.material_inbound_v2 === true || flags.material_inbound_v2 === "true";

  const [customerCreateOpen, setCustomerCreateOpen] = useState(false);
  const [customerCreateName, setCustomerCreateName] = useState("");
  const [mscOptions, setMscOptions] = useState<Array<{ value: number; label: string }>>([]);
  const [piOptions, setPiOptions] = useState<Array<{ value: number; label: string }>>([]);

  useEffect(() => {
    if (!showCommercialLinks) return;
    void api
      .listMasterContracts()
      .then((rows) =>
        setMscOptions(
          (rows || []).map((r) => ({
            value: r.id,
            label: `${r.reference || r.id}${r.buyer_name ? ` · ${r.buyer_name}` : ""}`,
          })),
        ),
      )
      .catch((e) => logApiError("JobWorkCreateForm.msc", e));
    void api
      .listProformaInvoices()
      .then((rows) =>
        setPiOptions(
          (rows || []).map((r) => ({
            value: r.id,
            label: `${r.invoice_number || r.reference || r.id}`,
          })),
        ),
      )
      .catch((e) => logApiError("JobWorkCreateForm.pi", e));
  }, [showCommercialLinks]);

  const patch = (partial: Partial<JobWorkFormState>) => onChange({ ...form, ...partial });

  const processOk = form.doCutting || form.doSewing || form.doFinishing;

  const customerNote = useMemo(() => {
    if (canMerch) return null;
    return "You can search customers here. Creating a new customer needs Merchandising access.";
  }, [canMerch]);

  return (
    <div className="space-y-4">
      <section className="grid gap-4 rounded-xl border border-gray-200 bg-white p-4 md:grid-cols-2">
        <h3 className="text-sm font-semibold text-gray-900 md:col-span-2">Principal company &amp; buyer</h3>
        {!hideCustomer ? (
          <label className="text-sm md:col-span-2">
            Customer (principal factory) *
            <div className="mt-1">
              <RemoteSearchSelect
                value={form.customerId || null}
                onChange={(v) => patch({ customerId: Number(v || 0) })}
                fetchPage={fetchJobWorkCustomerPage}
                hydrateById={hydrateJobWorkCustomer}
                placeholder="Search customer"
                menuPortal
                disabled={disabled || mode === "edit"}
                className={!form.customerId ? requiredBorder : undefined}
                onCreateNew={
                  canMerch && !disabled && mode === "create"
                    ? (typed) => {
                        setCustomerCreateName(typed);
                        setCustomerCreateOpen(true);
                      }
                    : undefined
                }
                createLabel="customer"
              />
            </div>
            {customerNote ? <p className="mt-1 text-xs text-gray-500">{customerNote}</p> : null}
          </label>
        ) : null}
        <label className="text-sm">
          Final buyer (optional{materialInboundV2 ? " — required when Material Inbound v2 is on" : ""})
          <div className="mt-1">
            <RemoteSearchSelect
              value={form.finalCustomerId}
              onChange={(v) => patch({ finalCustomerId: v ? Number(v) : null })}
              fetchPage={fetchJobWorkCustomerPage}
              hydrateById={hydrateJobWorkCustomer}
              placeholder="Search final buyer"
              menuPortal
              disabled={disabled}
              allowClear
            />
          </div>
        </label>
        <label className="text-sm">
          Final buyer name (if not in master)
          <input
            className={`mt-1 ${CTL}`}
            disabled={disabled}
            value={form.finalCustomerName}
            onChange={(e) => patch({ finalCustomerName: e.target.value })}
          />
        </label>
      </section>

      <section className="grid gap-4 rounded-xl border border-gray-200 bg-white p-4 md:grid-cols-2">
        <h3 className="text-sm font-semibold text-gray-900 md:col-span-2">Commercial &amp; dates</h3>
        <label className="text-sm">
          CM rate *
          <input
            className={`mt-1 ${CTL} ${!form.cmRate ? requiredBorder : ""}`}
            disabled={disabled}
            value={form.cmRate}
            onChange={(e) => patch({ cmRate: e.target.value })}
          />
        </label>
        <label className="text-sm">
          Currency
          <input
            className={`mt-1 ${CTL}`}
            disabled={disabled}
            value={form.currency}
            maxLength={3}
            onChange={(e) => patch({ currency: e.target.value.toUpperCase() })}
          />
        </label>
        <label className="text-sm">
          Exchange rate (if not base)
          <input className={`mt-1 ${CTL}`} disabled={disabled} value={form.fx} onChange={(e) => patch({ fx: e.target.value })} />
        </label>
        <label className="text-sm">
          VAT % (optional)
          <input
            className={`mt-1 ${CTL}`}
            disabled={disabled}
            value={form.vatPct}
            onChange={(e) => patch({ vatPct: e.target.value })}
            placeholder="0"
          />
        </label>
        <label className="text-sm">
          Contract date
          <input
            type="date"
            className={`mt-1 ${CTL}`}
            disabled={disabled}
            value={form.contractDate}
            onChange={(e) => patch({ contractDate: e.target.value })}
          />
        </label>
        <label className="text-sm">
          Due / delivery date
          <input
            type="date"
            className={`mt-1 ${CTL}`}
            disabled={disabled}
            value={form.dueDate}
            onChange={(e) => patch({ dueDate: e.target.value })}
          />
        </label>
        <label className="text-sm md:col-span-2">
          Principal UD / bond ref
          <input
            className={`mt-1 ${CTL}`}
            disabled={disabled}
            value={form.principalUdRef}
            onChange={(e) => patch({ principalUdRef: e.target.value })}
            maxLength={128}
          />
        </label>
        {showCommercialLinks ? (
          <details className="md:col-span-2 rounded-lg border border-gray-100 bg-gray-50 p-3">
            <summary className="cursor-pointer text-sm font-medium text-gray-800">MSC / PI links (optional)</summary>
            <div className="mt-3 grid gap-3 md:grid-cols-2">
              <label className="text-sm">
                Master sales contract / Export LC
                <div className="mt-1">
                  <LocalSearchSelect
                    value={form.masterContractId}
                    onChange={(v) => patch({ masterContractId: v ? Number(v) : null })}
                    options={mscOptions}
                    placeholder="Search MSC"
                    menuPortal
                    disabled={disabled}
                    allowClear
                  />
                </div>
              </label>
              <label className="text-sm">
                Proforma invoice
                <div className="mt-1">
                  <LocalSearchSelect
                    value={form.proformaInvoiceId}
                    onChange={(v) => patch({ proformaInvoiceId: v ? Number(v) : null })}
                    options={piOptions}
                    placeholder="Search PI"
                    menuPortal
                    disabled={disabled}
                    allowClear
                  />
                </div>
              </label>
            </div>
          </details>
        ) : null}
      </section>

      <section className="rounded-xl border border-gray-200 bg-white p-4">
        <h3 className="mb-2 text-sm font-semibold text-gray-900">Processes *</h3>
        <div className="flex flex-wrap gap-4 text-sm">
          <label className="inline-flex items-center gap-2">
            <input
              type="checkbox"
              disabled={disabled}
              checked={form.doCutting}
              onChange={(e) => patch({ doCutting: e.target.checked })}
            />
            Cutting
          </label>
          <label className="inline-flex items-center gap-2">
            <input
              type="checkbox"
              disabled={disabled}
              checked={form.doSewing}
              onChange={(e) => patch({ doSewing: e.target.checked })}
            />
            Sewing
          </label>
          <label className="inline-flex items-center gap-2">
            <input
              type="checkbox"
              disabled={disabled}
              checked={form.doFinishing}
              onChange={(e) => patch({ doFinishing: e.target.checked })}
            />
            Finishing
          </label>
        </div>
        {!processOk ? <p className="mt-2 text-xs text-amber-700">Select at least one process.</p> : null}
      </section>

      <JobWorkDeliverablesEditor
        rows={form.deliverables}
        onChange={(deliverables) => patch({ deliverables })}
        requireStyle={materialInboundV2}
        disabled={disabled}
      />

      <JobWorkMaterialsEditor
        rows={form.materials}
        onChange={(materials) => patch({ materials })}
        disabled={disabled}
      />

      <JobWorkTermsSection
        clauses={form.terms}
        onChange={(terms) => patch({ terms })}
        paymentTerms={form.paymentTerms}
        onPaymentTermsChange={(paymentTerms) => patch({ paymentTerms })}
        disabled={disabled}
      />

      <JobWorkAccountsSection
        me={me}
        customerId={form.customerId}
        ourSignatoryName={form.ourSignatoryName}
        ourSignatoryDesignation={form.ourSignatoryDesignation}
        principalSignatoryName={form.principalSignatoryName}
        principalSignatoryDesignation={form.principalSignatoryDesignation}
        contractSignedDate={form.contractSignedDate}
        costCenterId={form.costCenterId}
        arAccountId={form.arAccountId}
        revenueAccountId={form.revenueAccountId}
        locationLabel={form.locationLabel}
        notes={form.notes}
        disabled={disabled}
        accountsLocked={accountsLocked}
        onChange={(p) =>
          patch({
            ourSignatoryName: p.ourSignatoryName ?? form.ourSignatoryName,
            ourSignatoryDesignation: p.ourSignatoryDesignation ?? form.ourSignatoryDesignation,
            principalSignatoryName: p.principalSignatoryName ?? form.principalSignatoryName,
            principalSignatoryDesignation: p.principalSignatoryDesignation ?? form.principalSignatoryDesignation,
            contractSignedDate: p.contractSignedDate ?? form.contractSignedDate,
            costCenterId: p.costCenterId !== undefined ? p.costCenterId : form.costCenterId,
            arAccountId: p.arAccountId !== undefined ? p.arAccountId : form.arAccountId,
            revenueAccountId: p.revenueAccountId !== undefined ? p.revenueAccountId : form.revenueAccountId,
            locationLabel: p.locationLabel ?? form.locationLabel,
            notes: p.notes ?? form.notes,
          })
        }
      />

      <CustomerQuickCreateModal
        open={customerCreateOpen}
        initialName={customerCreateName}
        defaultCurrency={form.currency}
        onClose={() => setCustomerCreateOpen(false)}
        onCreated={(c) => patch({ customerId: c.id })}
      />
    </div>
  );
}

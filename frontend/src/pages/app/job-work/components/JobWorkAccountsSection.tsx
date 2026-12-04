import { useMemo } from "react";
import { RemoteSearchSelect } from "@/components/app/RemoteSearchSelect";
import { canBillJobWork } from "@/api/jobWork";
import type { MeResponse } from "@/api/models";
import {
  fetchJobWorkCostCenterPage,
  hydrateJobWorkCostCenter,
  makeAccountHydrator,
  makeAccountPageFetcher,
} from "./jobWorkLookups";

const CTL = "w-full rounded-lg border border-gray-300 px-3 py-2 text-sm";

type Props = {
  me: MeResponse | null | undefined;
  customerId: number;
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
  onChange: (patch: {
    ourSignatoryName?: string;
    ourSignatoryDesignation?: string;
    principalSignatoryName?: string;
    principalSignatoryDesignation?: string;
    contractSignedDate?: string;
    costCenterId?: number | null;
    arAccountId?: number | null;
    revenueAccountId?: number | null;
    locationLabel?: string;
    notes?: string;
  }) => void;
  disabled?: boolean;
  accountsLocked?: boolean;
};

export function JobWorkAccountsSection({
  me,
  customerId,
  ourSignatoryName,
  ourSignatoryDesignation,
  principalSignatoryName,
  principalSignatoryDesignation,
  contractSignedDate,
  costCenterId,
  arAccountId,
  revenueAccountId,
  locationLabel,
  notes,
  onChange,
  disabled,
  accountsLocked,
}: Props) {
  const canBill = canBillJobWork(me);
  const accountsEditable = canBill && !disabled && !accountsLocked;

  const fetchAr = useMemo(() => makeAccountPageFetcher("receivable", customerId || null), [customerId]);
  const hydrateAr = useMemo(() => makeAccountHydrator("receivable", customerId || null), [customerId]);
  const fetchRev = useMemo(() => makeAccountPageFetcher("revenue"), []);
  const hydrateRev = useMemo(() => makeAccountHydrator("revenue"), []);

  return (
    <div className="space-y-4 rounded-xl border border-gray-200 bg-white p-4">
      <h3 className="text-sm font-semibold text-gray-900">Authorized signatories</h3>
      <div className="grid gap-3 md:grid-cols-2">
        <label className="text-sm">
          Our factory — name
          <input
            className={`mt-1 ${CTL}`}
            disabled={disabled}
            value={ourSignatoryName}
            onChange={(e) => onChange({ ourSignatoryName: e.target.value })}
          />
        </label>
        <label className="text-sm">
          Our factory — designation
          <input
            className={`mt-1 ${CTL}`}
            disabled={disabled}
            value={ourSignatoryDesignation}
            onChange={(e) => onChange({ ourSignatoryDesignation: e.target.value })}
          />
        </label>
        <label className="text-sm">
          Principal company — name
          <input
            className={`mt-1 ${CTL}`}
            disabled={disabled}
            value={principalSignatoryName}
            onChange={(e) => onChange({ principalSignatoryName: e.target.value })}
          />
        </label>
        <label className="text-sm">
          Principal company — designation
          <input
            className={`mt-1 ${CTL}`}
            disabled={disabled}
            value={principalSignatoryDesignation}
            onChange={(e) => onChange({ principalSignatoryDesignation: e.target.value })}
          />
        </label>
        <label className="text-sm">
          Contract signed date
          <input
            type="date"
            className={`mt-1 ${CTL}`}
            disabled={disabled}
            value={contractSignedDate}
            onChange={(e) => onChange({ contractSignedDate: e.target.value })}
          />
        </label>
      </div>

      <details className="rounded-lg border border-gray-100 bg-gray-50 p-3" open={canBill}>
        <summary className="cursor-pointer text-sm font-semibold text-gray-900">Accounts tagging</summary>
        {!canBill ? (
          <p className="mt-2 text-xs text-amber-800">
            Only admin / manager or users with <code>job_work.bill</code> can set Cost Center, AR and Revenue ledgers.
            Defaults (Trade Receivable / Service Revenue) are used until tagged.
          </p>
        ) : null}
        {accountsLocked ? (
          <p className="mt-2 text-xs text-amber-800">Locked after the first CM bill is posted.</p>
        ) : null}
        <div className="mt-3 grid gap-3 md:grid-cols-2">
          <label className="text-sm md:col-span-2">
            Cost center
            <div className="mt-1">
              <RemoteSearchSelect
                value={costCenterId}
                onChange={(v) => onChange({ costCenterId: v ? Number(v) : null })}
                fetchPage={fetchJobWorkCostCenterPage}
                hydrateById={hydrateJobWorkCostCenter}
                placeholder="Search cost center"
                menuPortal
                disabled={!accountsEditable}
                allowClear
              />
            </div>
          </label>
          <label className="text-sm">
            AR ledger override
            <div className="mt-1">
              <RemoteSearchSelect
                value={arAccountId}
                onChange={(v) => onChange({ arAccountId: v ? Number(v) : null })}
                fetchPage={fetchAr}
                hydrateById={hydrateAr}
                placeholder="Trade receivable (default)"
                menuPortal
                disabled={!accountsEditable || !customerId}
                allowClear
              />
            </div>
          </label>
          <label className="text-sm">
            CM revenue ledger override
            <div className="mt-1">
              <RemoteSearchSelect
                value={revenueAccountId}
                onChange={(v) => onChange({ revenueAccountId: v ? Number(v) : null })}
                fetchPage={fetchRev}
                hydrateById={hydrateRev}
                placeholder="Service revenue (default)"
                menuPortal
                disabled={!accountsEditable}
                allowClear
              />
            </div>
          </label>
        </div>
      </details>

      <label className="block text-sm">
        Location / floor
        <input
          className={`mt-1 ${CTL}`}
          disabled={disabled}
          value={locationLabel}
          onChange={(e) => onChange({ locationLabel: e.target.value })}
          placeholder="Floor / line"
        />
      </label>
      <label className="block text-sm">
        Notes
        <textarea
          className={`mt-1 ${CTL}`}
          rows={2}
          disabled={disabled}
          value={notes}
          onChange={(e) => onChange({ notes: e.target.value })}
        />
      </label>
    </div>
  );
}

import { FinanceArApDueSourceField } from "../../../../components/finance/settings/FinanceArApDueSourceField";
import type { FlagMap } from "../configTypes";
import { GenericFlagSection, type SectionProps } from "./GenericFlagSection";

const MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

type Props = SectionProps & {
  /** Update one or more non-switch values (financial year, VAT BIN, budget mode, AR/AP source). */
  onPatch: (patch: (prev: FlagMap) => FlagMap) => void;
};

/** Finance core: financial year, VAT BIN, budget mode, AR/AP due source + the catalog switches. */
export function FinanceCoreSection({ onPatch, ...rest }: Props) {
  const { flags } = rest;
  const set = (key: string, value: boolean | string | number | null) => onPatch((prev) => ({ ...prev, [key]: value }));
  const budgetMode = typeof flags.budget_enforcement_mode === "string" ? flags.budget_enforcement_mode : "off";

  return (
    <div className="space-y-3">
      <div className="space-y-3 rounded-lg border border-border bg-surface-subtle p-3">
        <label className="flex flex-col gap-1.5 text-sm text-text-secondary">
          <span className="font-medium text-text-primary">Financial year starts in</span>
          <select
            className="max-w-xs rounded-lg border border-border-strong bg-surface px-3 py-2 text-sm text-text-primary"
            value={Number(flags.fiscal_year_start_month) || 1}
            onChange={(e) => set("fiscal_year_start_month", Number(e.target.value))}
          >
            {MONTHS.map((m, i) => (
              <option key={m} value={i + 1}>
                {m}
                {i === 6 ? " (Bangladesh July–June)" : i === 0 ? " (calendar year)" : ""}
              </option>
            ))}
          </select>
          <span className="text-xs text-text-muted">
            Trial Balance and Financial Statements show income &amp; expense for this financial year, with earlier years carried
            forward automatically — no year-end closing entry needed. New voucher numbers use this year (e.g. VCH-2026-… from 1 July
            2026). Change it at a year boundary, not in the middle of a year.
          </span>
        </label>
        <label className="flex flex-col gap-1.5 text-sm text-text-secondary">
          <span className="font-medium text-text-primary">VAT BIN (Business Identification Number)</span>
          <input
            className="max-w-xs rounded-lg border border-border-strong bg-surface px-3 py-2 text-sm text-text-primary"
            placeholder="13 digits, e.g. 000123456-0101"
            value={typeof flags.vat_bin === "string" ? flags.vat_bin : ""}
            onChange={(e) => set("vat_bin", e.target.value || null)}
          />
          <span className="text-xs text-text-muted">
            Printed on Mushak 6.3 tax invoices and the 9.1 return summary (Bond &amp; VAT registers).
          </span>
        </label>
        <label className="flex flex-col gap-1.5 text-sm text-text-secondary">
          <span className="font-medium text-text-primary">Budget enforcement mode</span>
          <select
            className="rounded-lg border border-border-strong bg-surface px-3 py-2 text-sm text-text-primary"
            value={budgetMode}
            onChange={(e) => set("budget_enforcement_mode", e.target.value)}
          >
            <option value="off">Off — no checks on voucher post</option>
            <option value="warn">Warn — allow post, show budget warnings</option>
            <option value="block">Block — refuse over-budget posts (override with permission)</option>
          </select>
          <span className="text-xs text-text-muted">
            Applies when posting vouchers that have cost-center lines and a FINAL budget for that month. Override requires{" "}
            <code className="text-[11px]">finance.budget_override</code>.
          </span>
        </label>
        <FinanceArApDueSourceField
          value={typeof flags.finance_ar_ap_due_source === "string" ? flags.finance_ar_ap_due_source : undefined}
          onChange={(next) =>
            onPatch((prev) => {
              const copy = { ...prev };
              if (next === undefined) delete copy.finance_ar_ap_due_source;
              else copy.finance_ar_ap_due_source = next;
              return copy;
            })
          }
        />
      </div>
      <GenericFlagSection section="finance-core" {...rest} />
    </div>
  );
}

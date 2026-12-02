import { Lock } from "lucide-react";

type SnapshotLine = {
  line_id?: number | null;
  account_id?: number | null;
  account_number?: string | null;
  account_name?: string | null;
  group_name?: string | null;
  cost_center_label?: string | null;
  entry_type?: string | null;
  amount?: string | number | null;
  currency?: string | null;
  base_amount?: string | number | null;
  notes?: string | null;
};

type PostedSnapshotPanelProps = {
  snapshot: Record<string, unknown>;
};

/** Show "—" for empty values so the table never shows "null" or "undefined". */
function textOrDash(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  return String(value);
}

/** Format a money string such as "1000.00" with thousands separators and 2 decimals. */
function formatAmount(value: unknown): string {
  if (value === null || value === undefined || value === "") return "";
  const n = Number(value);
  if (!Number.isFinite(n)) return String(value);
  return n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

/** Format an ISO timestamp for people, e.g. "30 Nov 2026, 11:34". Falls back to the raw text. */
function formatDateTime(value: unknown): string {
  if (typeof value !== "string" || value === "") return "—";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  return d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function HeaderItem({ label, value }: { label: string; value: string }) {
  return (
    <div className="text-sm">
      <div className="text-xs text-text-muted">{label}</div>
      <div className="font-medium text-text-primary">{value}</div>
    </div>
  );
}

export function PostedSnapshotPanel({ snapshot }: PostedSnapshotPanelProps) {
  const header = (snapshot.header && typeof snapshot.header === "object" ? snapshot.header : {}) as Record<string, unknown>;
  const lines = (Array.isArray(snapshot.lines) ? snapshot.lines : []) as SnapshotLine[];

  return (
    <div className="mt-4 rounded-lg border border-border bg-surface-subtle/30 p-4">
      <div className="mb-1 flex items-center gap-2">
        <Lock className="h-4 w-4 text-text-muted" aria-hidden="true" />
        <h4 className="text-sm font-semibold text-text-secondary">Posted record (locked)</h4>
      </div>
      <p className="mb-3 text-xs text-text-muted">
        This is a copy of the voucher as it was when it was posted. It cannot be changed.
      </p>

      <div className="grid grid-cols-2 gap-x-6 gap-y-3 md:grid-cols-4">
        <HeaderItem label="Posted at" value={formatDateTime(snapshot.posted_at)} />
        <HeaderItem label="Voucher number" value={textOrDash(header.voucher_number)} />
        <HeaderItem label="Voucher date" value={textOrDash(header.voucher_date)} />
        <HeaderItem label="Voucher type" value={textOrDash(header.voucher_type)} />
        <HeaderItem label="Reference" value={textOrDash(header.reference)} />
        <HeaderItem label="Currency" value={textOrDash(header.currency)} />
        <HeaderItem label="Base currency" value={textOrDash(header.base_currency)} />
        <HeaderItem label="Exchange rate" value={textOrDash(header.exchange_rate)} />
        <HeaderItem label="Branch" value={textOrDash(header.branch_code)} />
        <HeaderItem label="Fiscal year" value={textOrDash(header.fiscal_year)} />
        {header.instrument_reference ? (
          <HeaderItem label="Instrument reference" value={textOrDash(header.instrument_reference)} />
        ) : null}
        {header.description ? (
          <div className="col-span-2 text-sm md:col-span-4">
            <div className="text-xs text-text-muted">Description</div>
            <div className="text-text-primary">{textOrDash(header.description)}</div>
          </div>
        ) : null}
      </div>

      <div className="mt-4 overflow-x-auto rounded-lg border border-border bg-surface-raised">
        <table className="min-w-full text-sm">
          <thead className="bg-surface-subtle text-left">
            <tr>
              <th className="w-10 px-3 py-2 text-center">#</th>
              <th className="px-3 py-2">Account</th>
              <th className="px-3 py-2">Cost center</th>
              <th className="px-3 py-2 text-right">Debit</th>
              <th className="px-3 py-2 text-right">Credit</th>
              <th className="px-3 py-2">Notes</th>
            </tr>
          </thead>
          <tbody>
            {lines.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-3 py-3 text-center text-text-muted">
                  No lines in this snapshot.
                </td>
              </tr>
            ) : (
              lines.map((line, idx) => {
                const accountLabel =
                  line.account_number && line.account_name
                    ? `${line.account_number} - ${line.account_name}`
                    : line.account_name || `Account #${line.account_id ?? "—"}`;
                const isDebit = line.entry_type === "DEBIT";
                const isCredit = line.entry_type === "CREDIT";
                return (
                  <tr key={line.line_id ?? idx} className="border-t border-border">
                    <td className="px-3 py-2 text-center text-text-muted">{idx + 1}</td>
                    <td className="px-3 py-2">
                      <div>{accountLabel}</div>
                      {line.group_name ? <div className="text-xs text-text-muted">{line.group_name}</div> : null}
                    </td>
                    <td className="px-3 py-2">{textOrDash(line.cost_center_label)}</td>
                    <td className="px-3 py-2 text-right font-medium">{isDebit ? formatAmount(line.amount) : ""}</td>
                    <td className="px-3 py-2 text-right font-medium">{isCredit ? formatAmount(line.amount) : ""}</td>
                    <td className="px-3 py-2 text-text-muted">{textOrDash(line.notes)}</td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      <details className="mt-4 text-xs text-text-muted">
        <summary className="cursor-pointer select-none hover:text-text-primary">Show technical data (JSON)</summary>
        <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap break-words rounded-md bg-surface-raised p-3 font-mono text-[11px]">
          {JSON.stringify(snapshot, null, 2)}
        </pre>
      </details>
    </div>
  );
}

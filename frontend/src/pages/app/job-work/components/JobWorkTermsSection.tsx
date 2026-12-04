/** Numbered Terms & Conditions for the CMT contract agreement. */
import { STANDARD_CMT_TERMS } from "./jobWorkFormState";

const CTL = "w-full rounded-lg border border-gray-300 px-3 py-2 text-sm";

type Props = {
  clauses: string[];
  onChange: (clauses: string[]) => void;
  paymentTerms: string;
  onPaymentTermsChange: (value: string) => void;
  disabled?: boolean;
};

export function JobWorkTermsSection({
  clauses,
  onChange,
  paymentTerms,
  onPaymentTermsChange,
  disabled,
}: Props) {
  function updateClause(index: number, value: string) {
    const next = [...clauses];
    next[index] = value;
    onChange(next);
  }

  function addClause() {
    if (clauses.length >= 50) return;
    onChange([...clauses, ""]);
  }

  function removeClause(index: number) {
    onChange(clauses.filter((_, i) => i !== index));
  }

  return (
    <div className="space-y-3 rounded-xl border border-gray-200 bg-white p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-gray-900">Terms &amp; conditions</h3>
        {!disabled ? (
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className="rounded-lg border border-gray-300 px-2.5 py-1 text-xs text-gray-700 hover:bg-gray-50"
              onClick={() => onChange([...STANDARD_CMT_TERMS])}
            >
              Load standard CMT terms
            </button>
            <button
              type="button"
              className="rounded-lg border border-gray-300 px-2.5 py-1 text-xs text-gray-700 hover:bg-gray-50"
              onClick={addClause}
              disabled={clauses.length >= 50}
            >
              Add clause
            </button>
          </div>
        ) : null}
      </div>
      <label className="block text-sm">
        Payment terms
        <input
          className={`mt-1 ${CTL}`}
          disabled={disabled}
          value={paymentTerms}
          onChange={(e) => onPaymentTermsChange(e.target.value)}
          placeholder="e.g. Net 30 / Against delivery"
          maxLength={255}
        />
      </label>
      {clauses.length === 0 ? (
        <p className="text-xs text-gray-500">No clauses yet. Load the standard CMT set or add your own (max 50).</p>
      ) : null}
      <ol className="space-y-2">
        {clauses.map((clause, index) => (
          <li key={index} className="flex gap-2">
            <span className="mt-2 w-6 shrink-0 text-xs font-medium text-gray-500">{index + 1}.</span>
            <textarea
              className={CTL}
              rows={2}
              disabled={disabled}
              value={clause}
              onChange={(e) => updateClause(index, e.target.value)}
              maxLength={1000}
            />
            {!disabled ? (
              <button
                type="button"
                className="mt-1 h-fit rounded-md px-2 py-1.5 text-xs text-red-600 hover:bg-red-50"
                onClick={() => removeClause(index)}
              >
                Remove
              </button>
            ) : null}
          </li>
        ))}
      </ol>
    </div>
  );
}

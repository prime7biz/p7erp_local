type Props = {
  value: string;
  onChange: (value: string) => void;
};

export function ConfigSearchBar({ value, onChange }: Props) {
  return (
    <div className="flex items-center gap-2">
      <input
        type="search"
        aria-label="Search configuration switches"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder="Search switches (e.g. voucher, payroll, AI)…"
        className="w-full rounded-lg border border-border px-3 py-2 text-sm"
      />
      {value ? (
        <button
          type="button"
          onClick={() => onChange("")}
          className="shrink-0 rounded-lg border border-border-strong px-3 py-2 text-xs text-text-secondary hover:bg-surface-subtle"
        >
          Clear
        </button>
      ) : null}
    </div>
  );
}

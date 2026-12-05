import { TechnicalKeyDisclosure } from "../TechnicalKeyDisclosure";
import type { ConfigFlagSpec } from "./configTypes";

type Props = {
  spec: ConfigFlagSpec;
  checked: boolean;
  disabled?: boolean;
  highlighted?: boolean;
  /** Small note under the help text, e.g. which section the switch belongs to (search results). */
  note?: string;
  onChange: (checked: boolean) => void;
};

/** One labelled checkbox with plain-English help and a collapsed technical key. */
export function ConfigSwitch({ spec, checked, disabled, highlighted, note, onChange }: Props) {
  const child = Boolean(spec.dependsOn);
  return (
    <label
      id={`flag-${spec.key}`}
      className={`flex items-start gap-3 rounded-lg border p-3 text-sm text-text-secondary ${
        highlighted ? "border-brand-primary bg-brand-primary/5" : "border-border bg-surface-subtle"
      } ${child ? "ml-4 sm:ml-6" : ""} ${disabled ? "opacity-70" : ""}`}
    >
      <input
        type="checkbox"
        className="mt-1 rounded border-border-strong"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
      />
      <span className="min-w-0">
        <span className="font-medium text-text-primary">{spec.title}</span>
        <span className="mt-0.5 block text-xs text-text-muted">{spec.help}</span>
        {disabled && spec.dependsOn ? (
          <span className="mt-0.5 block text-xs text-status-warning-foreground">
            Turn on the switch it depends on first.
          </span>
        ) : null}
        {note ? <span className="mt-0.5 block text-[11px] text-text-muted">{note}</span> : null}
        <TechnicalKeyDisclosure flagKey={spec.key} />
      </span>
    </label>
  );
}

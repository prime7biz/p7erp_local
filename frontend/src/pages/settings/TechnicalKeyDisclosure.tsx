/** Collapsed disclosure so beginners see plain English first; support can still find the flag key. */
export function TechnicalKeyDisclosure({ flagKey }: { flagKey: string }) {
  return (
    <details className="mt-1">
      <summary className="cursor-pointer select-none text-[11px] text-text-muted hover:text-text-secondary">
        Technical key
      </summary>
      <code className="mt-0.5 block break-all rounded bg-surface-raised px-1.5 py-0.5 text-[10px] text-text-secondary">
        {flagKey}
      </code>
    </details>
  );
}

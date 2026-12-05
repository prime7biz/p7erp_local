type SettingsPageSkeletonProps = {
  /** Approximate number of shimmer rows */
  rows?: number;
  className?: string;
};

/** Accessible loading skeleton for Settings pages (replaces bare "Loading…"). */
export function SettingsPageSkeleton({ rows = 4, className = "" }: SettingsPageSkeletonProps) {
  return (
    <div className={`space-y-3 ${className}`} aria-busy="true" aria-live="polite">
      <span className="sr-only">Loading…</span>
      <div className="h-8 w-48 animate-pulse rounded-lg bg-surface-subtle" />
      <div className="h-4 w-72 max-w-full animate-pulse rounded bg-surface-subtle" />
      <div className="overflow-hidden rounded-lg border border-border bg-surface-raised">
        {Array.from({ length: rows }).map((_, i) => (
          <div
            key={i}
            className="flex gap-3 border-b border-border-subtle px-4 py-3 last:border-0"
          >
            <div className="h-4 flex-1 animate-pulse rounded bg-surface-subtle" />
            <div className="h-4 w-24 animate-pulse rounded bg-surface-subtle" />
            <div className="h-4 w-16 animate-pulse rounded bg-surface-subtle" />
          </div>
        ))}
      </div>
    </div>
  );
}

/** Compact form-card skeleton. */
export function SettingsFormSkeleton({ className = "" }: { className?: string }) {
  return (
    <div className={`space-y-4 ${className}`} aria-busy="true" aria-live="polite">
      <span className="sr-only">Loading…</span>
      <div className="h-8 w-56 animate-pulse rounded-lg bg-surface-subtle" />
      <div className="space-y-3 rounded-lg border border-border bg-surface-raised p-4">
        <div className="h-10 animate-pulse rounded-lg bg-surface-subtle" />
        <div className="h-10 animate-pulse rounded-lg bg-surface-subtle" />
        <div className="h-10 w-2/3 animate-pulse rounded-lg bg-surface-subtle" />
      </div>
    </div>
  );
}

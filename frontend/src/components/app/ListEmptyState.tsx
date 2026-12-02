import { Link } from "react-router-dom";

type ListEmptyStateProps = {
  title: string;
  description?: string;
  /** Primary create action (shown when the user can create). */
  createHref?: string;
  createLabel?: string;
  onCreateClick?: () => void;
  /** In-app tutorial / help article. */
  helpHref?: string;
  helpLabel?: string;
  /** Optional second action (e.g. clear filters). */
  secondaryLabel?: string;
  onSecondaryClick?: () => void;
};

/**
 * Simple empty list state with optional "Create first …" and Help link.
 * Callers decide whether to show create (role / permission) before passing createHref.
 */
export function ListEmptyState({
  title,
  description,
  createHref,
  createLabel,
  onCreateClick,
  helpHref = "/app/tutorials",
  helpLabel = "Open Help & Tutorials",
  secondaryLabel,
  onSecondaryClick,
}: ListEmptyStateProps) {
  return (
    <div className="space-y-3 p-8 text-center">
      <h3 className="text-base font-semibold text-text-primary">{title}</h3>
      {description ? <p className="mx-auto max-w-md text-sm text-text-muted">{description}</p> : null}
      <div className="flex flex-wrap items-center justify-center gap-2">
        {createHref ? (
          <Link
            to={createHref}
            className="rounded-lg bg-brand-primary px-3 py-1.5 text-xs font-semibold text-brand-primary-foreground hover:bg-brand-primary/90"
          >
            {createLabel ?? "Create first record"}
          </Link>
        ) : null}
        {!createHref && onCreateClick ? (
          <button
            type="button"
            onClick={onCreateClick}
            className="rounded-lg bg-brand-primary px-3 py-1.5 text-xs font-semibold text-brand-primary-foreground hover:bg-brand-primary/90"
          >
            {createLabel ?? "Create first record"}
          </button>
        ) : null}
        {secondaryLabel && onSecondaryClick ? (
          <button
            type="button"
            onClick={onSecondaryClick}
            className="rounded-lg border border-border-strong px-3 py-1.5 text-xs font-medium text-text-secondary hover:bg-surface-subtle"
          >
            {secondaryLabel}
          </button>
        ) : null}
        {helpHref ? (
          <Link
            to={helpHref}
            className="rounded-lg border border-border-strong px-3 py-1.5 text-xs font-medium text-text-secondary hover:bg-surface-subtle"
          >
            {helpLabel}
          </Link>
        ) : null}
      </div>
    </div>
  );
}

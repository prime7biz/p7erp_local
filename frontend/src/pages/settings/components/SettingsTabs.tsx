import { Link } from "react-router-dom";

export type SettingsTabItem = {
  id: string;
  label: string;
  /** Link mode: navigate to this href */
  href?: string;
  /** Optional count badge */
  count?: number;
  /** Subtle muted badge (e.g. Feature off) */
  badge?: string;
};

type SettingsTabsProps = {
  items: SettingsTabItem[];
  /** Active id (button mode) or matched by parent via aria-current for links */
  activeId?: string;
  onChange?: (id: string) => void;
  variant?: "underline" | "pills";
  ariaLabel?: string;
  className?: string;
};

/**
 * Unified Settings tab bar — underline (page sections) or pills (segmented toggles).
 * Link tabs use React Router `<Link>` with `aria-current="page"`.
 * Button tabs use `role="tablist"` / `role="tab"`.
 */
export function SettingsTabs({
  items,
  activeId,
  onChange,
  variant = "underline",
  ariaLabel = "Sections",
  className = "",
}: SettingsTabsProps) {
  const useLinks = items.every((item) => Boolean(item.href));

  if (variant === "pills") {
    return (
      <div
        role={useLinks ? undefined : "tablist"}
        aria-label={ariaLabel}
        className={`inline-flex flex-wrap gap-1 rounded-lg border border-border bg-surface-subtle p-1 ${className}`}
      >
        {items.map((item) => {
          const selected = item.id === activeId;
          const base =
            "inline-flex items-center gap-1.5 whitespace-nowrap rounded-md px-3 py-1.5 text-sm transition-colors";
          const tone = selected
            ? "bg-surface-raised font-semibold text-brand-primary shadow-sm"
            : "text-text-secondary hover:text-text-primary";
          if (item.href) {
            return (
              <Link
                key={item.id}
                to={item.href}
                aria-current={selected ? "page" : undefined}
                className={`${base} ${tone} no-underline`}
              >
                {item.label}
                {item.badge ? (
                  <span className="rounded bg-surface-subtle px-1.5 py-0.5 text-[10px] font-medium text-text-muted">
                    {item.badge}
                  </span>
                ) : null}
                {typeof item.count === "number" ? (
                  <span className="text-xs text-text-muted">({item.count})</span>
                ) : null}
              </Link>
            );
          }
          return (
            <button
              key={item.id}
              type="button"
              role="tab"
              aria-selected={selected}
              onClick={() => onChange?.(item.id)}
              className={`${base} ${tone}`}
            >
              {item.label}
              {item.badge ? (
                <span className="rounded bg-surface-subtle px-1.5 py-0.5 text-[10px] font-medium text-text-muted">
                  {item.badge}
                </span>
              ) : null}
              {typeof item.count === "number" ? (
                <span className="text-xs text-text-muted">({item.count})</span>
              ) : null}
            </button>
          );
        })}
      </div>
    );
  }

  return (
    <nav
      aria-label={ariaLabel}
      role={useLinks ? undefined : "tablist"}
      className={`-mx-1 overflow-x-auto border-b border-border ${className}`}
    >
      <ul className="flex min-w-max gap-1 px-1">
        {items.map((item) => {
          const selected = item.id === activeId;
          const cls = `inline-flex items-center gap-1.5 whitespace-nowrap border-b-2 px-3 py-2.5 text-sm transition-colors ${
            selected
              ? "border-brand-primary font-semibold text-brand-primary"
              : "border-transparent text-text-secondary hover:border-border-strong hover:text-text-primary"
          }`;
          return (
            <li key={item.id}>
              {item.href ? (
                <Link to={item.href} aria-current={selected ? "page" : undefined} className={`${cls} no-underline`}>
                  {item.label}
                  {item.badge ? (
                    <span className="rounded bg-surface-subtle px-1.5 py-0.5 text-[10px] font-medium text-text-muted">
                      {item.badge}
                    </span>
                  ) : null}
                  {typeof item.count === "number" ? (
                    <span className="text-xs text-text-muted">({item.count})</span>
                  ) : null}
                </Link>
              ) : (
                <button
                  type="button"
                  role="tab"
                  aria-selected={selected}
                  onClick={() => onChange?.(item.id)}
                  className={cls}
                >
                  {item.label}
                  {item.badge ? (
                    <span className="rounded bg-surface-subtle px-1.5 py-0.5 text-[10px] font-medium text-text-muted">
                      {item.badge}
                    </span>
                  ) : null}
                  {typeof item.count === "number" ? (
                    <span className="text-xs text-text-muted">({item.count})</span>
                  ) : null}
                </button>
              )}
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

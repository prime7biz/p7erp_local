import { useSearchParams } from "react-router-dom";
import { CONFIG_SECTIONS, flagsInSection } from "./configCatalog";
import { isFlagChecked } from "./configLogic";
import type { ConfigSectionId } from "./configTypes";

type Props = {
  active: ConfigSectionId;
  flags: Record<string, unknown>;
  /** Sections hidden by the current feature level are left out. */
  visibleSections: ConfigSectionId[];
};

/**
 * Section navigation. Uses buttons + setSearchParams (replace), never <Link>:
 * the unsaved-changes guard intercepts <a href> clicks and would ask to leave the page.
 */
export function ConfigSectionRail({ active, flags, visibleSections }: Props) {
  const [, setSearchParams] = useSearchParams();

  const select = (id: ConfigSectionId) => {
    setSearchParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.set("section", id);
        next.delete("tab");
        next.delete("highlight");
        return next;
      },
      { replace: true },
    );
  };

  return (
    <nav aria-label="Configuration sections" className="flex gap-1 overflow-x-auto pb-1 lg:flex-col lg:overflow-visible lg:pb-0">
      {CONFIG_SECTIONS.filter((s) => visibleSections.includes(s.id)).map((section) => {
        const onCount = flagsInSection(section.id).filter((s) => isFlagChecked(flags, s)).length;
        const isActive = section.id === active;
        return (
          <button
            key={section.id}
            type="button"
            aria-current={isActive ? "page" : undefined}
            onClick={() => select(section.id)}
            className={`flex shrink-0 items-center justify-between gap-2 rounded-lg px-3 py-1.5 text-left text-sm ${
              isActive
                ? "bg-brand-primary font-medium text-brand-primary-foreground"
                : "text-text-secondary hover:bg-surface-subtle"
            }`}
          >
            <span className="whitespace-nowrap">{section.title}</span>
            {onCount > 0 ? (
              <span
                className={`rounded-full px-1.5 text-[10px] ${isActive ? "bg-white/25" : "bg-surface-subtle text-text-muted"}`}
                title={`${onCount} switch${onCount === 1 ? "" : "es"} on`}
              >
                {onCount}
              </span>
            ) : null}
          </button>
        );
      })}
    </nav>
  );
}

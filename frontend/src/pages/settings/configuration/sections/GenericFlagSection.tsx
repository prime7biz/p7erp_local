import type { ReactNode } from "react";
import { tierVisible, type FeatureTier } from "../../featureTiers";
import { flagsInSection } from "../configCatalog";
import { isFlagChecked, isFlagDisabled } from "../configLogic";
import { ConfigSwitch } from "../ConfigSwitch";
import type { ConfigFlagSpec, ConfigSectionId, FlagMap } from "../configTypes";

export type SectionProps = {
  flags: FlagMap;
  tier: FeatureTier;
  highlight: string | null;
  onToggle: (spec: ConfigFlagSpec, checked: boolean) => void;
};

type Props = SectionProps & {
  section: ConfigSectionId;
  /** Extra content shown before the switches. */
  intro?: ReactNode;
  /** Extra content shown after the switches. */
  children?: ReactNode;
};

/** Renders every catalog switch of one section that the current feature level shows. */
export function GenericFlagSection({ section, flags, tier, highlight, onToggle, intro, children }: Props) {
  const specs = flagsInSection(section).filter((s) => tierVisible(s.tier, tier));
  return (
    <div className="space-y-3">
      {intro}
      {specs.length === 0 && !children ? (
        <p className="text-sm text-text-muted">No switches at this feature level. Choose “More features” to see more.</p>
      ) : null}
      {specs.map((spec) => (
        <ConfigSwitch
          key={spec.key}
          spec={spec}
          checked={isFlagChecked(flags, spec)}
          disabled={isFlagDisabled(flags, spec)}
          highlighted={highlight === spec.key}
          onChange={(checked) => onToggle(spec, checked)}
        />
      ))}
      {children}
    </div>
  );
}

/** Wrapper for controls that save on their own (not part of the Save bar). */
export function ImmediateSaveBlock({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="space-y-2 rounded-lg border border-dashed border-border-strong p-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-semibold uppercase tracking-wide text-text-muted">{title}</span>
        <span className="rounded-full bg-status-warning-subtle px-2 py-0.5 text-[10px] font-medium text-status-warning-foreground">
          Saves immediately
        </span>
      </div>
      {children}
    </div>
  );
}

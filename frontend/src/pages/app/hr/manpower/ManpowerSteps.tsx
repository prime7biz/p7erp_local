/**
 * Short, plain-language steps shown at the top of the Manpower hub (existing pages only, no new system).
 */
const STEPS: { title: string; text: string }[] = [
  {
    title: "1. Sanctioned strength (this tab)",
    text: "Enter the approved headcount for each department and designation. Use \"Seed from current headcount\" to start from today's active staff, then adjust the numbers.",
  },
  {
    title: "2. Settings and quota exceptions",
    text: "Turn on quota enforcement in Settings when you want to block hires above the approved number. If a hire is blocked, request a quota exception; a different approver must approve it.",
  },
  {
    title: "3. Floor plan, SMV and ratios",
    text: "Use the Floor plan tab for suggested counts per line, and SMV / Ratios for machine and operator checks. These tabs appear only when their feature switches are on.",
  },
];

export function ManpowerSteps() {
  return (
    <section
      aria-label="How to plan manpower"
      className="rounded-lg border border-border bg-surface p-4"
      data-testid="manpower-steps"
    >
      <p className="text-sm font-medium text-text-primary">How to plan manpower</p>
      <ol className="mt-2 space-y-2 text-sm text-text-muted">
        {STEPS.map((step) => (
          <li key={step.title}>
            <span className="font-medium text-text-primary">{step.title}.</span> {step.text}
          </li>
        ))}
      </ol>
    </section>
  );
}

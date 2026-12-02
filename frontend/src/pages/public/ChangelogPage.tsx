import { Link } from "react-router-dom";
import { ArrowRight, Calendar } from "lucide-react";
import { getChangelogEntries } from "@/data/marketing/changelog";

function formatDisplayDate(iso: string): string {
  const d = new Date(`${iso}T00:00:00Z`);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString("en-GB", { year: "numeric", month: "short", day: "numeric", timeZone: "UTC" });
}

export function ChangelogPage() {
  const entries = getChangelogEntries();
  return (
    <>
      <section className="relative bg-gradient-to-br from-brand-primary/5 via-surface-raised to-surface-raised py-20 lg:py-28 overflow-hidden">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 text-center relative">
          <h1 className="font-display text-4xl sm:text-5xl font-semibold tracking-tight text-text-primary leading-tight">
            Product <span className="text-brand-primary">changelog</span>
          </h1>
          <p className="mt-6 text-lg text-text-secondary max-w-3xl mx-auto leading-relaxed">
            Verified milestones shipped in Prime7 ERP for garment manufacturers and buying houses.
            Items marked &quot;company switch&quot; stay off until an admin enables them after go-live review.
          </p>
          <div className="mt-8 flex flex-col justify-center gap-3 sm:flex-row">
            <Link
              to="/integrations"
              className="inline-flex items-center justify-center gap-2 rounded-lg bg-brand-primary px-6 py-3 text-base font-semibold text-brand-primary-foreground hover:bg-brand-primary/90 transition-colors"
            >
              Integrations &amp; API <ArrowRight className="w-4 h-4" />
            </Link>
            <Link
              to="/features"
              className="inline-flex items-center justify-center gap-2 rounded-lg border border-border px-6 py-3 text-base font-semibold text-text-primary hover:bg-surface-subtle transition-colors"
            >
              Features
            </Link>
          </div>
        </div>
      </section>

      <section className="py-16 lg:py-24 bg-surface-raised">
        <div className="max-w-3xl mx-auto px-4 sm:px-6 lg:px-8">
          <ol className="relative border-l border-border space-y-10 pl-6">
            {entries.map((entry) => (
              <li key={`${entry.date}-${entry.title}`} className="relative">
                <span className="absolute -left-[1.625rem] top-1.5 h-3 w-3 rounded-full border-2 border-brand-primary bg-surface-raised" />
                <div className="flex flex-wrap items-center gap-2 text-xs text-text-muted mb-2">
                  <span className="inline-flex items-center gap-1">
                    <Calendar className="h-3.5 w-3.5" />
                    <time dateTime={entry.date}>{formatDisplayDate(entry.date)}</time>
                  </span>
                  {entry.companySwitch ? (
                    <span className="rounded-md bg-status-warning-subtle px-2 py-0.5 text-status-warning-foreground">
                      Company switch
                    </span>
                  ) : null}
                  {entry.tags.map((tag) => (
                    <span key={tag} className="rounded-md bg-surface-subtle px-2 py-0.5 text-text-secondary">
                      {tag}
                    </span>
                  ))}
                </div>
                <h2 className="text-xl font-semibold text-text-primary">{entry.title}</h2>
                <p className="mt-2 text-sm text-text-secondary leading-relaxed">{entry.summary}</p>
              </li>
            ))}
          </ol>
          <p className="mt-12 text-sm text-text-muted">
            This page lists major public milestones. Day-to-day fixes and internal migrations are not every release
            note. For security controls see{" "}
            <Link to="/security" className="text-brand-primary hover:underline">
              Security
            </Link>
            .
          </p>
        </div>
      </section>
    </>
  );
}

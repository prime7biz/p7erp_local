import { Link } from "react-router-dom";

/**
 * Static, form-free text for a public page that has a form (build time only).
 *
 * Search engines read this copy before any JavaScript runs. It has no inputs, so nothing a visitor
 * types before the app loads can be lost. The real page (with its form) takes over in the browser.
 */
export interface FormPageSummary {
  title: string;
  intro: string;
  points: string[];
  links: { to: string; label: string }[];
}

export function FormPagePrerenderSummary({ summary }: { summary: FormPageSummary }) {
  return (
    <main className="min-h-screen bg-white px-6 py-12">
      <div className="mx-auto max-w-2xl">
        <h1 className="text-3xl font-bold text-gray-900 mb-3">{summary.title}</h1>
        <p className="text-base text-gray-700 mb-6">{summary.intro}</p>
        <ul className="list-disc pl-6 text-gray-700 mb-6 space-y-1">
          {summary.points.map((point) => (
            <li key={point}>{point}</li>
          ))}
        </ul>
        <p className="text-sm text-gray-700">
          {summary.links.map((link, index) => (
            <span key={link.to}>
              {index > 0 ? ", " : null}
              <Link to={link.to}>{link.label}</Link>
            </span>
          ))}
        </p>
      </div>
    </main>
  );
}

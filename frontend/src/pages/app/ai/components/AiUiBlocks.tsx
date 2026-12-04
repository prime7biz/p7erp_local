import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import {
  normalizeProvenance,
  PROVENANCE_BADGE_CLASS,
  PROVENANCE_DEFAULT_LABEL,
} from "@/pages/app/ai/utils/provenanceClass";

export type AiUiBlock =
  | {
      type: "kpi_strip";
      provenance?: string;
      items?: Array<{ label?: string; value?: string; unit?: string }>;
    }
  | {
      type: "data_table";
      columns?: string[];
      rows?: Array<Record<string, string>>;
    }
  | {
      type: "sources";
      items?: Array<{ label?: string; href?: string; provenance?: string }>;
    }
  | { type: string; [key: string]: unknown };

function isSafeAppHref(href: unknown): href is string {
  return typeof href === "string" && href.startsWith("/app/");
}

/** Small badge for one of the 7 provenance classes; shows nothing for unknown text. */
export function ProvenanceBadge({ value }: { value: unknown }) {
  const { t } = useTranslation();
  const cls = normalizeProvenance(value);
  if (!cls) return null;
  return (
    <span
      className={`inline-block rounded border px-1 py-px text-[10px] font-medium ${PROVENANCE_BADGE_CLASS[cls]}`}
      data-testid="ai-provenance-badge"
      data-provenance={cls}
    >
      {t(`aiChat.provenance.${cls}`, { defaultValue: PROVENANCE_DEFAULT_LABEL[cls] })}
    </span>
  );
}

export function AiUiBlocks({ blocks }: { blocks: AiUiBlock[] }) {
  if (!Array.isArray(blocks) || blocks.length === 0) return null;
  return (
    <div className="mt-3 space-y-3" data-testid="ai-ui-blocks">
      {blocks.map((block, idx) => {
        if (block.type === "kpi_strip") {
          const items = Array.isArray(block.items) ? block.items.slice(0, 6) : [];
          if (items.length === 0) return null;
          return (
            <div key={`kpi-${idx}`} className="grid grid-cols-2 gap-2 sm:grid-cols-3">
              {items.map((item, i) => (
                <div
                  key={`kpi-item-${idx}-${i}`}
                  className="rounded-lg border border-border bg-surface-raised px-2.5 py-2"
                  data-testid="ai-ui-kpi"
                >
                  <p className="text-[10px] uppercase tracking-wide text-text-muted">{item.label || "KPI"}</p>
                  <p className="mt-0.5 text-sm font-semibold text-text-primary">
                    {item.value || "—"}
                    {item.unit ? <span className="ml-1 text-[11px] font-normal text-text-muted">{item.unit}</span> : null}
                  </p>
                  <div className="mt-1">
                    <ProvenanceBadge value={block.provenance} />
                  </div>
                </div>
              ))}
            </div>
          );
        }
        if (block.type === "data_table") {
          const columns = Array.isArray(block.columns) ? block.columns.slice(0, 6) : [];
          const rows = Array.isArray(block.rows) ? block.rows.slice(0, 12) : [];
          if (columns.length === 0 || rows.length === 0) return null;
          return (
            <div key={`table-${idx}`} className="overflow-x-auto rounded-lg border border-border">
              <table className="min-w-full text-left text-[11px]">
                <thead className="bg-surface-subtle text-text-muted">
                  <tr>
                    {columns.map((col) => (
                      <th key={col} className="px-2 py-1.5 font-medium">
                        {col}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row, rIdx) => (
                    <tr key={`row-${idx}-${rIdx}`} className="border-t border-border">
                      {columns.map((col) => (
                        <td key={`${rIdx}-${col}`} className="px-2 py-1.5 text-text-primary">
                          {row[col] ?? ""}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        }
        if (block.type === "sources") {
          const items = Array.isArray(block.items) ? block.items : [];
          const links = items.filter((it) => isSafeAppHref(it.href));
          if (links.length === 0) return null;
          return (
            <div key={`src-${idx}`} className="flex flex-wrap gap-1.5 text-[11px]">
              <span className="text-text-muted">Open:</span>
              {links.map((it) => (
                <Link
                  key={it.href}
                  to={it.href!}
                  className="rounded border border-border px-1.5 py-0.5 text-brand-primary hover:underline"
                >
                  {typeof it.label === "string" && it.label ? it.label : "Source"}
                </Link>
              ))}
              {links.map((it) => (
                <ProvenanceBadge key={`prov-${it.href}`} value={it.provenance} />
              ))}
            </div>
          );
        }
        return null;
      })}
    </div>
  );
}

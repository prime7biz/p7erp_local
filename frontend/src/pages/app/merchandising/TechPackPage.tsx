/**
 * Structured Tech Pack MVP — list/create/edit for a style (flag structured_tech_pack_v1).
 */
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "@/api/client";
import type { TechPackDetail, TechPackListItem } from "@/api/models";
import { AppPageHeader } from "@/components/app/AppPageHeader";
import { listPageRootClass } from "@/components/app/listPageLayout";
import { useAuth } from "@/context/AuthContext";
import { openOrSaveBlob } from "@/lib/fileSave";
import { logApiError } from "@/utils/logApiError";

export function TechPackPage() {
  const { me } = useAuth();
  const [params] = useSearchParams();
  const styleIdParam = params.get("style_id");
  const styleId = styleIdParam ? Number(styleIdParam) : NaN;
  const flagOn = me?.feature_flags?.structured_tech_pack_v1 === true;

  const [rows, setRows] = useState<TechPackListItem[]>([]);
  const [selected, setSelected] = useState<TechPackDetail | null>(null);
  const [title, setTitle] = useState("");
  const [pomCode, setPomCode] = useState("CB");
  const [pomName, setPomName] = useState("Chest");
  const [pomValue, setPomValue] = useState("50");
  const [noteBody, setNoteBody] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = () => {
    if (!flagOn || !Number.isFinite(styleId) || styleId < 1) return;
    api
      .listTechPacks({ style_id: styleId })
      .then(setRows)
      .catch((e) => {
        logApiError("TechPackPage.list", e);
        setError((e as Error).message);
      });
  };

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [flagOn, styleId]);

  if (!flagOn) {
    return (
      <div className={listPageRootClass}>
        <AppPageHeader
          title="Tech packs"
          description="Structured Tech Pack is switched off for this company. An admin can enable it under Settings → Configuration (More features)."
        />
        <p className="text-sm text-text-secondary">
          <Link to="/app/settings/config" className="text-brand-primary hover:underline">
            Open Configuration
          </Link>
        </p>
      </div>
    );
  }

  if (!Number.isFinite(styleId) || styleId < 1) {
    return (
      <div className={listPageRootClass}>
        <AppPageHeader
          title="Tech packs"
          description="Open this page from a style with ?style_id=, or pick a style first."
        />
        <Link to="/app/merchandising/styles" className="text-sm text-brand-primary hover:underline">
          Go to Styles
        </Link>
      </div>
    );
  }

  const createPack = async () => {
    setBusy(true);
    setError("");
    try {
      const pack = await api.createTechPack({
        style_id: styleId,
        title: title.trim() || `Tech pack — style ${styleId}`,
        measurements: [
          {
            pom_code: pomCode.trim() || "CB",
            pom_name: pomName.trim() || "Chest",
            size_label: "BASE",
            value_cm: pomValue.trim() || null,
          },
        ],
        construction_notes: noteBody.trim()
          ? [{ section: "GENERAL", body: noteBody.trim() }]
          : [],
      });
      setSelected(pack);
      setTitle("");
      load();
    } catch (e) {
      logApiError("TechPackPage.create", e);
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const openPack = async (id: number) => {
    setBusy(true);
    setError("");
    try {
      setSelected(await api.getTechPack(id));
    } catch (e) {
      logApiError("TechPackPage.get", e);
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const exportPdf = async (id: number) => {
    try {
      const blob = await api.downloadTechPackPdf(id);
      await openOrSaveBlob(blob, `tech-pack-${id}.pdf`);
    } catch (e) {
      logApiError("TechPackPage.pdf", e);
      setError((e as Error).message);
    }
  };

  return (
    <div className={listPageRootClass}>
      <AppPageHeader
        title="Tech packs"
        description={`Structured measurement / construction pack for style #${styleId}. Versions stay tenant-scoped.`}
        actions={
          <Link
            to={`/app/merchandising/styles/${styleId}`}
            className="rounded-lg border border-border px-3 py-1.5 text-sm text-text-primary hover:bg-surface-subtle"
          >
            Back to style
          </Link>
        }
      />
      {error ? <p className="text-sm text-status-danger-foreground">{error}</p> : null}

      <div className="grid gap-6 lg:grid-cols-2">
        <section className="rounded-xl border border-border bg-surface-raised p-4 space-y-3">
          <h2 className="font-semibold text-text-primary">Create draft</h2>
          <label className="block text-sm">
            <span className="text-text-secondary">Title</span>
            <input
              className="mt-1 w-full rounded-lg border border-border px-3 py-2"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Buyer tech pack title"
            />
          </label>
          <div className="grid grid-cols-3 gap-2">
            <input
              className="rounded-lg border border-border px-2 py-2 text-sm"
              value={pomCode}
              onChange={(e) => setPomCode(e.target.value)}
              placeholder="POM code"
            />
            <input
              className="rounded-lg border border-border px-2 py-2 text-sm"
              value={pomName}
              onChange={(e) => setPomName(e.target.value)}
              placeholder="POM name"
            />
            <input
              className="rounded-lg border border-border px-2 py-2 text-sm"
              value={pomValue}
              onChange={(e) => setPomValue(e.target.value)}
              placeholder="cm"
            />
          </div>
          <textarea
            className="w-full rounded-lg border border-border px-3 py-2 text-sm"
            rows={3}
            value={noteBody}
            onChange={(e) => setNoteBody(e.target.value)}
            placeholder="Construction note (optional)"
          />
          <button
            type="button"
            disabled={busy}
            onClick={() => void createPack()}
            className="rounded-lg bg-brand-primary px-4 py-2 text-sm font-semibold text-brand-primary-foreground disabled:opacity-50"
          >
            Create tech pack
          </button>
        </section>

        <section className="rounded-xl border border-border bg-surface-raised p-4 space-y-3">
          <h2 className="font-semibold text-text-primary">Versions</h2>
          {rows.length === 0 ? (
            <p className="text-sm text-text-muted">No tech packs yet for this style.</p>
          ) : (
            <ul className="space-y-2">
              {rows.map((row) => (
                <li
                  key={row.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border px-3 py-2 text-sm"
                >
                  <button type="button" className="text-left hover:underline" onClick={() => void openPack(row.id)}>
                    <span className="font-medium text-text-primary">
                      v{row.version_no} — {row.title}
                    </span>
                    <span className="ml-2 text-text-muted">{row.status}</span>
                  </button>
                  <button
                    type="button"
                    className="rounded border border-border px-2 py-1 text-xs hover:bg-surface-subtle"
                    onClick={() => void exportPdf(row.id)}
                  >
                    PDF
                  </button>
                </li>
              ))}
            </ul>
          )}
          {selected ? (
            <div className="mt-4 rounded-lg bg-surface-subtle p-3 text-sm space-y-1">
              <p className="font-medium text-text-primary">
                Selected: v{selected.version_no} — {selected.title}
              </p>
              <p className="text-text-secondary">Measurements: {selected.measurements?.length ?? 0}</p>
              <p className="text-text-secondary">Notes: {selected.construction_notes?.length ?? 0}</p>
              <p className="text-text-secondary">Attachments: {selected.attachments?.length ?? 0}</p>
            </div>
          ) : null}
        </section>
      </div>
    </div>
  );
}

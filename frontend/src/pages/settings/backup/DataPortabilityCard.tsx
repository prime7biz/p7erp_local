import { useCallback, useEffect, useState } from "react";
import {
  downloadDataExport,
  listDataExports,
  requestDataExport,
  type DataExportJob,
} from "@/api/freemium";
import { listPageTableCardClass, listTableBaseClass, listTableTheadClass, listTableThClass, listTableThRightClass, listTableTdClass, listTableTrClass } from "@/components/app/listPageLayout";
import { SettingsActionsMenu } from "@/pages/settings/components/SettingsActionsMenu";
import { saveBlob } from "@/lib/fileSave";
import { logApiError } from "@/utils/logApiError";

const STATUS_LABEL: Record<string, string> = {
  pending: "Waiting",
  running: "Preparing",
  ready: "Ready to download",
  failed: "Failed",
  expired: "Expired",
};

function formatBytes(n: number | null | undefined): string {
  if (n == null) return "-";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

/** Plain-English data ownership text + self-service export (CSV/ZIP). */
export function DataPortabilityCard() {
  const [jobs, setJobs] = useState<DataExportJob[]>([]);
  const [loading, setLoading] = useState(true);
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [password, setPassword] = useState("");
  const [openActionsId, setOpenActionsId] = useState<number | null>(null);

  const load = useCallback(async () => {
    try {
      setJobs(await listDataExports());
      setNote("");
    } catch (e) {
      logApiError("data exports", e);
      setNote("Data export is not available yet on this server.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function startExport() {
    if (!password.trim()) {
      setError("Enter your password to confirm the export.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      await requestDataExport({ password: password.trim() });
      setPassword("");
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not request a data export");
    } finally {
      setBusy(false);
    }
  }

  async function download(job: DataExportJob) {
    setOpenActionsId(null);
    setError("");
    try {
      const blob = await downloadDataExport(job.id);
      await saveBlob(blob, job.file_name || `prime7-data-export-${job.id}.zip`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not download the export");
    }
  }

  return (
    <div className="space-y-4">
      <div className="max-w-2xl rounded-lg border border-border bg-surface-raised p-4 text-sm text-text-secondary space-y-2">
        <h3 className="text-sm font-semibold text-text-primary">Data ownership &amp; portability</h3>
        <ul className="list-disc space-y-1 pl-5">
          <li>Your company data belongs to your company.</li>
          <li>We take daily backups of the platform database.</li>
          <li>You can export your data yourself as CSV files in a ZIP, from this page.</li>
          <li>
            If you cancel, we keep your data for 90 days so you can still download it. After that period it may be
            removed.
          </li>
        </ul>
        <p className="text-xs text-text-muted">
          This is a plain-language summary. The Terms of Service and the Data Processing Addendum are the legal
          documents that apply.
        </p>
      </div>

      <div className="space-y-3 rounded-lg border border-border bg-surface-raised p-4">
        <h3 className="text-sm font-semibold text-text-primary">Export your data</h3>
        <p className="text-xs text-text-muted">
          Sensitive HR columns are included only when your role already has payroll or identity permission. Re-enter
          your password to start an export.
        </p>
        <label className="block max-w-md text-sm space-y-1">
          <span className="text-text-secondary">Your password</span>
          <input
            type="password"
            autoComplete="current-password"
            className="w-full rounded-lg border border-border bg-surface px-3 py-2"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        <button
          type="button"
          onClick={startExport}
          disabled={busy || !password.trim()}
          className="rounded-lg bg-brand-primary px-4 py-2 text-sm font-semibold text-brand-primary-foreground disabled:opacity-60"
        >
          {busy ? "Requesting..." : "Request data export"}
        </button>
        {error && (
          <div className="rounded border border-status-danger/20 bg-status-danger-subtle px-3 py-2 text-sm text-status-danger-foreground">
            {error}
          </div>
        )}
        {loading ? (
          <p className="text-sm text-text-muted">Loading exports...</p>
        ) : note ? (
          <p className="text-sm text-text-muted">{note}</p>
        ) : jobs.length === 0 ? (
          <p className="text-sm text-text-muted">No exports requested yet.</p>
        ) : (
          <div className={`${listPageTableCardClass} overflow-x-auto`}>
            <table className={`${listTableBaseClass} min-w-full`}>
              <thead className={listTableTheadClass}>
                <tr>
                  <th className={listTableThClass}>Requested</th>
                  <th className={listTableThClass}>Status</th>
                  <th className={listTableThClass}>Size</th>
                  <th className={listTableThRightClass}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {jobs.map((job) => (
                  <tr key={job.id} className={listTableTrClass}>
                    <td className={listTableTdClass}>
                      {job.created_at ? new Date(job.created_at).toLocaleString() : `#${job.id}`}
                    </td>
                    <td className={listTableTdClass}>
                      {STATUS_LABEL[job.status] ?? job.status}
                      {job.status === "failed" && job.error_message ? ` - ${job.error_message}` : ""}
                    </td>
                    <td className={listTableTdClass}>{formatBytes(job.byte_size)}</td>
                    <td className={`${listTableTdClass} text-right`}>
                      <SettingsActionsMenu
                        rowId={job.id}
                        openId={openActionsId}
                        onOpenChange={(id) => setOpenActionsId(id as number | null)}
                        items={[
                          {
                            key: "download",
                            label: "Download",
                            disabled: job.status !== "ready",
                            onClick: () => void download(job),
                          },
                        ]}
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}

import { useCallback, useEffect, useState } from "react";
import {
  downloadDataExport,
  listDataExports,
  requestDataExport,
  type DataExportJob,
} from "@/api/freemium";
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
      <div className="rounded-xl border border-border bg-surface-raised p-4 text-sm text-text-secondary space-y-2">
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

      <div className="rounded-xl border border-border bg-surface-raised p-4 space-y-3">
        <h3 className="text-sm font-semibold text-text-primary">Export your data</h3>
        <p className="text-xs text-text-muted">
          Sensitive HR columns are included only when your role already has payroll or identity permission. Re-enter
          your password to start an export.
        </p>
        <label className="block text-sm space-y-1">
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
          className="rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-white disabled:opacity-60"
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
          <div className="overflow-x-auto">
            <table className="min-w-full text-sm">
              <thead className="bg-surface-subtle text-left text-text-muted">
                <tr>
                  <th className="px-3 py-2">Requested</th>
                  <th className="px-3 py-2">Status</th>
                  <th className="px-3 py-2">Size</th>
                  <th className="px-3 py-2 text-right">Actions</th>
                </tr>
              </thead>
              <tbody>
                {jobs.map((job) => (
                  <tr key={job.id} className="border-t border-border">
                    <td className="px-3 py-2">
                      {job.created_at ? new Date(job.created_at).toLocaleString() : `#${job.id}`}
                    </td>
                    <td className="px-3 py-2">
                      {STATUS_LABEL[job.status] ?? job.status}
                      {job.status === "failed" && job.error_message ? ` - ${job.error_message}` : ""}
                    </td>
                    <td className="px-3 py-2">{formatBytes(job.byte_size)}</td>
                    <td className="px-3 py-2 text-right">
                      <div className="relative inline-block text-left">
                        <button
                          type="button"
                          className="rounded-lg border border-gray-300 px-2.5 py-1 text-xs text-gray-700 hover:bg-gray-50"
                          aria-haspopup="menu"
                          aria-expanded={openActionsId === job.id}
                          onClick={() => setOpenActionsId(openActionsId === job.id ? null : job.id)}
                        >
                          Actions
                        </button>
                        {openActionsId === job.id && (
                          <div
                            role="menu"
                            className="absolute right-0 z-10 mt-1 w-36 rounded-lg border border-gray-200 bg-white p-1 shadow-lg"
                          >
                            <button
                              type="button"
                              role="menuitem"
                              disabled={job.status !== "ready"}
                              className="block w-full rounded-md px-2 py-1.5 text-left text-xs text-gray-700 hover:bg-gray-50 disabled:opacity-50"
                              onClick={() => void download(job)}
                            >
                              Download
                            </button>
                          </div>
                        )}
                      </div>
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

/**
 * Read-only permission / role summary for the signed-in user (Gitnux Con 4 showcase).
 */
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import type { MyPermissionsSummary } from "@/api/models";
import { AppPageHeader } from "@/components/app/AppPageHeader";
import { listPageRootClass } from "@/components/app/listPageLayout";
import { logApiError } from "@/utils/logApiError";

export function PermissionMatrixPage() {
  const [data, setData] = useState<MyPermissionsSummary | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    api
      .getMyPermissionsSummary()
      .then(setData)
      .catch((e) => {
        logApiError("PermissionMatrixPage.load", e);
        setError((e as Error).message);
      })
      .finally(() => setLoading(false));
  }, []);

  const entries = Object.entries(data?.effective_keys ?? {}).slice(0, 80);

  return (
    <div className={listPageRootClass}>
      <AppPageHeader
        title="My permissions"
        description="Read-only view of your role keys and how missing keys default to allow. This is a showcase for audit / RBAC conversations — Roles remains the place to edit."
        actions={
          <div className="flex flex-wrap gap-2">
            <Link
              to="/app/settings/activity-logs"
              className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-surface-subtle"
            >
              User activity
            </Link>
            <Link
              to="/app/settings/roles"
              className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-surface-subtle"
            >
              Roles
            </Link>
          </div>
        }
      />
      {loading ? <p className="text-sm text-text-muted">Loading…</p> : null}
      {error ? <p className="text-sm text-status-danger-foreground">{error}</p> : null}
      {data ? (
        <div className="space-y-4">
          <div className="rounded-xl border border-border bg-surface-raised p-4 text-sm">
            <p>
              <span className="text-text-secondary">Role:</span>{" "}
              <span className="font-medium text-text-primary">
                {data.role_display_name || data.role_name || "—"}
              </span>
            </p>
            <p className="mt-1 text-text-secondary">{data.note}</p>
            <p className="mt-2 text-text-muted">
              Registry keys considered: {data.registry_key_count}. Showing first {entries.length}.
            </p>
          </div>
          <div className="overflow-x-auto rounded-xl border border-border bg-surface-raised">
            <table className="min-w-full text-sm">
              <thead className="bg-surface-subtle text-left text-text-secondary">
                <tr>
                  <th className="px-3 py-2 font-medium">Permission key</th>
                  <th className="px-3 py-2 font-medium">Effective</th>
                </tr>
              </thead>
              <tbody>
                {entries.map(([key, value]) => (
                  <tr key={key} className="border-t border-border">
                    <td className="px-3 py-2 font-mono text-xs text-text-primary">{key}</td>
                    <td className="px-3 py-2">
                      <span
                        className={
                          value === "deny"
                            ? "text-status-danger-foreground"
                            : value === "allow"
                              ? "text-status-success-foreground"
                              : "text-text-secondary"
                        }
                      >
                        {value}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}
    </div>
  );
}

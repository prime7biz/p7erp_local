/**
 * Read-only permission / role summary for the signed-in user (Gitnux Con 4 showcase).
 */
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import type { MyPermissionsSummary } from "@/api/models";
import { AppPageHeader } from "@/components/app/AppPageHeader";
import {
  listPageRootClass,
  listPageTableCardClass,
  listTableBaseClass,
  listTableTdClass,
  listTableThClass,
  listTableTheadClass,
  listTableTrClass,
} from "@/components/app/listPageLayout";
import { SettingsPageSkeleton } from "./components/SettingsPageSkeleton";
import { SettingsTableEmpty } from "./components/SettingsTableEmpty";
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
      {loading ? <SettingsPageSkeleton rows={5} /> : null}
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
          <div className={listPageTableCardClass}>
            <div className="overflow-x-auto">
              <table className={`${listTableBaseClass} min-w-[24rem]`}>
                <thead className={listTableTheadClass}>
                  <tr>
                    <th className={listTableThClass}>Permission key</th>
                    <th className={listTableThClass}>Effective</th>
                  </tr>
                </thead>
                <tbody>
                  {entries.length === 0 ? <SettingsTableEmpty colSpan={2} message="No permission keys to show." /> : null}
                  {entries.map(([key, value]) => (
                    <tr key={key} className={listTableTrClass}>
                      <td className={`${listTableTdClass} font-mono text-xs text-text-primary`}>{key}</td>
                      <td className={listTableTdClass}>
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
        </div>
      ) : null}
    </div>
  );
}

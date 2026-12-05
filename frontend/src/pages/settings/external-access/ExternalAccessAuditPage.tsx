import { useEffect, useState } from "react";
import { api } from "@/api/client";
import type { ExternalAuditRow } from "@/types/externalAccess";
import { AppPageHeader } from "@/components/app/AppPageHeader";
import {
  listPageErrorClass,
  listPageRootClass,
  listPageTableCardClass,
  listTableBaseClass,
  listTableTdClass,
  listTableTdPrimaryClass,
  listTableThClass,
  listTableTheadClass,
  listTableTrClass,
} from "@/components/app/listPageLayout";
import { SettingsPageSkeleton } from "@/pages/settings/components/SettingsPageSkeleton";
import { SettingsTableEmpty } from "@/pages/settings/components/SettingsTableEmpty";
import { ExternalAccessSubNav } from "./ExternalAccessSubNav";

export function ExternalAccessAuditPage() {
  const [rows, setRows] = useState<ExternalAuditRow[]>([]);
  const [total, setTotal] = useState(0);
  const [err, setErr] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let ok = true;
    (async () => {
      try {
        const r = await api.listExternalAccessAudit({ limit: 100 });
        if (ok) {
          setRows(r.items);
          setTotal(r.total);
        }
      } catch (e) {
        if (ok) setErr(e instanceof Error ? e.message : "Failed");
      } finally {
        if (ok) setLoading(false);
      }
    })();
    return () => {
      ok = false;
    };
  }, []);

  return (
    <div className={listPageRootClass}>
      <AppPageHeader title="External access audit" description={`${total} events (portal + admin actions).`} />
      <ExternalAccessSubNav />
      {err ? <div className={listPageErrorClass}>{err}</div> : null}
      {loading ? (
        <SettingsPageSkeleton rows={5} />
      ) : (
        <div className={listPageTableCardClass}>
          <div className="overflow-x-auto">
            <table className={`${listTableBaseClass} min-w-[40rem]`}>
              <thead className={listTableTheadClass}>
                <tr>
                  <th className={listTableThClass}>When</th>
                  <th className={listTableThClass}>Action</th>
                  <th className={listTableThClass}>Resource</th>
                  <th className={listTableThClass}>Principal</th>
                </tr>
              </thead>
              <tbody>
                {rows.length === 0 ? <SettingsTableEmpty colSpan={4} message="No external access events yet." /> : null}
                {rows.map((r) => (
                  <tr key={r.id} className={listTableTrClass}>
                    <td className={`${listTableTdClass} whitespace-nowrap`}>{new Date(r.created_at).toLocaleString()}</td>
                    <td className={listTableTdPrimaryClass}>{r.action}</td>
                    <td className={`${listTableTdClass} text-xs`}>
                      {r.resource_type} {r.resource_id != null ? `#${r.resource_id}` : ""}
                    </td>
                    <td className={`${listTableTdClass} text-xs`}>{r.external_principal_id ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}

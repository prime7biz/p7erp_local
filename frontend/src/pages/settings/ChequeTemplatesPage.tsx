import { useEffect, useState } from "react";
import { api, type SettingsChequeTemplateRow } from "@/api/client";
import { AppPageHeader } from "@/components/app/AppPageHeader";
import {
  listPageErrorClass,
  listPageRootClass,
  listPageTableCardClass,
  listTableBaseClass,
  listTableTheadClass,
  listTableThClass,
  listTableTdClass,
  listTableTdPrimaryClass,
  listTableTrClass,
} from "@/components/app/listPageLayout";
import { SettingsPageSkeleton } from "@/pages/settings/components/SettingsPageSkeleton";
import { SettingsTableEmpty } from "@/pages/settings/components/SettingsTableEmpty";

export function ChequeTemplatesPage() {
  const [items, setItems] = useState<SettingsChequeTemplateRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    api
      .getSettingsChequeTemplates()
      .then((data) => setItems(data.items ?? []))
      .catch((e) => setError(e instanceof Error ? e.message : "Failed to load cheque templates"))
      .finally(() => setLoading(false));
  }, []);

  if (loading) return <SettingsPageSkeleton rows={3} />;

  return (
    <div className={listPageRootClass}>
      <AppPageHeader title="Cheque Templates" description="Manage cheque print templates for payment vouchers." />
      {error && <div className={listPageErrorClass}>{error}</div>}
      <div className={`${listPageTableCardClass} overflow-x-auto`}>
        {items.length === 0 ? (
          <SettingsTableEmpty message="No cheque templates yet. This feature will be available in a future release." />
        ) : (
          <table className={`${listTableBaseClass} min-w-full`}>
            <thead className={listTableTheadClass}>
              <tr>
                <th className={listTableThClass}>Name</th>
                <th className={listTableThClass}>Default</th>
              </tr>
            </thead>
            <tbody>
              {items.map((r) => (
                <tr key={r.id} className={listTableTrClass}>
                  <td className={listTableTdPrimaryClass}>{r.name}</td>
                  <td className={listTableTdClass}>{r.is_default ? "Yes" : "No"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
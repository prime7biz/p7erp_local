import { useCallback, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  activateFactoryTenant,
  listPendingActivations,
  type PendingActivationItem,
} from "@/api/client";
import { PageHeader } from "@/components/ui/PageHeader";
import { DataTable } from "@/components/ui/DataTable";
import { LoadingState } from "@/components/ui/LoadingState";
import { ActionsMenu } from "@/components/ui/ActionsMenu";
import { useApi } from "@/hooks/useApi";
import { useToast } from "@/context/ToastContext";
import { formatDateTime } from "@/utils/format";

export function PendingActivationsPage() {
  const { showToast } = useToast();
  const navigate = useNavigate();
  const { data, loading, error, refetch } = useApi(() => listPendingActivations().then((r) => r.items));
  const [openId, setOpenId] = useState<string | number | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);

  const items = data ?? ([] as PendingActivationItem[]);

  const activate = useCallback(
    async (row: PendingActivationItem) => {
      if (!window.confirm(`Activate factory "${row.name}" (${row.company_code})?`)) return;
      setBusyId(row.id);
      try {
        await activateFactoryTenant(row.id);
        showToast("Factory activated", "success");
        await refetch();
      } catch (e: unknown) {
        showToast(e instanceof Error ? e.message : "Activation failed", "error");
      } finally {
        setBusyId(null);
      }
    },
    [refetch, showToast],
  );

  if (loading && !data) return <LoadingState />;

  return (
    <div>
      <PageHeader
        title="Pending activations"
        description="Factories that signed up and are waiting for Super Admin approval."
        actions={
          <button
            type="button"
            className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
            onClick={() => void refetch()}
          >
            Refresh
          </button>
        }
      />
      {error && <p className="mb-4 text-sm text-red-600">{error}</p>}
      <DataTable
        columns={[
          { key: "id", header: "ID", cell: (r) => r.id },
          {
            key: "name",
            header: "Company",
            cell: (r) => (
              <Link className="text-indigo-600 hover:underline" to={`/tenants/${r.id}`}>
                {r.name}
              </Link>
            ),
          },
          { key: "code", header: "Company code", cell: (r) => <span className="font-mono text-xs">{r.company_code}</span> },
          { key: "type", header: "Type", cell: (r) => r.tenant_type },
          { key: "country", header: "Country", cell: (r) => r.country_code ?? "—" },
          { key: "created", header: "Signed up", cell: (r) => formatDateTime(r.created_at) },
          {
            key: "actions",
            header: "Actions",
            cell: (r) => (
              <ActionsMenu
                rowId={r.id}
                openId={openId}
                onOpenChange={setOpenId}
                actions={[
                  {
                    label: busyId === r.id ? "Activating…" : "Activate",
                    onClick: () => void activate(r),
                    disabled: busyId === r.id,
                  },
                  {
                    label: "Open tenant",
                    onClick: () => navigate(`/tenants/${r.id}`),
                  },
                ]}
              />
            ),
          },
        ]}
        rows={items}
        rowKey={(r) => r.id}
        emptyMessage="No factories waiting for activation."
      />
    </div>
  );
}

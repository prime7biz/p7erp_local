import { getFreemiumFunnel, type FunnelStage } from "@/api/client";
import { PageHeader } from "@/components/ui/PageHeader";
import { DataTable } from "@/components/ui/DataTable";
import { LoadingState } from "@/components/ui/LoadingState";
import { useApi } from "@/hooks/useApi";
import { formatDateTime } from "@/utils/format";

const STAGE_LABELS: Record<string, string> = {
  FREEMIUM_FREE_TENANT_CREATED: "Free tenant created",
  QUOTATION_BUYER_PDF_GENERATED: "Buyer quotation PDF",
  ORDER_CREATE: "Order created",
  UPGRADE_PAYMENT_REQUESTED: "Upgrade payment requested",
  SUBSCRIPTION_ACTIVATED: "Subscription activated",
  SECOND_COMPLETED_PAYMENT: "Second completed payment",
};

export function FunnelPage() {
  const { data, loading, error, refetch } = useApi(() => getFreemiumFunnel().then((r) => r.stages));
  const stages = data ?? ([] as FunnelStage[]);

  if (loading && !data) return <LoadingState />;

  return (
    <div>
      <PageHeader
        title="Launch funnel"
        description="Privacy-safe counts only (no emails or names). Useful for pilot launch tracking."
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
          {
            key: "stage",
            header: "Stage",
            cell: (s) => STAGE_LABELS[s.action] ?? s.action,
          },
          { key: "events", header: "Events", cell: (s) => s.event_count },
          { key: "tenants", header: "Tenants", cell: (s) => s.tenant_count },
          { key: "first", header: "First event", cell: (s) => formatDateTime(s.first_at) },
        ]}
        rows={stages}
        rowKey={(s) => s.action}
        emptyMessage="No funnel events yet."
      />
    </div>
  );
}

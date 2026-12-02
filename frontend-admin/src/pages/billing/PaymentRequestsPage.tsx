import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  approvePaymentRequest,
  listPaymentRequests,
  rejectPaymentRequest,
  type PaymentRequestItem,
} from "@/api/client";
import { PageHeader } from "@/components/ui/PageHeader";
import { DataTable } from "@/components/ui/DataTable";
import { LoadingState } from "@/components/ui/LoadingState";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { ActionsMenu } from "@/components/ui/ActionsMenu";
import { useToast } from "@/context/ToastContext";
import { formatDateTime } from "@/utils/format";

function statusVariant(status: string): "success" | "warning" | "danger" | "neutral" {
  if (status === "completed" || status === "approved") return "success";
  if (status === "pending") return "warning";
  if (status === "rejected") return "danger";
  return "neutral";
}

export function PaymentRequestsPage() {
  const { showToast } = useToast();
  const [statusFilter, setStatusFilter] = useState("pending");
  const [items, setItems] = useState<PaymentRequestItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [openId, setOpenId] = useState<string | number | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);

  const refetch = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const r = await listPaymentRequests(statusFilter);
      setItems(r.items);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed");
    } finally {
      setLoading(false);
    }
  }, [statusFilter]);

  useEffect(() => {
    void refetch();
  }, [refetch]);

  const approve = useCallback(
    async (row: PaymentRequestItem) => {
      if (!window.confirm(`Approve payment #${row.id} for tenant ${row.tenant_id}?`)) return;
      setBusyId(row.id);
      try {
        await approvePaymentRequest(row.id);
        showToast("Payment approved — plan entitlements applied", "success");
        await refetch();
      } catch (e: unknown) {
        showToast(e instanceof Error ? e.message : "Approve failed", "error");
      } finally {
        setBusyId(null);
      }
    },
    [refetch, showToast],
  );

  const reject = useCallback(
    async (row: PaymentRequestItem) => {
      const reason = window.prompt("Reject reason (optional):");
      if (reason === null) return; // user cancelled
      setBusyId(row.id);
      try {
        await rejectPaymentRequest(row.id, reason.trim() || undefined);
        showToast("Payment rejected", "success");
        await refetch();
      } catch (e: unknown) {
        showToast(e instanceof Error ? e.message : "Reject failed", "error");
      } finally {
        setBusyId(null);
      }
    },
    [refetch, showToast],
  );

  if (loading && items.length === 0) return <LoadingState />;

  return (
    <div>
      <PageHeader
        title="Payment requests"
        description="Manual bank-transfer upgrades waiting for Super Admin or billing review."
        actions={
          <div className="flex items-center gap-2">
            <select
              className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
            >
              <option value="pending">Pending</option>
              <option value="completed">Completed</option>
              <option value="rejected">Rejected</option>
              <option value="">All</option>
            </select>
            <button
              type="button"
              className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
              onClick={() => void refetch()}
            >
              Refresh
            </button>
          </div>
        }
      />
      {error && <p className="mb-4 text-sm text-red-600">{error}</p>}
      <DataTable
        columns={[
          { key: "id", header: "ID", cell: (p) => p.id },
          {
            key: "tenant",
            header: "Tenant",
            cell: (p) => (
              <Link className="text-indigo-600 hover:underline" to={`/tenants/${p.tenant_id}`}>
                {p.tenant_id}
              </Link>
            ),
          },
          { key: "inv", header: "Invoice", cell: (p) => p.invoice_id },
          { key: "amt", header: "Amount", cell: (p) => p.amount },
          { key: "method", header: "Method", cell: (p) => p.method },
          {
            key: "ref",
            header: "Reference",
            cell: (p) => <span className="font-mono text-xs">{p.reference ?? "—"}</span>,
          },
          {
            key: "status",
            header: "Status",
            cell: (p) => <StatusBadge variant={statusVariant(p.status)}>{p.status}</StatusBadge>,
          },
          { key: "created", header: "Created", cell: (p) => formatDateTime(p.created_at) },
          {
            key: "actions",
            header: "Actions",
            cell: (p) =>
              p.status === "pending" ? (
                <ActionsMenu
                  rowId={p.id}
                  openId={openId}
                  onOpenChange={setOpenId}
                  actions={[
                    {
                      label: busyId === p.id ? "Working…" : "Approve",
                      onClick: () => void approve(p),
                      disabled: busyId === p.id,
                    },
                    {
                      label: "Reject",
                      onClick: () => void reject(p),
                      danger: true,
                      disabled: busyId === p.id,
                    },
                  ]}
                />
              ) : (
                <span className="text-xs text-slate-400">—</span>
              ),
          },
        ]}
        rows={items}
        rowKey={(p) => p.id}
        emptyMessage="No payment requests in this filter."
      />
    </div>
  );
}

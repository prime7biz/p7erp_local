import { useCallback, useState } from "react";
import { Link } from "react-router-dom";
import {
  decideOffboardingRequest,
  listOffboardingRequests,
  type OffboardingRequestItem,
} from "@/api/client";
import { PageHeader } from "@/components/ui/PageHeader";
import { DataTable } from "@/components/ui/DataTable";
import { LoadingState } from "@/components/ui/LoadingState";
import { ActionsMenu } from "@/components/ui/ActionsMenu";
import { Modal } from "@/components/ui/Modal";
import { useApi } from "@/hooks/useApi";
import { useToast } from "@/context/ToastContext";
import { formatDateTime } from "@/utils/format";

type Decision = { row: OffboardingRequestItem; kind: "approve" | "reject" };

export function OffboardingQueuePage() {
  const { showToast } = useToast();
  const { data, loading, error, refetch } = useApi(() => listOffboardingRequests().then((r) => r.items));
  const [openId, setOpenId] = useState<string | number | null>(null);
  const [decision, setDecision] = useState<Decision | null>(null);
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);

  const items = data ?? ([] as OffboardingRequestItem[]);

  const submit = useCallback(async () => {
    if (!decision) return;
    if (decision.kind === "reject" && !notes.trim()) {
      showToast("Please write a short note when rejecting.", "error");
      return;
    }
    setBusy(true);
    try {
      await decideOffboardingRequest(decision.row.id, decision.kind, notes.trim());
      showToast(decision.kind === "approve" ? "Request approved" : "Request rejected", "success");
      setDecision(null);
      setNotes("");
      await refetch();
    } catch (e: unknown) {
      showToast(e instanceof Error ? e.message : "Could not save the decision", "error");
    } finally {
      setBusy(false);
    }
  }, [decision, notes, refetch, showToast]);

  if (loading && !data) return <LoadingState />;

  return (
    <div>
      <PageHeader
        title="Offboarding requests"
        description="Companies that asked to close their account. Approving starts the 90-day data grace period; nothing is deleted here."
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
      {error && (
        <p className="mb-4 text-sm text-red-600">
          {error} (If this says not found, the server does not have the offboarding routes yet.)
        </p>
      )}
      <DataTable
        columns={[
          { key: "id", header: "ID", cell: (r) => r.id },
          {
            key: "tenant",
            header: "Company",
            cell: (r) => (
              <Link className="text-indigo-600 hover:underline" to={`/tenants/${r.tenant_id}`}>
                {r.tenant_name ?? `Tenant ${r.tenant_id}`}
              </Link>
            ),
          },
          {
            key: "code",
            header: "Company code",
            cell: (r) => <span className="font-mono text-xs">{r.company_code ?? "—"}</span>,
          },
          { key: "status", header: "Status", cell: (r) => r.status },
          { key: "reason", header: "Reason", cell: (r) => r.reason ?? "—" },
          { key: "created", header: "Requested", cell: (r) => formatDateTime(r.created_at) },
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
                    label: "Approve",
                    disabled: r.status !== "pending",
                    onClick: () => {
                      setNotes("");
                      setDecision({ row: r, kind: "approve" });
                    },
                  },
                  {
                    label: "Reject",
                    danger: true,
                    disabled: r.status !== "pending",
                    onClick: () => {
                      setNotes("");
                      setDecision({ row: r, kind: "reject" });
                    },
                  },
                ]}
              />
            ),
          },
        ]}
        rows={items}
        rowKey={(r) => r.id}
        emptyMessage="No offboarding requests."
      />

      <Modal
        open={decision != null}
        onClose={() => setDecision(null)}
        title={decision?.kind === "approve" ? "Approve offboarding" : "Reject offboarding"}
      >
        <div className="space-y-3 text-sm">
          <p className="text-slate-600">
            {decision?.row.tenant_name ?? ""} {decision?.row.company_code ? `(${decision.row.company_code})` : ""}
          </p>
          <label className="block text-xs text-slate-500" htmlFor="offboarding-notes">
            Notes {decision?.kind === "reject" ? "(required)" : "(optional)"}
          </label>
          <textarea
            id="offboarding-notes"
            className="w-full rounded border px-2 py-1"
            rows={3}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
          />
          <div className="flex justify-end gap-2">
            <button type="button" className="rounded-lg border px-3 py-2" onClick={() => setDecision(null)}>
              Cancel
            </button>
            <button
              type="button"
              disabled={busy}
              className="rounded-lg bg-indigo-600 px-4 py-2 font-semibold text-white disabled:opacity-60"
              onClick={() => void submit()}
            >
              {busy ? "Saving…" : "Confirm"}
            </button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
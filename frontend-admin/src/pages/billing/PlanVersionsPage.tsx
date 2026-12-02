import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  createPlanVersion,
  listBillingPlans,
  listPlanVersions,
  publishPlanVersion,
  type BillingPlanItem,
  type PlanVersionItem,
} from "@/api/client";
import { PageHeader } from "@/components/ui/PageHeader";
import { DataTable } from "@/components/ui/DataTable";
import { LoadingState } from "@/components/ui/LoadingState";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { ActionsMenu } from "@/components/ui/ActionsMenu";
import { useToast } from "@/context/ToastContext";
import { formatDateTime } from "@/utils/format";

function versionVariant(status: string): "success" | "warning" | "neutral" {
  if (status === "published") return "success";
  if (status === "draft") return "warning";
  return "neutral";
}

export function PlanVersionsPage() {
  const { id } = useParams();
  const planId = Number(id);
  const { showToast } = useToast();
  const [plan, setPlan] = useState<BillingPlanItem | null>(null);
  const [items, setItems] = useState<PlanVersionItem[]>([]);
  const [publishedId, setPublishedId] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const [openId, setOpenId] = useState<string | number | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    if (!planId) return;
    setLoading(true);
    setErr(null);
    try {
      const [plans, versions] = await Promise.all([listBillingPlans(), listPlanVersions(planId)]);
      setPlan(plans.items.find((p) => p.id === planId) ?? null);
      setItems(versions.items);
      setPublishedId(versions.published_version_id);
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : "Failed to load versions");
    } finally {
      setLoading(false);
    }
  }, [planId]);

  useEffect(() => {
    void load();
  }, [load]);

  const draftFromPublished = async () => {
    setBusy(true);
    try {
      await createPlanVersion(planId, {});
      showToast("Draft version created (copy of current plan prices)", "success");
      await load();
    } catch (e: unknown) {
      showToast(e instanceof Error ? e.message : "Create draft failed", "error");
    } finally {
      setBusy(false);
    }
  };

  const publish = async (row: PlanVersionItem) => {
    if (!window.confirm(`Publish version ${row.version_no}? Existing subscribers stay on their pinned version.`)) {
      return;
    }
    setBusy(true);
    try {
      await publishPlanVersion(planId, row.id);
      showToast("Version published — public catalog updated", "success");
      await load();
    } catch (e: unknown) {
      showToast(e instanceof Error ? e.message : "Publish failed", "error");
    } finally {
      setBusy(false);
    }
  };

  if (loading) return <LoadingState />;

  return (
    <div>
      <PageHeader
        title={plan ? `Plan versions · ${plan.name}` : `Plan #${planId} versions`}
        description="Draft and publish catalog prices (BDT / USD). Freemium plans must use versions — not direct plan edit."
        actions={
          <div className="flex gap-2">
            <Link
              to="/billing/plans"
              className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
            >
              Back to plans
            </Link>
            <button
              type="button"
              disabled={busy}
              className="rounded-lg bg-indigo-600 px-3 py-2 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
              onClick={() => void draftFromPublished()}
            >
              New draft
            </button>
          </div>
        }
      />
      {plan?.code && (
        <p className="mb-4 text-sm text-slate-600">
          Code <span className="font-mono text-xs">{plan.code}</span>
          {publishedId != null && (
            <>
              {" "}
              · live published version id <span className="font-mono text-xs">{publishedId}</span>
            </>
          )}
        </p>
      )}
      {err && <p className="mb-4 text-sm text-red-600">{err}</p>}
      <DataTable
        columns={[
          { key: "no", header: "Version", cell: (v) => v.version_no },
          { key: "name", header: "Display name", cell: (v) => v.display_name },
          {
            key: "status",
            header: "Status",
            cell: (v) => <StatusBadge variant={versionVariant(v.status)}>{v.status}</StatusBadge>,
          },
          { key: "users", header: "Max users", cell: (v) => v.max_users },
          {
            key: "bdt",
            header: "BDT / mo",
            cell: (v) => (v.price_monthly_bdt != null ? String(v.price_monthly_bdt) : "—"),
          },
          {
            key: "usd",
            header: "USD / mo",
            cell: (v) => (v.price_monthly_usd != null ? String(v.price_monthly_usd) : "—"),
          },
          { key: "pub", header: "Published", cell: (v) => formatDateTime(v.published_at) },
          {
            key: "actions",
            header: "Actions",
            cell: (v) =>
              v.status === "draft" ? (
                <ActionsMenu
                  rowId={v.id}
                  openId={openId}
                  onOpenChange={setOpenId}
                  actions={[
                    {
                      label: busy ? "Working…" : "Publish",
                      onClick: () => void publish(v),
                      disabled: busy,
                    },
                  ]}
                />
              ) : (
                <span className="text-xs text-slate-400">
                  {v.id === publishedId ? "Live" : "—"}
                </span>
              ),
          },
        ]}
        rows={items}
        rowKey={(v) => v.id}
        emptyMessage="No versions yet. Click New draft to create the first one."
      />
    </div>
  );
}

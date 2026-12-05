import { useEffect, useState } from "react";
import { api } from "@/api/client";
import type { ExternalPrincipalAdminRow } from "@/types/externalAccess";
import { AppPageHeader } from "@/components/app/AppPageHeader";
import { Button } from "@/components/ui/button";
import { ExternalAccessInviteModal } from "@/components/external-access/ExternalAccessInviteModal";
import { ExternalFinancierAccessEditModal } from "@/components/external-access/ExternalFinancierAccessEditModal";
import { ExternalAccessStatusBadge } from "@/components/external-access/ExternalAccessStatusBadge";
import {
  listPageErrorClass,
  listPageRootClass,
  listPageTableCardClass,
  listTableBaseClass,
  listTableTdClass,
  listTableTdPrimaryClass,
  listTableThClass,
  listTableThRightClass,
  listTableTheadClass,
  listTableTrClass,
} from "@/components/app/listPageLayout";
import { SettingsActionsMenu } from "@/pages/settings/components/SettingsActionsMenu";
import { SettingsPageSkeleton } from "@/pages/settings/components/SettingsPageSkeleton";
import { SettingsTableEmpty } from "@/pages/settings/components/SettingsTableEmpty";
import { ExternalAccessSubNav } from "./ExternalAccessSubNav";

const SCOPE_OPTIONS = [
  { value: "tenant_summary", label: "tenant_summary" },
  { value: "orders_and_pipeline", label: "orders_and_pipeline" },
  { value: "financial_summary", label: "financial_summary" },
  { value: "credit_monitoring", label: "credit_monitoring" },
  { value: "full_financier_portal", label: "full_financier_portal" },
] as const;

const FINANCIER_ROLE_OPTIONS = [
  { value: "financier_viewer", label: "financier_viewer" },
  { value: "financier_analyst", label: "financier_analyst" },
] as const;

export function ExternalFinancierAccessPage() {
  const [rows, setRows] = useState<ExternalPrincipalAdminRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [inviteOpen, setInviteOpen] = useState(false);
  const [editingRow, setEditingRow] = useState<ExternalPrincipalAdminRow | null>(null);
  const [tokenMsg, setTokenMsg] = useState("");
  const [openActionsId, setOpenActionsId] = useState<string | number | null>(null);
  const [financierPrincipals, setFinancierPrincipals] = useState<
    { id: number; full_name: string | null; email: string | null }[]
  >([]);
  const [financierPrincipalsLoading, setFinancierPrincipalsLoading] = useState(false);

  async function load() {
    try {
      const r = await api.listExternalFinancierPrincipals({ limit: 100 });
      setRows(r.items);
      setErr("");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed");
    } finally {
      setLoading(false);
    }
  }

  async function loadFinancierParties() {
    setFinancierPrincipalsLoading(true);
    try {
      const list = await api.listFinancierPrincipalsForFacility();
      setFinancierPrincipals(list);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load financier parties");
      setFinancierPrincipals([]);
    } finally {
      setFinancierPrincipalsLoading(false);
    }
  }

  useEffect(() => {
    void load();
  }, []);

  useEffect(() => {
    if (inviteOpen || editingRow) void loadFinancierParties();
  }, [inviteOpen, editingRow]);

  return (
    <div className={listPageRootClass}>
      <AppPageHeader title="Financier portal access" description="Invite banks / lenders with scoped visibility." />
      <ExternalAccessSubNav />
      {err ? <div className={listPageErrorClass}>{err}</div> : null}
      {tokenMsg ? <div className="rounded-lg border border-status-info/30 bg-status-info-subtle p-3 text-sm">{tokenMsg}</div> : null}
      <div className="flex flex-wrap gap-2">
        <Button type="button" onClick={() => setInviteOpen(true)}>
          Invite financier
        </Button>
      </div>
      <p className="text-xs text-text-muted">
        For credit-line and loan portfolio views, choose scope <code>credit_monitoring</code> or higher in the invite form and link
        the same <strong>financier party</strong> you use on facilities.
      </p>
      {loading ? (
        <SettingsPageSkeleton rows={4} />
      ) : (
        <div className={listPageTableCardClass}>
          <div className="overflow-x-auto">
            <table className={`${listTableBaseClass} min-w-[40rem]`}>
              <thead className={listTableTheadClass}>
                <tr>
                  <th className={listTableThClass}>Email</th>
                  <th className={listTableThClass}>Scope</th>
                  <th className={listTableThClass}>Roles</th>
                  <th className={listTableThClass}>Status</th>
                  <th className={listTableThRightClass}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {rows.length === 0 ? <SettingsTableEmpty colSpan={5} message="No financier portal users yet." /> : null}
                {rows.map((r) => (
                  <tr key={r.id} className={listTableTrClass}>
                    <td className={listTableTdPrimaryClass}>{r.email}</td>
                    <td className={`${listTableTdClass} text-xs`}>{r.access_scope ?? "—"}</td>
                    <td className={`${listTableTdClass} text-xs`}>{r.role_codes.join(", ")}</td>
                    <td className={listTableTdClass}>
                      <ExternalAccessStatusBadge variant={r.is_active ? "active" : "inactive"}>
                        {r.is_active ? "Active" : "Inactive"}
                      </ExternalAccessStatusBadge>
                    </td>
                    <td className={`${listTableTdClass} text-right whitespace-nowrap`}>
                      <SettingsActionsMenu
                        rowId={r.id}
                        openId={openActionsId}
                        onOpenChange={setOpenActionsId}
                        items={[
                          { key: "edit", label: "Edit access", onClick: () => setEditingRow(r) },
                          {
                            key: "toggle",
                            label: r.is_active ? "Deactivate" : "Reactivate",
                            danger: r.is_active,
                            onClick: async () => {
                              try {
                                if (r.is_active) await api.deactivateExternalPrincipal(r.id);
                                else await api.reactivateExternalPrincipal(r.id);
                                await load();
                              } catch (e) {
                                setErr(e instanceof Error ? e.message : "Failed");
                              }
                            },
                          },
                        ]}
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
      {inviteOpen ? (
        <ExternalAccessInviteModal
          title="Invite financier user"
          onClose={() => setInviteOpen(false)}
          financierInvite={{
            principals: financierPrincipals,
            principalsLoading: financierPrincipalsLoading,
            scopeOptions: [...SCOPE_OPTIONS],
            roleOptions: [...FINANCIER_ROLE_OPTIONS],
          }}
          onSubmit={async ({ email, full_name, role_code, access_scope, financier_party_id }) => {
            const res = await api.inviteExternalFinancier({
              email,
              full_name,
              role_codes: [role_code ?? "financier_viewer"],
              access_scope: access_scope ?? "orders_and_pipeline",
              financier_party_id: financier_party_id ?? null,
            });
            if (res.invite_email_sent) setTokenMsg(res.message || `Invitation email sent to ${email}.`);
            else if (res.invite_token)
              setTokenMsg(`Invitation created. Email failed, so share token manually: ${res.invite_token}`);
            else setTokenMsg(res.message || "Invitation created.");
            await load();
          }}
        />
      ) : null}
      {editingRow ? (
        <ExternalFinancierAccessEditModal
          row={editingRow}
          principals={financierPrincipals}
          principalsLoading={financierPrincipalsLoading}
          scopeOptions={[...SCOPE_OPTIONS]}
          onClose={() => setEditingRow(null)}
          onSubmit={async ({ access_scope, financier_party_id }) => {
            await api.patchExternalFinancierPrincipal(editingRow.id, {
              access_scope,
              financier_party_id,
            });
            setTokenMsg(`Updated financier access for ${editingRow.email}.`);
            await load();
          }}
        />
      ) : null}
    </div>
  );
}

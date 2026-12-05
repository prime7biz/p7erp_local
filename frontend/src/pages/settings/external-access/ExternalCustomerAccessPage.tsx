import { useEffect, useState } from "react";
import { api, type CustomerResponse } from "@/api/client";
import type { ExternalPrincipalAdminRow } from "@/types/externalAccess";
import { AppPageHeader } from "@/components/app/AppPageHeader";
import { Button } from "@/components/ui/button";
import { ExternalAccessInviteModal } from "@/components/external-access/ExternalAccessInviteModal";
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
import { getCustomersCached } from "@/lib/masterData";
import { SettingsActionsMenu } from "@/pages/settings/components/SettingsActionsMenu";
import { SettingsPageSkeleton } from "@/pages/settings/components/SettingsPageSkeleton";
import { SettingsTableEmpty } from "@/pages/settings/components/SettingsTableEmpty";
import { ExternalAccessSubNav } from "./ExternalAccessSubNav";

const CUSTOMER_ROLE_OPTIONS: { value: string; label: string }[] = [
  { value: "customer_viewer", label: "customer_viewer" },
  { value: "customer_collaborator", label: "customer_collaborator" },
];

export function ExternalCustomerAccessPage() {
  const [rows, setRows] = useState<ExternalPrincipalAdminRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [inviteOpen, setInviteOpen] = useState(false);
  const [customers, setCustomers] = useState<CustomerResponse[]>([]);
  const [customersLoading, setCustomersLoading] = useState(true);
  const [tokenMsg, setTokenMsg] = useState("");
  const [openActionsId, setOpenActionsId] = useState<string | number | null>(null);

  async function load() {
    try {
      const r = await api.listExternalCustomerPrincipals({ limit: 100 });
      setRows(r.items);
      setErr("");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed");
    } finally {
      setLoading(false);
    }
  }

  async function loadCustomers() {
    setCustomersLoading(true);
    try {
      const list = await getCustomersCached();
      setCustomers(list);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load customers");
      setCustomers([]);
    } finally {
      setCustomersLoading(false);
    }
  }

  useEffect(() => {
    void load();
    void loadCustomers();
  }, []);

  return (
    <div className={listPageRootClass}>
      <AppPageHeader title="Customer portal access" description="Invite buyers; map them to customer master records." />
      <ExternalAccessSubNav />
      {err ? <div className={listPageErrorClass}>{err}</div> : null}
      {tokenMsg ? <div className="rounded-lg border border-status-info/30 bg-status-info-subtle p-3 text-sm">{tokenMsg}</div> : null}
      <div className="flex flex-wrap gap-2">
        <Button type="button" onClick={() => setInviteOpen(true)}>
          Invite customer
        </Button>
      </div>
      {loading ? (
        <SettingsPageSkeleton rows={4} />
      ) : (
        <div className={listPageTableCardClass}>
          <div className="overflow-x-auto">
            <table className={`${listTableBaseClass} min-w-[40rem]`}>
              <thead className={listTableTheadClass}>
                <tr>
                  <th className={listTableThClass}>Email</th>
                  <th className={listTableThClass}>Name</th>
                  <th className={listTableThClass}>Roles</th>
                  <th className={listTableThClass}>Status</th>
                  <th className={listTableThRightClass}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {rows.length === 0 ? <SettingsTableEmpty colSpan={5} message="No customer portal users yet." /> : null}
                {rows.map((r) => (
                  <tr key={r.id} className={listTableTrClass}>
                    <td className={listTableTdPrimaryClass}>{r.email}</td>
                    <td className={listTableTdClass}>{r.full_name}</td>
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
          title="Invite customer user"
          onClose={() => setInviteOpen(false)}
          customers={customers}
          customersLoading={customersLoading}
          roleOptions={CUSTOMER_ROLE_OPTIONS}
          onSubmit={async ({ email, full_name, customer_id, role_code }) => {
            if (customer_id == null || customer_id < 1) {
              throw new Error("Select a customer");
            }
            const res = await api.inviteExternalCustomer({
              email,
              full_name,
              role_codes: [role_code ?? "customer_viewer"],
              customer_ids: [customer_id],
            });
            if (res.invite_email_sent) setTokenMsg(res.message || `Invitation email sent to ${email}.`);
            else if (res.invite_token)
              setTokenMsg(`Invitation created. Email failed, so share token manually: ${res.invite_token}`);
            else setTokenMsg(res.message || "Invitation created.");
            await load();
          }}
        />
      ) : null}
    </div>
  );
}

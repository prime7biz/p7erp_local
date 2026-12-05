import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { toast } from "sonner";
import { api } from "@/api/client";
import type { ExternalPrincipalAdminRow } from "@/types/externalAccess";
import { AppPageHeader } from "@/components/app/AppPageHeader";
import { Button } from "@/components/ui/button";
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
import { logApiError } from "@/utils/logApiError";
import { getVendorsCached } from "@/lib/masterData";
import { SettingsActionsMenu } from "@/pages/settings/components/SettingsActionsMenu";
import { SettingsPageSkeleton } from "@/pages/settings/components/SettingsPageSkeleton";
import { SettingsTableEmpty } from "@/pages/settings/components/SettingsTableEmpty";
import { ExternalAccessSubNav } from "./ExternalAccessSubNav";

const inputClass = "mt-1 w-full rounded-lg border border-border-strong px-2.5 py-1.5 text-sm";

type VendorOption = { id: number; name: string };

function VendorPicker({
  vendors,
  selected,
  onChange,
}: {
  vendors: VendorOption[];
  selected: number[];
  onChange: (ids: number[]) => void;
}) {
  const [q, setQ] = useState("");
  const shown = vendors.filter((v) => v.name.toLowerCase().includes(q.trim().toLowerCase())).slice(0, 50);
  return (
    <div>
      <input aria-label="Search vendors" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search vendors…" className={inputClass} />
      <ul className="mt-1 max-h-40 overflow-y-auto rounded-lg border border-border p-1 text-sm">
        {shown.map((v) => (
          <li key={v.id}>
            <label className="flex items-center gap-2 rounded px-1.5 py-1 hover:bg-surface-subtle">
              <input
                type="checkbox"
                checked={selected.includes(v.id)}
                onChange={(e) => onChange(e.target.checked ? [...selected, v.id] : selected.filter((x) => x !== v.id))}
              />
              {v.name}
            </label>
          </li>
        ))}
        {shown.length === 0 ? <li className="px-1.5 py-1 text-text-muted">No vendors match.</li> : null}
      </ul>
    </div>
  );
}

function ModalShell({ title, onClose, children }: { title: string; onClose: () => void; children: React.ReactNode }) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" role="dialog" aria-modal aria-label={title} onClick={onClose}>
      <div className="w-full max-w-lg rounded-2xl border border-border bg-surface-raised p-6 shadow-lg" onClick={(e) => e.stopPropagation()}>
        <h2 className="text-lg font-semibold text-text-primary">{title}</h2>
        {children}
      </div>
    </div>
  );
}

function SupplierInviteModal({
  vendors,
  onClose,
  onSubmit,
}: {
  vendors: VendorOption[];
  onClose: () => void;
  onSubmit: (data: { email: string; full_name: string; vendor_ids: number[] }) => Promise<void>;
}) {
  const [form, setForm] = useState({ email: "", full_name: "", vendor_ids: [] as number[] });
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!form.email.trim() || !form.full_name.trim() || form.vendor_ids.length === 0) {
      toast.error("Enter email and name, and choose at least one vendor");
      return;
    }
    setBusy(true);
    try {
      await onSubmit({ email: form.email.trim(), full_name: form.full_name.trim(), vendor_ids: form.vendor_ids });
      onClose();
    } catch (e2) {
      toast.error(e2 instanceof Error ? e2.message : "Invite failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <ModalShell title="Invite a supplier user" onClose={onClose}>
      <form onSubmit={submit} className="mt-4 space-y-3">
        <div>
          <label htmlFor="sup-email" className="text-xs font-medium text-text-muted">Email</label>
          <input id="sup-email" type="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} className={inputClass} />
        </div>
        <div>
          <label htmlFor="sup-name" className="text-xs font-medium text-text-muted">Full name</label>
          <input id="sup-name" required maxLength={255} value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} className={inputClass} />
        </div>
        <div>
          <p className="text-xs font-medium text-text-muted">Vendors this person may see ({form.vendor_ids.length} selected)</p>
          <VendorPicker vendors={vendors} selected={form.vendor_ids} onChange={(ids) => setForm({ ...form, vendor_ids: ids })} />
        </div>
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
          <Button type="submit" disabled={busy}>{busy ? "Sending…" : "Send invitation"}</Button>
        </div>
      </form>
    </ModalShell>
  );
}

function SupplierVendorsModal({
  vendors,
  initial,
  email,
  onClose,
  onSubmit,
}: {
  vendors: VendorOption[];
  initial: number[];
  email: string;
  onClose: () => void;
  onSubmit: (ids: number[]) => Promise<void>;
}) {
  const [ids, setIds] = useState<number[]>(initial);
  const [busy, setBusy] = useState(false);
  return (
    <ModalShell title="Change vendors" onClose={onClose}>
      <p className="mt-1 text-sm text-text-muted">{email}</p>
      <div className="mt-4 space-y-3">
        <p className="text-xs font-medium text-text-muted">Vendors this person may see ({ids.length} selected)</p>
        <VendorPicker vendors={vendors} selected={ids} onChange={setIds} />
        <div className="flex justify-end gap-2 pt-2">
          <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
          <Button
            type="button"
            disabled={busy || ids.length === 0}
            onClick={async () => {
              setBusy(true);
              try {
                await onSubmit(ids);
                onClose();
              } catch (e) {
                toast.error(e instanceof Error ? e.message : "Update failed");
              } finally {
                setBusy(false);
              }
            }}
          >
            {busy ? "Saving…" : "Save"}
          </Button>
        </div>
      </div>
    </ModalShell>
  );
}

export function ExternalSupplierAccessPage() {
  const [rows, setRows] = useState<ExternalPrincipalAdminRow[]>([]);
  const [vendors, setVendors] = useState<VendorOption[]>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");
  const [openId, setOpenId] = useState<string | number | null>(null);
  const [inviteOpen, setInviteOpen] = useState(false);
  const [editing, setEditing] = useState<ExternalPrincipalAdminRow | null>(null);
  const [tokenMsg, setTokenMsg] = useState("");

  const load = useCallback(async () => {
    try {
      setRows((await api.listExternalSupplierPrincipals()).items);
      setErr("");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to load supplier users");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
    getVendorsCached({ is_active: true })
      .then((list) => setVendors(list.map((v) => ({ id: v.id, name: v.name }))))
      .catch((e) => logApiError("ExternalSupplierAccessPage.vendors", e));
  }, [load]);

  const vendorName = useMemo(() => new Map(vendors.map((v) => [v.id, v.name])), [vendors]);

  return (
    <div className={listPageRootClass}>
      <AppPageHeader
        title="Supplier portal access"
        description="Invite people at your fabric, trims and service suppliers. They see only purchase orders for the vendors you link, can confirm them and give ship dates."
      />
      <ExternalAccessSubNav />
      {err ? <div className={listPageErrorClass}>{err}</div> : null}
      {tokenMsg ? <div className="break-all rounded-lg border border-status-info/30 bg-status-info-subtle p-3 text-sm">{tokenMsg}</div> : null}
      <div className="flex flex-wrap gap-2">
        <Button type="button" onClick={() => setInviteOpen(true)}>Invite supplier user</Button>
      </div>

      {loading ? (
        <SettingsPageSkeleton rows={4} />
      ) : (
        <div className={listPageTableCardClass}>
          <div className="overflow-x-auto">
            <table className={`${listTableBaseClass} min-w-[44rem]`}>
              <thead className={listTableTheadClass}>
                <tr>
                  <th className={listTableThClass}>Email</th>
                  <th className={listTableThClass}>Name</th>
                  <th className={listTableThClass}>Vendors</th>
                  <th className={listTableThClass}>Last login</th>
                  <th className={listTableThClass}>Status</th>
                  <th className={listTableThRightClass}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {rows.length === 0 ? <SettingsTableEmpty colSpan={6} message="No supplier users yet." /> : null}
                {rows.map((r) => (
                  <tr key={r.id} className={listTableTrClass}>
                    <td className={listTableTdPrimaryClass}>{r.email}</td>
                    <td className={listTableTdClass}>{r.full_name}</td>
                    <td className={`${listTableTdClass} text-xs`}>
                      {(r.vendor_ids ?? []).map((id) => vendorName.get(id) ?? `#${id}`).join(", ") || "—"}
                    </td>
                    <td className={`${listTableTdClass} text-xs`}>
                      {r.last_login_at ? new Date(`${r.last_login_at}Z`).toLocaleString() : "Never"}
                    </td>
                    <td className={listTableTdClass}>
                      <ExternalAccessStatusBadge variant={r.is_active ? "active" : "inactive"}>{r.is_active ? "Active" : "Inactive"}</ExternalAccessStatusBadge>
                    </td>
                    <td className={`${listTableTdClass} text-right whitespace-nowrap`}>
                      <SettingsActionsMenu
                        rowId={r.id}
                        openId={openId}
                        onOpenChange={setOpenId}
                        items={[
                          { key: "vendors", label: "Change vendors", onClick: () => setEditing(r) },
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
                                toast.error(e instanceof Error ? e.message : "Failed");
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
        <SupplierInviteModal
          vendors={vendors}
          onClose={() => setInviteOpen(false)}
          onSubmit={async (data) => {
            const res = await api.inviteExternalSupplier(data);
            if (res.invite_email_sent) setTokenMsg(res.message || `Invitation email sent to ${data.email}.`);
            else if (res.invite_token)
              setTokenMsg(`Invitation created. Email failed, so share this link: ${window.location.origin}/portal/supplier/accept-invite?token=${encodeURIComponent(res.invite_token)}`);
            else setTokenMsg(res.message || "Invitation created.");
            await load();
          }}
        />
      ) : null}
      {editing ? (
        <SupplierVendorsModal
          vendors={vendors}
          initial={editing.vendor_ids ?? []}
          email={editing.email}
          onClose={() => setEditing(null)}
          onSubmit={async (ids) => {
            await api.patchExternalSupplierPrincipal(editing.id, { vendor_ids: ids });
            toast.success("Vendors updated");
            await load();
          }}
        />
      ) : null}
    </div>
  );
}

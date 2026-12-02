import { useEffect, useState } from "react";
import {
  listPlatformAdmins,
  createPlatformAdmin,
  patchPlatformAdmin,
  deletePlatformAdmin,
  resetPlatformAdminMfa,
  type PlatformAdminItem,
} from "@/api/client";
import { PageHeader } from "@/components/ui/PageHeader";
import { DataTable } from "@/components/ui/DataTable";
import { SideDrawer } from "@/components/ui/SideDrawer";
import { useToast } from "@/context/ToastContext";
import { LoadingState } from "@/components/ui/LoadingState";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { Modal } from "@/components/ui/Modal";
import { ActionsMenu } from "@/components/ui/ActionsMenu";
import { ADMIN_ROLES, adminRoleLabel, isCurrentAdminRole } from "@/auth/roles";

function roleBadge(role: string) {
  const r = role.toLowerCase();
  if (r === "super_admin") return "bg-violet-100 text-violet-900";
  if (r === "developer") return "bg-indigo-100 text-indigo-900";
  if (r === "accounts" || r === "billing_admin") return "bg-amber-100 text-amber-900";
  if (r === "support_engineer" || r === "support_agent") return "bg-sky-100 text-sky-900";
  if (r === "sales") return "bg-emerald-100 text-emerald-900";
  return "bg-slate-100 text-slate-700";
}

export function AdminUsersPage() {
  const { showToast } = useToast();
  const [items, setItems] = useState<PlatformAdminItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const [drawer, setDrawer] = useState(false);
  const [form, setForm] = useState({ username: "", email: "", password: "", role: "support_engineer" });
  const [roleEdit, setRoleEdit] = useState<{ id: number; username: string; role: string } | null>(null);
  const [openId, setOpenId] = useState<string | number | null>(null);
  const [deactivateId, setDeactivateId] = useState<number | null>(null);

  function load() {
    setErr(null);
    listPlatformAdmins()
      .then((r) => setItems(r.items ?? []))
      .catch((e: unknown) => setErr(e instanceof Error ? e.message : "Failed to load"))
      .finally(() => setLoading(false));
  }

  useEffect(() => {
    load();
  }, []);

  async function create() {
    try {
      await createPlatformAdmin({
        username: form.username.trim(),
        email: form.email.trim(),
        password: form.password,
        role: form.role,
      });
      showToast("Admin created", "success");
      setDrawer(false);
      setForm({ username: "", email: "", password: "", role: "support_engineer" });
      load();
    } catch (e: unknown) {
      showToast(e instanceof Error ? e.message : "Failed", "error");
    }
  }

  if (loading && items.length === 0) return <LoadingState />;

  return (
    <div>
      <PageHeader
        title="Platform admins"
        description="Users who can access this console (super admin only)."
        actions={
          <button type="button" onClick={() => setDrawer(true)} className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white">
            New admin
          </button>
        }
      />
      {err && <p className="text-sm text-red-600 mb-4">{err}</p>}

      <DataTable
        columns={[
          { key: "id", header: "ID", cell: (a) => a.id },
          { key: "u", header: "Username", cell: (a) => a.username },
          { key: "e", header: "Email", cell: (a) => a.email },
          {
            key: "r",
            header: "Role",
            cell: (a) => (
              <span className={`inline-flex rounded-full px-2 py-0.5 text-xs font-medium ${roleBadge(a.role)}`}>
                {adminRoleLabel(a.role)}
              </span>
            ),
          },
          {
            key: "a",
            header: "Active",
            cell: (a) => (
              <span className={`inline-flex rounded-full px-2 py-0.5 text-xs font-medium ${a.is_active ? "bg-emerald-100 text-emerald-800" : "bg-slate-200 text-slate-700"}`}>
                {a.is_active ? "Yes" : "No"}
              </span>
            ),
          },
          {
            key: "mfa",
            header: "2FA",
            cell: (a) => (
              <span className={`inline-flex rounded-full px-2 py-0.5 text-xs font-medium ${a.totp_enabled ? "bg-emerald-100 text-emerald-800" : "bg-slate-200 text-slate-700"}`}>
                {a.totp_enabled ? "On" : "Off"}
              </span>
            ),
          },
          {
            key: "x",
            header: "Actions",
            cell: (a) => (
              <ActionsMenu
                rowId={a.id}
                openId={openId}
                onOpenChange={setOpenId}
                actions={[
                  { label: "Change role", onClick: () => setRoleEdit({ id: a.id, username: a.username, role: a.role }) },
                  {
                    label: a.is_active ? "Set inactive" : "Set active",
                    onClick: () =>
                      void patchPlatformAdmin(a.id, { is_active: !a.is_active })
                        .then(() => {
                          showToast("Updated", "success");
                          load();
                        })
                        .catch((e: unknown) => showToast(e instanceof Error ? e.message : "Failed", "error")),
                  },
                  ...(a.totp_enabled
                    ? [
                        {
                          label: "Reset 2FA",
                          onClick: () => {
                            if (!window.confirm(`Remove ${a.username}'s authenticator? They must set it up again.`)) return;
                            resetPlatformAdminMfa(a.id)
                              .then(() => {
                                showToast("Two-factor reset", "success");
                                load();
                              })
                              .catch((e: unknown) => showToast(e instanceof Error ? e.message : "Failed", "error"));
                          },
                        },
                      ]
                    : []),
                  { label: "Deactivate", danger: true, onClick: () => setDeactivateId(a.id) },
                ]}
              />
            ),
          },
        ]}
        rows={items}
        rowKey={(a) => a.id}
        emptyMessage="No platform admins found."
      />

      <SideDrawer open={drawer} onClose={() => setDrawer(false)} title="New platform admin">
        <div className="space-y-3 text-sm">
          <div>
            <label className="block text-xs text-slate-500">Username</label>
            <input className="mt-1 w-full rounded border px-2 py-1" value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} />
          </div>
          <div>
            <label className="block text-xs text-slate-500">Email</label>
            <input className="mt-1 w-full rounded border px-2 py-1" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
          </div>
          <div>
            <label className="block text-xs text-slate-500">Password (min 10 chars)</label>
            <input type="password" className="mt-1 w-full rounded border px-2 py-1" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
          </div>
          <div>
            <label className="block text-xs text-slate-500">Role</label>
            <select className="mt-1 w-full rounded border px-2 py-1" value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
              {ADMIN_ROLES.map((r) => (
                <option key={r.value} value={r.value}>
                  {r.label}
                </option>
              ))}
            </select>
          </div>
          <button type="button" onClick={create} className="w-full rounded-lg bg-indigo-600 py-2 text-white font-semibold">
            Create
          </button>
        </div>
      </SideDrawer>

      <Modal open={roleEdit != null} onClose={() => setRoleEdit(null)} title="Change role" size="sm">
        {roleEdit && (
          <div className="space-y-3 text-sm">
            <p className="text-slate-600">{roleEdit.username}</p>
            <select
              className="w-full rounded border px-2 py-1"
              value={roleEdit.role}
              onChange={(e) => setRoleEdit({ ...roleEdit, role: e.target.value })}
            >
              {!isCurrentAdminRole(roleEdit.role) && (
                <option value={roleEdit.role}>{adminRoleLabel(roleEdit.role)}</option>
              )}
              {ADMIN_ROLES.map((r) => (
                <option key={r.value} value={r.value}>
                  {r.label}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="w-full rounded-lg bg-indigo-600 py-2 font-semibold text-white"
              onClick={() => {
                const target = roleEdit;
                patchPlatformAdmin(target.id, { role: target.role })
                  .then(() => {
                    showToast("Updated", "success");
                    setRoleEdit(null);
                    load();
                  })
                  .catch((e: unknown) => showToast(e instanceof Error ? e.message : "Failed", "error"));
              }}
            >
              Save role
            </button>
          </div>
        )}
      </Modal>

      <ConfirmDialog
        open={deactivateId != null}
        onClose={() => setDeactivateId(null)}
        onConfirm={async () => {
          if (deactivateId == null) return;
          const id = deactivateId;
          setDeactivateId(null);
          await deletePlatformAdmin(id);
          showToast("Deactivated", "success");
          load();
        }}
        title="Deactivate admin?"
        message="This sets is_active to false for this platform admin."
        danger
      />
    </div>
  );
}

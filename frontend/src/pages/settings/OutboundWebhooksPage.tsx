/**
 * Admin UI to register outbound webhook URLs (flag outbound_webhooks_v1).
 */
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "@/api/client";
import type { OutboundWebhookEndpoint } from "@/api/models";
import { AppPageHeader } from "@/components/app/AppPageHeader";
import {
  listPageRootClass,
  listPageTableCardClass,
  listTableBaseClass,
  listTableTdClass,
  listTableTdPrimaryClass,
  listTableThClass,
  listTableTheadClass,
  listTableTrClass,
} from "@/components/app/listPageLayout";
import { SettingsPageSkeleton } from "./components/SettingsPageSkeleton";
import { SettingsTableEmpty } from "./components/SettingsTableEmpty";
import { useAuth } from "@/context/AuthContext";
import { logApiError } from "@/utils/logApiError";

const DEFAULT_EVENTS = ["order.confirmed", "bom.frozen", "po.issued", "grn.posted", "voucher.posted", "shipment.dispatched"];

export function OutboundWebhooksPage() {
  const { me } = useAuth();
  const flagOn = me?.feature_flags?.outbound_webhooks_v1 === true;
  const [rows, setRows] = useState<OutboundWebhookEndpoint[]>([]);
  const [loading, setLoading] = useState(true);
  const [name, setName] = useState("Primary hook");
  const [url, setUrl] = useState("https://");
  const [secret, setSecret] = useState("");
  const [events, setEvents] = useState("bom.frozen,order.confirmed");
  const [error, setError] = useState("");
  const [createdSecret, setCreatedSecret] = useState("");

  const load = () => {
    if (!flagOn) return;
    api
      .listOutboundWebhooks()
      .then(setRows)
      .catch((e) => {
        logApiError("OutboundWebhooksPage.list", e);
        setError((e as Error).message);
      })
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [flagOn]);

  if (!flagOn) {
    return (
      <div className={listPageRootClass}>
        <AppPageHeader
          title="Outbound webhooks"
          description="Company switch outbound_webhooks_v1 is off. Enable it under Configuration (More features), then register HTTPS endpoints here."
        />
        <Link to="/app/settings/config" className="text-sm text-brand-primary hover:underline">
          Open Configuration
        </Link>
      </div>
    );
  }

  const create = async () => {
    setError("");
    setCreatedSecret("");
    try {
      const allowlist = events
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      const row = await api.createOutboundWebhook({
        name: name.trim(),
        target_url: url.trim(),
        event_allowlist: allowlist,
        secret: secret.trim() || undefined,
      });
      if (row.secret) setCreatedSecret(row.secret);
      setSecret("");
      load();
    } catch (e) {
      logApiError("OutboundWebhooksPage.create", e);
      setError((e as Error).message);
    }
  };

  return (
    <div className={listPageRootClass}>
      <AppPageHeader
        title="Outbound webhooks"
        description="HMAC-signed HTTP callbacks for selected ERP events. Deliveries retry via Celery when the worker is running."
        actions={
          <Link to="/integrations" className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-surface-subtle">
            Public event catalog
          </Link>
        }
      />
      {error ? <p className="text-sm text-status-danger-foreground">{error}</p> : null}
      {createdSecret ? (
        <p className="rounded-lg border border-border bg-surface-subtle px-3 py-2 text-sm">
          Save this signing secret now: <code className="font-mono">{createdSecret}</code>
        </p>
      ) : null}

      <section className="rounded-xl border border-border bg-surface-raised p-4 space-y-3 max-w-2xl">
        <h2 className="font-semibold text-text-primary">Register endpoint</h2>
        <input
          className="w-full rounded-lg border border-border px-3 py-2 text-sm"
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="Name"
        />
        <input
          className="w-full rounded-lg border border-border px-3 py-2 text-sm"
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          placeholder="https://example.com/hooks/prime7"
        />
        <input
          className="w-full rounded-lg border border-border px-3 py-2 text-sm"
          value={events}
          onChange={(e) => setEvents(e.target.value)}
          placeholder={DEFAULT_EVENTS.join(",")}
        />
        <input
          className="w-full rounded-lg border border-border px-3 py-2 text-sm"
          value={secret}
          onChange={(e) => setSecret(e.target.value)}
          placeholder="Optional secret (auto-generated if blank)"
        />
        <button
          type="button"
          onClick={() => void create()}
          className="rounded-lg bg-brand-primary px-4 py-2 text-sm font-semibold text-brand-primary-foreground"
        >
          Save webhook
        </button>
      </section>

      {loading ? (
        <SettingsPageSkeleton rows={3} />
      ) : (
        <div className={listPageTableCardClass}>
          <div className="overflow-x-auto">
            <table className={`${listTableBaseClass} min-w-[40rem]`}>
              <thead className={listTableTheadClass}>
                <tr>
                  <th className={listTableThClass}>Name</th>
                  <th className={listTableThClass}>URL</th>
                  <th className={listTableThClass}>Events</th>
                  <th className={listTableThClass}>Active</th>
                </tr>
              </thead>
              <tbody>
                {rows.length === 0 ? <SettingsTableEmpty colSpan={4} message="No endpoints yet." /> : null}
                {rows.map((row) => (
                  <tr key={row.id} className={listTableTrClass}>
                    <td className={listTableTdPrimaryClass}>{row.name}</td>
                    <td className={`${listTableTdClass} font-mono text-xs`}>{row.target_url}</td>
                    <td className={listTableTdClass}>{(row.event_allowlist || []).join(", ")}</td>
                    <td className={listTableTdClass}>{row.is_active ? "Yes" : "No"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}

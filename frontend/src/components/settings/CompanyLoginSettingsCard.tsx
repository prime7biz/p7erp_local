import { useEffect, useState } from "react";
import { companyLoginApi, type CompanyLoginSettingsResponse } from "@/api/auth";
import { Button } from "@/components/ui/button";
import { companyLoginBaseDomain, isValidLoginSlugFormat, normalizeLoginSlug } from "@/lib/companyLogin";
import { logApiError } from "@/utils/logApiError";

/**
 * Minimal Settings card: show / rename the tenant company login URL when the
 * server kill-switch is enabled. Hidden entirely when `enabled: false`.
 */
export function CompanyLoginSettingsCard() {
  const [data, setData] = useState<CompanyLoginSettingsResponse | null>(null);
  const [slug, setSlug] = useState("");
  const [err, setErr] = useState("");
  const [ok, setOk] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const base = companyLoginBaseDomain();

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    companyLoginApi
      .getCompanyLoginSettings()
      .then((res) => {
        if (cancelled) return;
        setData(res);
        setSlug(res.login_subdomain || "");
        setErr("");
      })
      .catch((e) => {
        logApiError("CompanyLoginSettingsCard.load", e);
        if (!cancelled) {
          // 403/404 → hide quietly (not admin, or feature unavailable).
          setData(null);
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  if (loading) return null;
  if (!data?.enabled) return null;

  async function save() {
    const next = normalizeLoginSlug(slug);
    if (!isValidLoginSlugFormat(next)) {
      setErr("Use 3–40 letters, numbers, or hyphens.");
      setOk("");
      return;
    }
    setSaving(true);
    setErr("");
    setOk("");
    try {
      const res = await companyLoginApi.updateCompanyLoginSlug(next);
      setData(res);
      setSlug(res.login_subdomain || next);
      setOk("Company login address updated.");
    } catch (e) {
      logApiError("CompanyLoginSettingsCard.save", e);
      setErr(e instanceof Error ? e.message : "Could not update login address");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="rounded-xl border border-border bg-surface-raised p-4 md:col-span-2">
      <p className="font-medium text-text-primary">Company login URL</p>
      <p className="text-sm text-text-muted mt-1">
        Staff can open your personal address instead of the shared Prime7 login page.
      </p>
      {data.host ? (
        <p className="mt-2 text-sm text-text-secondary">
          Current:{" "}
          <a className="text-brand-primary font-mono" href={`https://${data.host}/login`} target="_blank" rel="noreferrer">
            https://{data.host}
          </a>
        </p>
      ) : (
        <p className="mt-2 text-sm text-text-muted">No company address set yet — choose one below.</p>
      )}
      <div className="mt-3 flex flex-col sm:flex-row gap-2 sm:items-center">
        <div className="flex flex-1 items-stretch rounded-md border border-border bg-white">
          <input
            type="text"
            aria-label="Company login subdomain"
            className="min-w-0 flex-1 rounded-l-md px-3 py-2 font-mono text-sm lowercase outline-none"
            value={slug}
            onChange={(e) => setSlug(normalizeLoginSlug(e.target.value))}
          />
          <span className="inline-flex items-center border-l border-border px-3 text-xs text-text-muted whitespace-nowrap">
            .{base}
          </span>
        </div>
        <Button type="button" size="sm" disabled={saving} onClick={() => void save()}>
          {saving ? "Saving…" : "Save address"}
        </Button>
      </div>
      {err ? <p className="mt-2 text-sm text-status-danger-foreground">{err}</p> : null}
      {ok ? <p className="mt-2 text-sm text-green-700">{ok}</p> : null}
    </div>
  );
}

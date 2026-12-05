import { useEffect, useState } from "react";
import { api } from "@/api/client";
import {
  createOffboardingRequest,
  listOffboardingRequests,
  type OffboardingRequestRow,
} from "@/api/freemium";
import { PasswordFieldInput } from "@/components/auth/PasswordFieldInput";
import { logApiError } from "@/utils/logApiError";

/** Ask to close the company. Needs password + the typed company code. Staff review it. */
export function OffboardingRequestCard() {
  const [companyCode, setCompanyCode] = useState<string | null>(null);
  const [typedCode, setTypedCode] = useState("");
  const [password, setPassword] = useState("");
  const [reason, setReason] = useState("");
  const [requests, setRequests] = useState<OffboardingRequestRow[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");

  useEffect(() => {
    api
      .getTenantMe()
      .then((t) => setCompanyCode(t.company_code ?? null))
      .catch((e) => logApiError("tenant me", e));
    listOffboardingRequests()
      .then(setRequests)
      .catch((e) => logApiError("offboarding requests", e));
  }, []);

  const codeMatches =
    companyCode == null || typedCode.trim().toUpperCase() === companyCode.trim().toUpperCase();
  const canSubmit = Boolean(password) && typedCode.trim().length > 0 && codeMatches && !busy;
  const hasOpen = requests.some((r) => r.status === "pending");

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setInfo("");
    if (!codeMatches) {
      setError("The company code you typed does not match.");
      return;
    }
    setBusy(true);
    try {
      await createOffboardingRequest({
        password,
        company_code: typedCode.trim(),
        reason: reason.trim() || undefined,
      });
      setInfo("Your request was sent. Our team will review it. Nothing is deleted right away.");
      setPassword("");
      setTypedCode("");
      setReason("");
      setRequests(await listOffboardingRequests().catch(() => requests));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not send the request");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="max-w-2xl space-y-3 rounded-lg border border-border bg-surface-raised p-4">
      <h3 className="text-sm font-semibold text-text-primary">Close this company (offboarding request)</h3>
      <p className="text-sm text-text-secondary">
        Export your data first. After approval we keep your data for 90 days so you can still download it.
      </p>
      {hasOpen && (
        <p className="rounded border border-status-warning/30 bg-status-warning-subtle px-3 py-2 text-sm">
          You already have a request waiting for review.
        </p>
      )}
      {error && (
        <div className="rounded border border-status-danger/20 bg-status-danger-subtle px-3 py-2 text-sm text-status-danger-foreground">
          {error}
        </div>
      )}
      {info && <div className="rounded border border-border bg-surface-subtle px-3 py-2 text-sm">{info}</div>}
      <label className="block text-sm space-y-1">
        <span className="text-text-secondary">Type your company code to confirm</span>
        <input
          className="w-full rounded-lg border border-border bg-surface px-3 py-2 font-mono"
          value={typedCode}
          onChange={(e) => setTypedCode(e.target.value)}
          autoComplete="off"
        />
      </label>
      <label className="block text-sm space-y-1">
        <span className="text-text-secondary">Your password</span>
        <PasswordFieldInput
          id="offboarding-password"
          value={password}
          onChange={setPassword}
          autoComplete="current-password"
          inputClassName="w-full py-2 rounded-lg border border-border bg-surface"
        />
      </label>
      <label className="block text-sm space-y-1">
        <span className="text-text-secondary">Reason (optional)</span>
        <textarea
          className="w-full rounded-lg border border-border bg-surface px-3 py-2"
          rows={2}
          maxLength={500}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
        />
      </label>
      <button
        type="submit"
        disabled={!canSubmit || hasOpen}
        className="rounded-lg bg-status-danger px-4 py-2 text-sm font-semibold text-status-danger-foreground disabled:opacity-60"
      >
        {busy ? "Sending..." : "Send offboarding request"}
      </button>
      {requests.length > 0 && (
        <ul className="space-y-1 text-xs text-text-muted">
          {requests.map((r) => (
            <li key={r.id}>
              {r.created_at ? new Date(r.created_at).toLocaleDateString() : `#${r.id}`} - {r.status}
              {r.admin_notes ? ` - ${r.admin_notes}` : ""}
            </li>
          ))}
        </ul>
      )}
    </form>
  );
}

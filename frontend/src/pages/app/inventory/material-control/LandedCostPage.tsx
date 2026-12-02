import { FormEvent, useEffect, useState } from "react";
import { allocateLandedCost, postLandedCost } from "@/api/materialControl";
import { AutofillReviewPanel } from "@/components/ai-extract/AutofillReviewPanel";
import { ExtractionAlertsBanner } from "@/components/ai-extract/ExtractionAlertsBanner";
import { FileImportCard } from "@/components/ai-extract/FileImportCard";
import { useEmbeddedPage } from "@/components/app/embeddedPage";
import { AppPageHeader } from "@/components/app/AppPageHeader";
import { RemoteSearchSelect } from "@/components/app/RemoteSearchSelect";
import { useCommercialDocExtraction } from "@/hooks/useCommercialDocExtraction";
import { fetchChartAccountPage, hydrateChartAccount } from "@/lib/remoteSelectFetchers";
import type { ConflictResolutionChoice, FieldApplyState } from "@/types/extraction";
import { buildLandedCostFieldApplyStates } from "@/utils/extractionHelpers";
import { logApiError } from "@/utils/logApiError";

/** Keep digits and one decimal so extract amounts paste cleanly into freight/duty. */
function normalizeAmountText(raw: string): string {
  const cleaned = raw.replace(/,/g, "").replace(/[^\d.-]/g, "").trim();
  if (!cleaned) return raw.trim();
  const n = Number(cleaned);
  if (!Number.isFinite(n)) return raw.trim();
  return String(n);
}

export function LandedCostPage() {
  const embedded = useEmbeddedPage();
  const [grnId, setGrnId] = useState("");
  const [freight, setFreight] = useState("");
  const [duty, setDuty] = useState("");
  const [creditAccountId, setCreditAccountId] = useState<number | "">("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const freightExtract = useCommercialDocExtraction("shipping");
  const [reviewRows, setReviewRows] = useState<FieldApplyState[]>([]);

  useEffect(() => {
    if (!freightExtract.response) {
      setReviewRows([]);
      return;
    }
    setReviewRows(
      buildLandedCostFieldApplyStates(freightExtract.response, {
        charges: freight,
        duty_amount: duty,
        reference: "",
      }),
    );
    // Only rebuild when a new extract arrives — not on every freight/duty keystroke.
    // eslint-disable-next-line react-hooks/exhaustive-deps -- intentional: response-driven review rebuild
  }, [freightExtract.response]);

  const applyExtractField = (fieldKey: string) => {
    const row = reviewRows.find((r) => r.fieldKey === fieldKey);
    if (!row || row.skipped) return;
    if (row.hasConflict && row.conflictResolution !== "use_extracted" && row.conflictResolution !== "merge") {
      return;
    }
    if (fieldKey === "charges") setFreight(normalizeAmountText(row.extractedValue));
    else if (fieldKey === "duty_amount") setDuty(normalizeAmountText(row.extractedValue));
    // reference is review-only context for the freight bill; form has no matching field.
    setReviewRows((prev) => prev.map((r) => (r.fieldKey === fieldKey ? { ...r, applied: true } : r)));
  };

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const lines: Array<{ cost_kind: string; amount: string }> = [];
      if (freight.trim()) lines.push({ cost_kind: "FREIGHT", amount: freight.trim() });
      if (duty.trim()) lines.push({ cost_kind: "DUTY", amount: duty.trim() });
      if (!lines.length) {
        setError("Enter freight and/or duty amount.");
        return;
      }
      if (!creditAccountId) {
        setError("Pick the account to credit (for example Freight payable).");
        return;
      }
      const doc = await postLandedCost({
        goods_receiving_id: Number(grnId),
        lines,
        request_id: `ui-lc-${Date.now()}`,
      });
      const allocated = await allocateLandedCost(doc.id, Number(creditAccountId));
      setMessage(`Landed cost ${allocated.doc_no} → ${allocated.status} (total ${allocated.total_amount}).`);
    } catch (err) {
      logApiError("LandedCostPage.submit", err);
      setError("Could not allocate landed cost (need material_landed_cost_v1 + open GRN layers).");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      {!embedded ? (
        <AppPageHeader
          title="Landed cost"
          description="Add freight/duty onto GRN FIFO unit costs (lite)"
        />
      ) : null}

      <div className="max-w-xl space-y-3 rounded-xl border border-border bg-surface-raised p-4 shadow-sm">
        <FileImportCard
          title="Extract from freight bill / BL"
          subtitle="Upload a freight invoice or BL. Review amounts, then apply into this draft — nothing is auto-allocated or posted."
          status={freightExtract.status}
          error={freightExtract.error}
          onExtract={freightExtract.extract}
          onClear={() => {
            freightExtract.clear();
            setReviewRows([]);
          }}
        />
        {freightExtract.response ? (
          <ExtractionAlertsBanner alerts={freightExtract.response.alerts} />
        ) : null}
        {reviewRows.length > 0 ? (
          <AutofillReviewPanel
            title="Review freight / duty for this landed-cost draft"
            fields={reviewRows}
            onApply={applyExtractField}
            onApplyAllHigh={() => {
              reviewRows
                .filter(
                  (r) =>
                    (r.fieldKey === "charges" || r.fieldKey === "duty_amount") &&
                    r.confidenceLevel === "high" &&
                    !r.applied &&
                    !r.skipped &&
                    !r.hasConflict,
                )
                .forEach((r) => applyExtractField(r.fieldKey));
            }}
            onSkip={(k) =>
              setReviewRows((prev) => prev.map((r) => (r.fieldKey === k ? { ...r, skipped: true } : r)))
            }
            onResolveConflict={(k, choice: ConflictResolutionChoice) =>
              setReviewRows((prev) =>
                prev.map((r) => (r.fieldKey === k ? { ...r, conflictResolution: choice } : r)),
              )
            }
          />
        ) : null}
      </div>

      <form onSubmit={onSubmit} className="max-w-md space-y-3">
        <label className="block text-sm">
          <span className="text-text-secondary">GRN id</span>
          <input
            className="mt-1 w-full rounded border border-border bg-surface px-2 py-1.5"
            value={grnId}
            onChange={(e) => setGrnId(e.target.value)}
            required
            inputMode="numeric"
          />
        </label>
        <label className="block text-sm">
          <span className="text-text-secondary">Freight amount</span>
          <input
            className="mt-1 w-full rounded border border-border bg-surface px-2 py-1.5"
            value={freight}
            onChange={(e) => setFreight(e.target.value)}
          />
        </label>
        <label className="block text-sm">
          <span className="text-text-secondary">Duty amount</span>
          <input
            className="mt-1 w-full rounded border border-border bg-surface px-2 py-1.5"
            value={duty}
            onChange={(e) => setDuty(e.target.value)}
          />
        </label>
        <label className="block text-sm">
          <span className="text-text-secondary">Credit account (e.g. Freight payable)</span>
          <RemoteSearchSelect
            className="mt-1"
            value={creditAccountId}
            onChange={(next) => setCreditAccountId(next === "" ? "" : Number(next))}
            fetchPage={fetchChartAccountPage}
            hydrateById={hydrateChartAccount}
            placeholder="Select account…"
            aria-label="Credit account"
          />
        </label>
        <button
          type="submit"
          disabled={busy}
          className="rounded bg-brand-primary px-3 py-1.5 text-sm font-medium text-white disabled:opacity-60"
        >
          {busy ? "Allocating…" : "Create & allocate"}
        </button>
      </form>
      {message ? <p className="text-sm text-emerald-700">{message}</p> : null}
      {error ? <p className="text-sm text-red-600">{error}</p> : null}
    </div>
  );
}

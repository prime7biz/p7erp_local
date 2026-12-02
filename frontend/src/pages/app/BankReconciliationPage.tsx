import { FormEvent, useCallback, useEffect, useState } from "react";
import {
  api,
  type BankAccountResponse,
  type BankReconciliationSummaryResponse,
  type BankStatementMatchLogResponse,
  type BankStatementLineCreate,
  type BankStatementLineResponse,
  type PaymentRunResponse,
  type BankReconciliationCreate,
  type BankReconciliationResponse,
} from "@/api/client";
import { useAuth } from "@/context/AuthContext";
import { todayLocalISO } from "@/lib/dates";
import { useLatestRequest } from "@/hooks/useLatestRequest";
import { logApiError } from "@/utils/logApiError";
import { saveBlob } from "@/lib/fileSave";
import { AppPageHeader } from "@/components/app/AppPageHeader";
import { LocalSearchSelect } from "@/components/app/LocalSearchSelect";
import {
  listPageEmptyClass,
  listPageErrorClass,
  listPageFilterBarClass,
  listPageRootClass,
  listPageToolbarButtonClass,
  listTableBaseClass,
  listTableTdClass,
  listTableTdPrimaryClass,
  listTableThClass,
  listTableThRightClass,
  listTableTheadClass,
  listTableTrClass,
} from "@/components/app/listPageLayout";
import { RowActionsMenu, type RowActionItem } from "@/components/app/RowActionsMenu";
import { FinanceFormDrawer, FormSection, ScrollTableCard, SummaryStrip, showingCountLabel } from "@/components/finance/kit";

const fieldClass =
  "w-full rounded-lg border border-border-strong bg-surface-raised px-3 py-2 text-sm text-text-primary focus:border-brand-primary focus:outline-none focus:ring-0";
const labelClass = "mb-1 block text-xs font-medium text-text-muted";

export function BankReconciliationPage() {
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [openActionsId, setOpenActionsId] = useState<number | string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const { me } = useAuth();
  const [accounts, setAccounts] = useState<BankAccountResponse[]>([]);
  const [rows, setRows] = useState<BankReconciliationResponse[]>([]);
  const [selectedReconId, setSelectedReconId] = useState<number | null>(null);
  const [statementLines, setStatementLines] = useState<BankStatementLineResponse[]>([]);
  const [summary, setSummary] = useState<BankReconciliationSummaryResponse | null>(null);
  const [matchLogs, setMatchLogs] = useState<BankStatementMatchLogResponse[]>([]);
  const [paymentRuns, setPaymentRuns] = useState<PaymentRunResponse[]>([]);
  const [csvText, setCsvText] = useState("");
  const [finalizeReason, setFinalizeReason] = useState("");
  const [showFinalizeConfirm, setShowFinalizeConfirm] = useState(false);
  const [canFinalize, setCanFinalize] = useState(false);
  const [lineMatchSelection, setLineMatchSelection] = useState<Record<number, number | "">>({});
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [isFinalizing, setIsFinalizing] = useState(false);
  const [isExporting, setIsExporting] = useState(false);
  const [matchProposals, setMatchProposals] = useState<
    Array<{
      statement_line_id: number;
      payment_run_id: number;
      transaction_date?: string | null;
      description?: string | null;
      line_amount: string;
      run_amount: string;
      day_gap: number;
      amount_delta: string;
    }>
  >([]);
  const [selectedProposalKeys, setSelectedProposalKeys] = useState<Set<string>>(new Set());
  const [proposing, setProposing] = useState(false);
  const [confirmingMatches, setConfirmingMatches] = useState(false);
  const [lineForm, setLineForm] = useState<BankStatementLineCreate>({
    transaction_date: todayLocalISO(),
    description: "",
    reference: "",
    debit_amount: "0",
    credit_amount: "0",
    running_balance: "",
  });
  const [form, setForm] = useState<BankReconciliationCreate>({
    bank_account_id: 0,
    statement_date: todayLocalISO(),
    statement_balance: "0",
    notes: "",
  });
  const selectedReconciliation = rows.find((r) => r.id === selectedReconId) ?? null;

  const loadReconDetails = useCallback(async (reconId: number) => {
    const [lines, s, logs] = await Promise.all([
      api.listBankStatementLines(reconId),
      api.getBankReconciliationSummary(reconId),
      api.listBankStatementMatchLogs(reconId),
    ]);
    setStatementLines(lines);
    setSummary(s);
    setMatchLogs(logs);
  }, []);

  const latest = useLatestRequest();
  const load = useCallback(async () => {
    const token = latest.begin();
    try {
      setSuccess("");
      setError("");
      const bankList = await api.listBankAccounts();
      if (!latest.isCurrent(token)) return;
      setAccounts(bankList);
      const effectiveBankId = form.bank_account_id || bankList[0]?.id;
      if (effectiveBankId) {
        setForm((p) => ({ ...p, bank_account_id: effectiveBankId }));
        const [recs, runs] = await Promise.all([
          api.listBankReconciliations({ bank_account_id: effectiveBankId }),
          api.listPaymentRuns(),
        ]);
        if (!latest.isCurrent(token)) return;
        setRows(recs);
        setPaymentRuns(runs.filter((r) => r.status === "EXECUTED" && r.bank_account_id === effectiveBankId));
        if (recs.length > 0) {
          const firstRec = recs[0];
          if (!firstRec) return;
          setSelectedReconId(firstRec.id);
          await loadReconDetails(firstRec.id);
        } else {
          setSelectedReconId(null);
          setStatementLines([]);
          setSummary(null);
          setMatchLogs([]);
        }
      } else {
        setRows([]);
        setSelectedReconId(null);
        setStatementLines([]);
        setSummary(null);
        setMatchLogs([]);
      }
    } catch (e) {
      if (!latest.isCurrent(token)) return;
      setError((e as Error).message);
    }
  }, [latest, form.bank_account_id, loadReconDetails]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    const loadPermission = async () => {
      if (!me?.user_id) return;
      try {
        const users = await api.listUsers();
        const mine = users.find((u) => u.id === me.user_id);
        const role = (mine?.role_name ?? "").toLowerCase();
        setCanFinalize(role === "admin" || role === "manager");
      } catch (e) {
        logApiError("BankReconciliationPage.loadPermission", e);
        setCanFinalize(false);
      }
    };
    void loadPermission();
  }, [me?.user_id]);

  useEffect(() => {
    if (!success) return;
    const timer = window.setTimeout(() => {
      setSuccess("");
    }, 3500);
    return () => window.clearTimeout(timer);
  }, [success]);

  useEffect(() => {
    if (!error) return;
    const timer = window.setTimeout(() => {
      setError("");
    }, 5000);
    return () => window.clearTimeout(timer);
  }, [error]);

  function selectedStatusLabel() {
    if (!selectedReconciliation) return "No selection";
    if (selectedReconciliation.is_finalized) return "FINALIZED";
    return selectedReconciliation.status || "OPEN";
  }

  function selectedStatusClass() {
    const label = selectedStatusLabel();
    if (label === "FINALIZED") return "bg-surface-subtle text-text-secondary border-border-strong";
    if (label === "MATCHED") return "bg-status-success-subtle text-status-success-foreground border-status-success/30";
    return "bg-status-warning-subtle text-status-warning-foreground border-status-warning/30";
  }

  function openAdd() {
    setFormError(null);
    setDrawerOpen(true);
  }

  function closeDrawer() {
    setDrawerOpen(false);
    setFormError(null);
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setFormError(null);
    setSaving(true);
    try {
      setSuccess("");
      if (!form.bank_account_id) throw new Error("Please select a bank account");
      await api.createBankReconciliation(form);
      closeDrawer();
      await load();
    } catch (err) {
      setFormError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }

  async function onBankChange(bankId: number) {
    setForm((p) => ({ ...p, bank_account_id: bankId }));
    try {
      setSuccess("");
      const [recs, runs] = await Promise.all([api.listBankReconciliations({ bank_account_id: bankId }), api.listPaymentRuns()]);
      setRows(recs);
      setPaymentRuns(runs.filter((r) => r.status === "EXECUTED" && r.bank_account_id === bankId));
      if (recs.length > 0) {
        const firstRec = recs[0];
        if (!firstRec) return;
        setSelectedReconId(firstRec.id);
        await loadReconDetails(firstRec.id);
      } else {
        setSelectedReconId(null);
        setStatementLines([]);
        setSummary(null);
        setMatchLogs([]);
      }
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function resolve(id: number) {
    try {
      setSuccess("");
      await api.resolveBankReconciliation(id);
      if (form.bank_account_id) {
        const recs = await api.listBankReconciliations({ bank_account_id: form.bank_account_id });
        setRows(recs);
      }
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function selectReconciliation(reconId: number) {
    setSelectedReconId(reconId);
    try {
      setSuccess("");
      await loadReconDetails(reconId);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function addStatementLine(e: FormEvent) {
    e.preventDefault();
    try {
      setSuccess("");
      if (!selectedReconId) throw new Error("Select a reconciliation first");
      await api.importBankStatementLines(selectedReconId, [lineForm]);
      setLineForm({
        transaction_date: todayLocalISO(),
        description: "",
        reference: "",
        debit_amount: "0",
        credit_amount: "0",
        running_balance: "",
      });
      await loadReconDetails(selectedReconId);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function proposeMatches() {
    try {
      setError("");
      setSuccess("");
      if (!selectedReconId) throw new Error("Select a reconciliation first");
      setProposing(true);
      const res = await api.proposeBankStatementMatches(selectedReconId, 1);
      setMatchProposals(res.proposals ?? []);
      setSelectedProposalKeys(new Set((res.proposals ?? []).map((p) => `${p.statement_line_id}:${p.payment_run_id}`)));
      setSuccess(
        res.proposals?.length
          ? `Found ${res.proposals.length} proposed match(es). Review and confirm — nothing is saved yet.`
          : "No amount/date matches found within tolerance.",
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setProposing(false);
    }
  }

  async function confirmSelectedMatches() {
    try {
      setError("");
      setSuccess("");
      if (!selectedReconId) throw new Error("Select a reconciliation first");
      const items = matchProposals
        .filter((p) => selectedProposalKeys.has(`${p.statement_line_id}:${p.payment_run_id}`))
        .map((p) => ({ statement_line_id: p.statement_line_id, payment_run_id: p.payment_run_id }));
      if (!items.length) throw new Error("Select at least one proposed match");
      setConfirmingMatches(true);
      const res = await api.confirmBankStatementMatches(selectedReconId, items);
      setMatchProposals([]);
      setSelectedProposalKeys(new Set());
      setSuccess(`Confirmed ${res.matched_count} match(es).`);
      await loadReconDetails(selectedReconId);
      if (form.bank_account_id) {
        setRows(await api.listBankReconciliations({ bank_account_id: form.bank_account_id }));
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setConfirmingMatches(false);
    }
  }

  async function importCsvText() {
    try {
      setSuccess("");
      if (!selectedReconId) throw new Error("Select a reconciliation first");
      if (!csvText.trim()) throw new Error("Paste CSV text first");
      await api.importBankStatementLinesCsv(selectedReconId, csvText);
      setCsvText("");
      await loadReconDetails(selectedReconId);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function manualMatch(lineId: number) {
    try {
      setSuccess("");
      if (!selectedReconId) throw new Error("Select a reconciliation first");
      const runId = lineMatchSelection[lineId];
      if (!runId) throw new Error("Select a payment run");
      await api.manualMatchBankStatementLine(selectedReconId, lineId, Number(runId));
      await loadReconDetails(selectedReconId);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function unmatch(lineId: number) {
    try {
      setSuccess("");
      if (!selectedReconId) throw new Error("Select a reconciliation first");
      await api.manualUnmatchBankStatementLine(selectedReconId, lineId);
      await loadReconDetails(selectedReconId);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function finalizeSelected() {
    try {
      setSuccess("");
      if (!selectedReconId) throw new Error("Select a reconciliation first");
      setIsFinalizing(true);
      await api.finalizeBankReconciliation(selectedReconId, finalizeReason.trim() || undefined);
      await loadReconDetails(selectedReconId);
      setFinalizeReason("");
      setShowFinalizeConfirm(false);
      setSuccess("Reconciliation finalized successfully.");
      if (form.bank_account_id) {
        setRows(await api.listBankReconciliations({ bank_account_id: form.bank_account_id }));
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setIsFinalizing(false);
    }
  }

  async function exportAuditCsv() {
    try {
      setSuccess("");
      if (!selectedReconId) throw new Error("Select a reconciliation first");
      setIsExporting(true);
      const csv = await api.exportBankStatementMatchLogsCsv(selectedReconId);
      const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
      void saveBlob(blob, `reconciliation_${selectedReconId}_match_logs.csv`);
      setSuccess("Audit CSV exported successfully.");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setIsExporting(false);
    }
  }

  const bankSelect = (id: string, ariaLabel: string) => (
    <LocalSearchSelect
      id={id}
      aria-label={ariaLabel}
      value={form.bank_account_id || ""}
      options={accounts.map((a) => ({
        value: a.id,
        label: `${a.bank_name} - ${a.account_name}`,
      }))}
      onChange={(next) => void onBankChange(next === "" ? 0 : Number(next))}
      placeholder="Select bank account"
      allowClear={false}
    />
  );

  return (
    <div className={listPageRootClass}>
      <AppPageHeader
        title="Bank Reconciliation"
        description="Compare statement balance with book balance and close differences."
        belowTitle={
          <div className={`inline-flex rounded-full border px-3 py-1 text-xs font-medium ${selectedStatusClass()}`}>
            Selected Status: {selectedStatusLabel()}
          </div>
        }
      />

      <div className={listPageFilterBarClass}>
        <div className="w-full sm:w-72">{bankSelect("recon-bank-filter", "Bank account filter")}</div>
        <button
          type="button"
          onClick={openAdd}
          className="rounded-lg bg-brand-primary px-3 py-2 text-sm font-semibold text-brand-primary-foreground shadow hover:bg-brand-primary/90 sm:ml-auto"
        >
          Add statement
        </button>
      </div>

      {error ? <div className={listPageErrorClass}>{error}</div> : null}
      {success ? (
        <div className="rounded-lg border border-status-success/30 bg-status-success-subtle px-3 py-2.5 text-sm text-status-success-foreground">
          {success}
        </div>
      ) : null}

      <ScrollTableCard maxHeight="panel" footer={showingCountLabel(rows.length, rows.length, "reconciliation")}>
        <table className={`${listTableBaseClass} min-w-[40rem]`}>
          <thead className={listTableTheadClass}>
            <tr>
              <th className={listTableThClass}>Date</th>
              <th className={listTableThRightClass}>Statement</th>
              <th className={listTableThRightClass}>Book</th>
              <th className={listTableThRightClass}>Difference</th>
              <th className={listTableThClass}>Status</th>
              <th className={listTableThClass}>Actions</th>
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 ? (
              <tr>
                <td className={listPageEmptyClass} colSpan={6}>
                  No reconciliations for this bank account.
                </td>
              </tr>
            ) : (
              rows.map((r) => {
                const items: RowActionItem[] = [
                  {
                    key: "open",
                    label: selectedReconId === r.id ? "Selected" : "Open lines",
                    onClick: () => void selectReconciliation(r.id),
                  },
                ];
                if (!r.is_finalized && r.status !== "MATCHED") {
                  items.push({ key: "resolve", label: "Resolve", onClick: () => void resolve(r.id) });
                }
                return (
                  <tr key={r.id} className={listTableTrClass}>
                    <td className={listTableTdPrimaryClass}>{r.statement_date}</td>
                    <td className={`${listTableTdClass} text-right`}>{Number(r.statement_balance).toLocaleString()}</td>
                    <td className={`${listTableTdClass} text-right`}>{Number(r.book_balance).toLocaleString()}</td>
                    <td className={`${listTableTdClass} text-right`}>{Number(r.difference_amount).toLocaleString()}</td>
                    <td className={listTableTdClass}>
                      {r.status}
                      {r.is_finalized ? " / FINALIZED" : ""}
                      {r.is_finalized ? <span className="ml-2 text-xs text-text-muted">Locked</span> : null}
                      {!r.is_finalized && r.status === "MATCHED" ? (
                        <span className="ml-2 text-xs text-status-success">Done</span>
                      ) : null}
                    </td>
                    <td className={listTableTdClass}>
                      <RowActionsMenu
                        rowId={r.id}
                        openId={openActionsId}
                        onOpenChange={setOpenActionsId}
                        menuPortal
                        items={items}
                      />
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </ScrollTableCard>

      <div className="space-y-3 rounded-lg border border-border bg-surface-raised p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-text-primary">Statement Lines</h2>
          <div className="flex gap-2">
            <button
              className={listPageToolbarButtonClass}
              onClick={() => void proposeMatches()}
              disabled={!selectedReconId || selectedReconciliation?.is_finalized || proposing}
            >
              {proposing ? "Proposing…" : "Propose matches"}
            </button>
            {canFinalize ? (
              <button className={listPageToolbarButtonClass} onClick={() => setShowFinalizeConfirm(true)} disabled={!selectedReconId || selectedReconciliation?.is_finalized || isFinalizing}>
                Finalize
              </button>
            ) : null}
          </div>
        </div>

        {matchProposals.length > 0 ? (
          <div className="rounded-lg border border-brand-primary/20 bg-brand-primary/5 p-3">
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-text-muted">
                Proposed matches (review before save)
              </h3>
              <div className="flex gap-2">
                <button
                  type="button"
                  className={listPageToolbarButtonClass}
                  disabled={confirmingMatches || selectedProposalKeys.size === 0}
                  onClick={() => void confirmSelectedMatches()}
                >
                  {confirmingMatches ? "Saving…" : `Confirm selected (${selectedProposalKeys.size})`}
                </button>
                <button
                  type="button"
                  className={listPageToolbarButtonClass}
                  onClick={() => {
                    setMatchProposals([]);
                    setSelectedProposalKeys(new Set());
                  }}
                >
                  Dismiss
                </button>
              </div>
            </div>
            <ul className="space-y-1.5 text-xs text-text-secondary">
              {matchProposals.map((p) => {
                const key = `${p.statement_line_id}:${p.payment_run_id}`;
                return (
                  <li key={key} className="flex items-start gap-2 rounded border border-border bg-surface-raised px-2 py-1.5">
                    <input
                      type="checkbox"
                      className="mt-0.5"
                      checked={selectedProposalKeys.has(key)}
                      onChange={(e) => {
                        setSelectedProposalKeys((prev) => {
                          const next = new Set(prev);
                          if (e.target.checked) next.add(key);
                          else next.delete(key);
                          return next;
                        });
                      }}
                    />
                    <span>
                      Line #{p.statement_line_id} ({p.line_amount}) ↔ Payment run #{p.payment_run_id} ({p.run_amount})
                      {p.description ? ` · ${p.description}` : ""} · Δ{p.amount_delta} · {p.day_gap}d
                    </span>
                  </li>
                );
              })}
            </ul>
          </div>
        ) : null}

        <div className="grid gap-2 sm:grid-cols-2">
          {canFinalize ? (
            <input
              className={fieldClass}
              placeholder="Finalize reason (optional but recommended)"
              value={finalizeReason}
              onChange={(e) => setFinalizeReason(e.target.value)}
              disabled={selectedReconciliation?.is_finalized}
            />
          ) : (
            <div className="rounded-lg border border-border bg-surface-subtle px-3 py-2 text-sm">
              Only manager/admin can finalize reconciliation.
            </div>
          )}
          {selectedReconciliation?.is_finalized ? (
            <div className="rounded-lg border border-border bg-surface-subtle px-3 py-2 text-sm">
              Finalized reason: {selectedReconciliation.finalize_reason || "-"}
            </div>
          ) : null}
        </div>

        {summary ? (
          <SummaryStrip
            items={[
              { key: "lines", label: "Lines", value: summary.line_count },
              { key: "matched", label: "Matched", value: summary.matched_count, tone: "success" },
              { key: "unmatched", label: "Unmatched", value: summary.unmatched_count, tone: "warning" },
              { key: "diff", label: "Difference", value: summary.difference_amount.toLocaleString() },
            ]}
          />
        ) : null}

        {showFinalizeConfirm && canFinalize && selectedReconciliation && !selectedReconciliation.is_finalized ? (
          <div className="rounded-lg border border-status-warning/30 bg-status-warning-subtle p-3 text-sm">
            <p className="mb-2 font-medium text-status-warning-foreground">Confirm finalize?</p>
            <p className="mb-3 text-status-warning-foreground">After finalize, this reconciliation will be locked for edits and matching changes.</p>
            <div className="flex gap-2">
              <button className="rounded-lg bg-status-warning px-3 py-1 text-brand-primary-foreground" onClick={() => void finalizeSelected()}>
                {isFinalizing ? "Finalizing..." : "Yes, Finalize"}
              </button>
              <button className="rounded-lg border border-border-strong px-3 py-1" onClick={() => setShowFinalizeConfirm(false)} disabled={isFinalizing}>
                Cancel
              </button>
            </div>
          </div>
        ) : null}

        <form onSubmit={addStatementLine} className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
          <input type="date" aria-label="Line date" className={fieldClass} value={lineForm.transaction_date} onChange={(e) => setLineForm((p) => ({ ...p, transaction_date: e.target.value }))} />
          <input className={fieldClass} placeholder="Description" value={lineForm.description ?? ""} onChange={(e) => setLineForm((p) => ({ ...p, description: e.target.value }))} />
          <input className={fieldClass} placeholder="Reference" value={lineForm.reference ?? ""} onChange={(e) => setLineForm((p) => ({ ...p, reference: e.target.value }))} />
          <input className={fieldClass} placeholder="Debit" value={lineForm.debit_amount ?? "0"} onChange={(e) => setLineForm((p) => ({ ...p, debit_amount: e.target.value }))} />
          <input className={fieldClass} placeholder="Credit" value={lineForm.credit_amount ?? "0"} onChange={(e) => setLineForm((p) => ({ ...p, credit_amount: e.target.value }))} />
          <button
            type="submit"
            className="rounded-lg bg-brand-primary px-3 py-2 text-sm font-semibold text-brand-primary-foreground shadow hover:bg-brand-primary/90 disabled:opacity-50"
            disabled={selectedReconciliation?.is_finalized}
          >
            Add Line
          </button>
        </form>

        <div className="space-y-2">
          <p className="text-sm font-medium text-text-secondary">CSV Import (paste CSV text)</p>
          <textarea
            className={`${fieldClass} h-24`}
            placeholder="transaction_date,description,reference,debit_amount,credit_amount,running_balance"
            value={csvText}
            onChange={(e) => setCsvText(e.target.value)}
          />
          <button className={listPageToolbarButtonClass} onClick={() => void importCsvText()} disabled={!selectedReconId || selectedReconciliation?.is_finalized}>
            Import CSV
          </button>
        </div>

        <ScrollTableCard maxHeight="secondary" footer={showingCountLabel(statementLines.length, statementLines.length, "statement line")}>
          <table className={`${listTableBaseClass} min-w-[56rem]`}>
            <thead className={listTableTheadClass}>
              <tr>
                <th className={listTableThClass}>Date</th>
                <th className={listTableThClass}>Description</th>
                <th className={listTableThClass}>Reference</th>
                <th className={listTableThRightClass}>Debit</th>
                <th className={listTableThRightClass}>Credit</th>
                <th className={listTableThClass}>Match</th>
                <th className={listTableThClass}>Action</th>
              </tr>
            </thead>
            <tbody>
              {statementLines.length === 0 ? (
                <tr>
                  <td className={listPageEmptyClass} colSpan={7}>
                    No statement lines yet.
                  </td>
                </tr>
              ) : (
                statementLines.map((line) => (
                  <tr key={line.id} className={listTableTrClass}>
                    <td className={listTableTdPrimaryClass}>{line.transaction_date}</td>
                    <td className={listTableTdClass}>{line.description ?? "-"}</td>
                    <td className={listTableTdClass}>{line.reference ?? "-"}</td>
                    <td className={`${listTableTdClass} text-right`}>{Number(line.debit_amount).toLocaleString()}</td>
                    <td className={`${listTableTdClass} text-right`}>{Number(line.credit_amount).toLocaleString()}</td>
                    <td className={listTableTdClass}>
                      {line.matched_status}
                      {line.matched_payment_run_id ? ` (Run #${line.matched_payment_run_id})` : ""}
                    </td>
                    <td className={listTableTdClass}>
                      <div className="flex gap-2">
                        <select
                          className="rounded-lg border border-border-strong bg-surface-raised px-2 py-1 text-xs"
                          value={lineMatchSelection[line.id] ?? ""}
                          disabled={selectedReconciliation?.is_finalized}
                          onChange={(e) =>
                            setLineMatchSelection((prev) => ({
                              ...prev,
                              [line.id]: e.target.value ? Number(e.target.value) : "",
                            }))
                          }
                        >
                          <option value="">Select run</option>
                          {paymentRuns.map((r) => (
                            <option key={r.id} value={r.id}>
                              {r.run_code} ({Number(r.total_amount).toLocaleString()})
                            </option>
                          ))}
                        </select>
                        <button className="rounded-lg border border-border-strong px-2 py-1 text-xs" onClick={() => void manualMatch(line.id)} disabled={selectedReconciliation?.is_finalized}>
                          Match
                        </button>
                        {line.matched_status === "MATCHED" ? (
                          <button className="rounded-lg border border-border-strong px-2 py-1 text-xs" onClick={() => void unmatch(line.id)} disabled={selectedReconciliation?.is_finalized}>
                            Unmatch
                          </button>
                        ) : null}
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </ScrollTableCard>
      </div>

      <ScrollTableCard
        maxHeight="secondary"
        toolbar={
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-text-primary">Match Audit Trail</h2>
            <button className={listPageToolbarButtonClass} onClick={() => void exportAuditCsv()} disabled={!selectedReconId || isExporting}>
              {isExporting ? "Exporting..." : "Export CSV"}
            </button>
          </div>
        }
        footer={showingCountLabel(matchLogs.length, matchLogs.length, "log entry").replace("log entrys", "log entries")}
      >
        <table className={`${listTableBaseClass} min-w-[40rem]`}>
          <thead className={listTableTheadClass}>
            <tr>
              <th className={listTableThClass}>When</th>
              <th className={listTableThClass}>Action</th>
              <th className={listTableThClass}>Line</th>
              <th className={listTableThClass}>Run</th>
              <th className={listTableThClass}>User</th>
              <th className={listTableThClass}>Note</th>
            </tr>
          </thead>
          <tbody>
            {matchLogs.length === 0 ? (
              <tr>
                <td className={listPageEmptyClass} colSpan={6}>
                  No audit entries yet.
                </td>
              </tr>
            ) : (
              matchLogs.map((log) => (
                <tr key={log.id} className={listTableTrClass}>
                  <td className={listTableTdClass}>{new Date(log.created_at).toLocaleString()}</td>
                  <td className={listTableTdClass}>{log.action}</td>
                  <td className={listTableTdClass}>#{log.statement_line_id}</td>
                  <td className={listTableTdClass}>{log.payment_run_id ? `#${log.payment_run_id}` : "-"}</td>
                  <td className={listTableTdClass}>{log.created_by ?? "-"}</td>
                  <td className={listTableTdClass}>{log.note ?? "-"}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </ScrollTableCard>

      <FinanceFormDrawer
        open={drawerOpen}
        title="Add statement"
        onClose={closeDrawer}
        onSubmit={(e) => void submit(e)}
        submitLabel="Add Statement"
        submitting={saving}
        error={formError ?? undefined}
      >
        <FormSection title="Bank statement">
          <div>
            <label className={labelClass} htmlFor="recon-bank">Bank account *</label>
            {bankSelect("recon-bank", "Bank account")}
          </div>
          <div>
            <label className={labelClass} htmlFor="recon-date">Statement date</label>
            <input id="recon-date" type="date" className={fieldClass} value={form.statement_date} onChange={(e) => setForm((p) => ({ ...p, statement_date: e.target.value }))} />
          </div>
          <div>
            <label className={labelClass} htmlFor="recon-balance">Statement balance</label>
            <input id="recon-balance" className={fieldClass} value={form.statement_balance} onChange={(e) => setForm((p) => ({ ...p, statement_balance: e.target.value }))} />
          </div>
        </FormSection>
      </FinanceFormDrawer>
    </div>
  );
}

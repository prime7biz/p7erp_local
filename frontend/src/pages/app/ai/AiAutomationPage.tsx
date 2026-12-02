import { useEffect, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { useAuth } from "@/context/AuthContext";
import { AiAutomationHeader } from "./components/automation/AiAutomationHeader";
import { AiAutomationTabs, type AutomationTab } from "./components/automation/AiAutomationTabs";
import { AiDataQualityCard } from "./components/automation/AiDataQualityCard";
import { AiActionProposeCard } from "./components/automation/AiActionProposeCard";
import { AiActionRunsTable } from "./components/automation/AiActionRunsTable";
import { AiRulesCatalogCard } from "./components/automation/AiRulesCatalogCard";
import { AiGovernanceInbox } from "./components/automation/AiGovernanceInbox";
import { AiUnifiedApprovalsInbox } from "./components/automation/AiUnifiedApprovalsInbox";
import { normalizeAutomationTab } from "./components/automation/automationTabLogic";
import { AiStateNotice } from "./components/AiStateNotice";
import { useAiAutomation } from "./hooks/useAiAutomation";

const ADMIN_ROLES = new Set(["admin", "super_admin", "superadmin", "owner"]);

function isAdminRole(role?: string | null): boolean {
  return ADMIN_ROLES.has((role || "").toLowerCase());
}

export function AiAutomationPage() {
  const { me } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();

  const governanceEnabled = me?.feature_flags?.ai_controlled_automation_enabled === true;
  const unifiedApprovalsEnabled = me?.feature_flags?.ai_unified_approvals_enabled === true;
  const tab = normalizeAutomationTab(searchParams.get("tab"), {
    unifiedApprovalsEnabled,
    governanceEnabled,
  });
  const highlightRaw = searchParams.get("highlight");
  const highlightId =
    highlightRaw && /^\d+$/.test(highlightRaw) ? Number(highlightRaw) : null;
  const isAdmin = isAdminRole(me?.role_name);
  const auto = useAiAutomation({ governanceEnabled });

  useEffect(() => {
    const current = searchParams.get("tab");
    if (current === tab) return;
    const p = new URLSearchParams(searchParams);
    p.set("tab", tab);
    setSearchParams(p, { replace: true });
  }, [tab, searchParams, setSearchParams]);

  const handleTab = (next: AutomationTab) => {
    if (next === "governance" && !governanceEnabled) {
      return;
    }
    if (next === "approvals" && !unifiedApprovalsEnabled) {
      return;
    }
    const p = new URLSearchParams(searchParams);
    p.set("tab", next);
    setSearchParams(p, { replace: true });
  };

  let body: ReactNode;
  switch (tab) {
    case "approvals":
      body = <AiUnifiedApprovalsInbox />;
      break;
    case "quality":
      body = <AiDataQualityCard scan={auto.scan} loading={auto.scanLoading} onRun={auto.runScan} />;
      break;
    case "rules":
      body = <AiRulesCatalogCard rows={auto.rules} loading={auto.rulesLoading} />;
      break;
    case "governance":
      body = !governanceEnabled ? (
        <AiStateNotice message="Governance is not enabled for your tenant." />
      ) : (
        <div className="space-y-3">
          {unifiedApprovalsEnabled ? (
            <AiStateNotice message="Prefer the Approvals tab for one pending list (artifacts + governance + draft actions). This Governance inbox stays available as a legacy view." />
          ) : null}
          <AiGovernanceInbox
            rows={auto.proposals}
            loading={auto.proposalsLoading}
            statusFilter={auto.proposalsStatus}
            canAct={isAdmin}
            onFilterChange={(s) => void auto.refreshProposals(s)}
            onRefresh={() => void auto.refreshProposals()}
            onApprove={auto.approveProposal}
            onReject={auto.rejectProposal}
            onRollback={auto.rollbackProposal}
            highlightId={highlightId}
          />
        </div>
      );
      break;
    case "drafts":
    default:
      body = (
        <div className="space-y-4">
          <AiActionProposeCard freshRun={auto.freshRun} onPropose={auto.propose} onConfirm={auto.confirm} />
          <AiActionRunsTable
            rows={auto.runs}
            loading={auto.runsLoading}
            onRefresh={auto.refreshRuns}
            highlightId={highlightId}
          />
        </div>
      );
  }

  return (
    <div className="space-y-6">
      <AiAutomationHeader />
      <AiAutomationTabs
        value={tab}
        onChange={handleTab}
        governanceEnabled={governanceEnabled}
        unifiedApprovalsEnabled={unifiedApprovalsEnabled}
      />
      {auto.sessions.error ? <AiStateNotice type="error" message={auto.sessions.error} /> : null}
      {auto.error ? <AiStateNotice type="error" message={auto.error} /> : null}
      {auto.info ? <AiStateNotice message={auto.info} /> : null}
      {body}
    </div>
  );
}

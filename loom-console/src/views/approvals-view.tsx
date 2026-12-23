import { useCallback, useEffect, useMemo, useState } from "react";
import { RefreshCw } from "lucide-react";
import { api } from "../core/api-client.ts";
import { relTime, shortId } from "../core/format.ts";
import { pushToast, useConsoleStore } from "../core/store.ts";
import { Badge, Card, EmptyState, ErrorState, KpiCard, LoadingState } from "../ui/shared.tsx";
import {
  ApprovalDetailCard,
  ApprovalsHistoryCard,
  ApprovalsPolicyCard,
  riskTone,
  type ApprovalRow,
  type EvidenceRow,
  type InboxItem,
  type RiskClassRow,
  type TaskRow,
} from "./approvals-detail.tsx";

const RISK_ORDER: Record<string, number> = { high: 0, medium: 1, low: 2 };

export function ApprovalsView() {
  const { projectId } = useConsoleStore();
  const [approvals, setApprovals] = useState<ApprovalRow[]>([]);
  const [tasks, setTasks] = useState<TaskRow[]>([]);
  const [riskClasses, setRiskClasses] = useState<RiskClassRow[]>([]);
  const [tab, setTab] = useState<"inbox" | "history" | "policy">("inbox");
  const [riskFilter, setRiskFilter] = useState<"all" | "high" | "medium" | "low">("all");
  const [selectedKey, setSelectedKey] = useState<string>("");
  const [diffText, setDiffText] = useState<string>("");
  const [evidence, setEvidence] = useState<EvidenceRow[]>([]);
  const [reasonInput, setReasonInput] = useState("");
  const [loading, setLoading] = useState(true);
  const [busyAction, setBusyAction] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
      const [apRes, tkRes, rkRes] = await Promise.all([
        api.get<ApprovalRow[]>(`/api/approvals${qs}`),
        api.get<TaskRow[]>(`/api/tasks${qs}`).catch(() => []),
        api.get<RiskClassRow[]>("/api/risk-classes").catch(() => []),
      ]);
      setApprovals(Array.isArray(apRes) ? apRes : []);
      setTasks(Array.isArray(tkRes) ? tkRes : []);
      setRiskClasses(Array.isArray(rkRes) ? rkRes : []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load approvals");
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  const pendingInbox = useMemo<InboxItem[]>(() => {
    const pendingApprovals: InboxItem[] = approvals
      .filter((a) => a.status === "pending" || !a.decision)
      .map((a) => ({
        kind: "approval",
        id: a.id,
        risk: (a.risk_class || "high").toLowerCase(),
        title: `${a.operation}${a.target ? ` -> ${a.target}` : ""}`,
        subtitle: `Approval | Requested by ${a.requested_by} | ${shortId(a.project_id)}`,
        projectId: a.project_id,
        taskId: a.task_id,
        timestamp: a.requested_at,
        raw: a,
      }));

    const reviewTasks: InboxItem[] = tasks
      .filter((t) => t.status === "in_review" || t.status === "blocked")
      .map((t) => ({
        kind: "task",
        id: t.id,
        risk: t.status === "blocked" ? "high" : "medium",
        title: t.title,
        subtitle: `Task (${t.status}) | ${t.assigned_agent_name || "unassigned"} | ${shortId(t.project_id)}`,
        projectId: t.project_id,
        taskId: t.id,
        timestamp: t.updated_at,
        raw: t,
      }));

    return [...pendingApprovals, ...reviewTasks]
      .filter((item) => riskFilter === "all" || item.risk === riskFilter)
      .sort((a, b) => (RISK_ORDER[a.risk] ?? 3) - (RISK_ORDER[b.risk] ?? 3));
  }, [approvals, tasks, riskFilter]);

  const decidedApprovals = useMemo(
    () => approvals.filter((a) => a.status !== "pending" && Boolean(a.decision)),
    [approvals],
  );

  const selectedItem = useMemo(() => {
    if (!pendingInbox.length) return null;
    const found = pendingInbox.find((item) => `${item.kind}:${item.id}` === selectedKey);
    return found || pendingInbox[0];
  }, [pendingInbox, selectedKey]);

  const selectedKind = selectedItem?.kind ?? "";
  const selectedId = selectedItem?.id ?? "";
  const selectedProjId = selectedItem?.projectId ?? "";
  const selectedTaskId = selectedItem?.taskId ?? "";

  useEffect(() => {
    if (!selectedId || !selectedProjId) {
      setDiffText("");
      setEvidence([]);
      return;
    }
    let active = true;
    const loadContext = async () => {
      const pid = encodeURIComponent(selectedProjId);
      const [dfRes, evRes] = await Promise.all([
        api.get<{ diff?: string }>(`/api/projects/${pid}/git/diff`).catch(() => ({ diff: "" })),
        selectedTaskId
          ? api.get<EvidenceRow[]>(`/api/tasks/${encodeURIComponent(selectedTaskId)}/evidence`).catch(() => [])
          : Promise.resolve([]),
      ]);
      if (!active) return;
      setDiffText(dfRes?.diff || "");
      setEvidence(Array.isArray(evRes) ? evRes : []);
    };
    void loadContext();
    return () => { active = false; };
  }, [selectedKind, selectedId, selectedProjId, selectedTaskId]);

  const handleDecision = async (action: "approve" | "reject" | "changes") => {
    if (!selectedItem) return;
    setBusyAction(true);
    const note = reasonInput.trim();
    try {
      if (selectedItem.kind === "approval") {
        const decision = action === "approve" ? "grant" : "deny";
        const reason =
          action === "changes"
            ? note || "Changes requested by supervisor"
            : note || (action === "approve" ? "Approved by supervisor" : "Rejected by supervisor");
        await api.post(`/api/approvals/${encodeURIComponent(selectedItem.id)}/decide`, { decision, reason });
        pushToast(
          action === "approve"
            ? `Approval ${selectedItem.id} granted`
            : action === "changes"
            ? `Changes requested for ${selectedItem.id}`
            : `Approval ${selectedItem.id} denied`,
          action === "approve" ? "good" : "info",
        );
      } else {
        const nextStatus = action === "approve" ? "done" : action === "changes" ? "ready" : "blocked";
        const transitionNote =
          note ||
          (action === "approve"
            ? "Approved by supervisor"
            : action === "changes"
            ? "Changes requested by supervisor"
            : "Rejected by supervisor");
        await api.post(`/api/tasks/${encodeURIComponent(selectedItem.id)}/transition`, {
          status: nextStatus,
          note: transitionNote,
        });
        pushToast(`Task ${selectedItem.id} moved to ${nextStatus}`, action === "approve" ? "good" : "info");
      }
      setReasonInput("");
      await load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Action failed", "bad");
    } finally {
      setBusyAction(false);
    }
  };

  const updateRiskPolicy = async (op: string, nextRisk: string) => {
    try {
      await api.put(`/api/risk-classes/${encodeURIComponent(op)}`, { risk_class: nextRisk });
      pushToast(`Risk tier for ${op} set to ${nextRisk}`, "good");
      await load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to update risk tier", "bad");
    }
  };

  if (loading) return <LoadingState label="Loading Approvals & Evidence..." />;
  if (error) return <ErrorState message={error} onRetry={() => void load()} />;

  const pendingCount = approvals.filter((a) => a.status === "pending" || !a.decision).length;
  const highRiskCount = pendingInbox.filter((i) => i.risk === "high").length;
  const reviewCount = tasks.filter((t) => t.status === "in_review").length;
  const diffLines = diffText ? diffText.split("\n").slice(0, 120) : [];

  return (
    <div className="stack section-gap">
      <div className="view-head">
        <div>
          <h1>Approvals &amp; Evidence</h1>
          <p className="muted small">
            Risk-tiered supervisor sign-off inbox with untruncated operation context, diffs, and task evidence.
          </p>
        </div>
        <div className="row">
          <button className="btn small" type="button" onClick={() => void load()}>
            <RefreshCw size={13} />
            <span>Refresh</span>
          </button>
        </div>
      </div>

      <div className="grid cols-4">
        <KpiCard label="Pending Approvals" value={pendingCount} hint="Awaiting operator decision" />
        <KpiCard label="High-Risk Queue" value={highRiskCount} hint="Priority sign-off required" />
        <KpiCard label="In Review Tasks" value={reviewCount} hint="Ready for verification sign-off" />
        <KpiCard label="Decided History" value={decidedApprovals.length} hint="Audited decisions" />
      </div>

      <div className="row">
        <div className="tabs" role="tablist" aria-label="Approval views">
          <button type="button" role="tab" aria-selected={tab === "inbox"} className={tab === "inbox" ? "active" : ""} onClick={() => setTab("inbox")}>
            Pending Inbox ({pendingInbox.length})
          </button>
          <button type="button" role="tab" aria-selected={tab === "history"} className={tab === "history" ? "active" : ""} onClick={() => setTab("history")}>
            Decision History ({decidedApprovals.length})
          </button>
          <button type="button" role="tab" aria-selected={tab === "policy"} className={tab === "policy" ? "active" : ""} onClick={() => setTab("policy")}>
            Risk Classification ({riskClasses.length})
          </button>
        </div>
        <span className="spacer" />
        {tab === "inbox" ? (
          <div className="chips" role="group" aria-label="Filter by risk tier">
            {(["all", "high", "medium", "low"] as const).map((tier) => (
              <button
                key={tier}
                type="button"
                className={`btn small ${riskFilter === tier ? "primary" : "ghost"}`}
                onClick={() => setRiskFilter(tier)}
              >
                {tier.charAt(0).toUpperCase() + tier.slice(1)}
              </button>
            ))}
          </div>
        ) : null}
      </div>

      {tab === "inbox" ? (
        pendingInbox.length === 0 ? (
          <Card title="Approval Queue Clear" sub="No pending high-risk actions or review tasks">
            <EmptyState
              title="All clear"
              how="Pending approvals and tasks entering in_review or blocked states appear here."
            />
          </Card>
        ) : (
          <div className="split">
            <Card title="Risk-Tiered Queue" sub="Sorted by risk severity (high, medium, low)">
              <div className="list">
                {pendingInbox.map((item) => {
                  const key = `${item.kind}:${item.id}`;
                  const active = selectedItem && `${selectedItem.kind}:${selectedItem.id}` === key;
                  return (
                    <button
                      key={key}
                      type="button"
                      className={`item approval-item risk-${item.risk} ${active ? "active" : ""}`}
                      onClick={() => setSelectedKey(key)}
                    >
                      <div className="grow">
                        <div className="row">
                          <Badge tone={riskTone(item.risk)}>{item.risk} risk</Badge>
                          <span className="entity-id">{shortId(item.id)}</span>
                          <span className="spacer" />
                          <span className="muted small">{relTime(item.timestamp)}</span>
                        </div>
                        <div className="title mt-xs">{item.title}</div>
                        <div className="meta">{item.subtitle}</div>
                      </div>
                    </button>
                  );
                })}
              </div>
            </Card>

            {selectedItem ? (
              <ApprovalDetailCard
                selectedItem={selectedItem}
                diffLines={diffLines}
                evidence={evidence}
                reasonInput={reasonInput}
                busyAction={busyAction}
                onChangeReason={setReasonInput}
                onDecision={(act) => void handleDecision(act)}
              />
            ) : null}
          </div>
        )
      ) : null}

      {tab === "history" ? <ApprovalsHistoryCard decidedApprovals={decidedApprovals} /> : null}
      {tab === "policy" ? <ApprovalsPolicyCard riskClasses={riskClasses} onUpdateRisk={(op, next) => void updateRiskPolicy(op, next)} /> : null}
    </div>
  );
}

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  CheckCircle2,
  FileCheck2,
  GitCompare,
  MessageSquareWarning,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Terminal,
  XCircle,
} from "lucide-react";
import { api } from "../core/api-client.ts";
import { relTime, shortId } from "../core/format.ts";
import { pushToast, useConsoleStore } from "../core/store.ts";
import { SearchableSelect } from "../ui/searchable-select.tsx";
import { Badge, Card, EmptyState, ErrorState, KpiCard, LoadingState } from "../ui/shared.tsx";

interface ApprovalRow {
  id: string;
  project_id: string;
  task_id?: string | null;
  operation: string;
  target: string;
  risk_class: "high" | "medium" | "low" | string;
  status: string;
  requested_by: string;
  decided_by?: string | null;
  decision?: string | null;
  reason?: string;
  requested_at?: string;
  decided_at?: string | null;
  expires_at?: string | null;
}

interface TaskRow {
  id: string;
  project_id: string;
  title: string;
  description?: string;
  status: string;
  priority?: number;
  assigned_agent_name?: string | null;
  result?: string;
  review_verdict?: string;
  review_notes?: string;
  touches?: string[];
  updated_at?: string;
}

interface EvidenceRow {
  id: string;
  acceptance_criterion_id: string;
  evidence_type: string;
  checksum: string;
  storage_ref?: string;
  creator: string;
  created_at?: string;
}

interface RiskClassRow {
  operation: string;
  risk_class: string;
  description?: string;
}

type InboxItem =
  | { kind: "approval"; id: string; risk: string; title: string; subtitle: string; projectId: string; taskId?: string | null; timestamp?: string; raw: ApprovalRow }
  | { kind: "task"; id: string; risk: string; title: string; subtitle: string; projectId: string; taskId: string; timestamp?: string; raw: TaskRow };

const RISK_ORDER: Record<string, number> = { high: 0, medium: 1, low: 2 };

function riskTone(risk: string): "bad" | "warn" | "info" {
  const r = risk.toLowerCase();
  if (r === "high") return "bad";
  if (r === "medium") return "warn";
  return "info";
}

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
    return () => {
      active = false;
    };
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
        await api.post(`/api/approvals/${encodeURIComponent(selectedItem.id)}/decide`, {
          decision,
          reason,
        });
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
          <button
            type="button"
            role="tab"
            aria-selected={tab === "inbox"}
            className={tab === "inbox" ? "active" : ""}
            onClick={() => setTab("inbox")}
          >
            Pending Inbox ({pendingInbox.length})
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "history"}
            className={tab === "history" ? "active" : ""}
            onClick={() => setTab("history")}
          >
            Decision History ({decidedApprovals.length})
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "policy"}
            className={tab === "policy" ? "active" : ""}
            onClick={() => setTab("policy")}
          >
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
              <Card
                title={selectedItem.title}
                sub={selectedItem.subtitle}
                actions={<Badge tone={riskTone(selectedItem.risk)}>{selectedItem.risk} risk</Badge>}
              >
                <div className="stack">
                  <div className="context-box">
                    <div className="row">
                      <Terminal size={14} aria-hidden="true" />
                      <strong>Command / Operation Context</strong>
                    </div>
                    {selectedItem.kind === "approval" ? (
                      <dl className="kv mt-sm">
                        <dt>Operation</dt>
                        <dd className="entity-id">{selectedItem.raw.operation}</dd>
                        <dt>Target</dt>
                        <dd className="entity-id">{selectedItem.raw.target || "-"}</dd>
                        <dt>Requested By</dt>
                        <dd>{selectedItem.raw.requested_by}</dd>
                        <dt>Expires</dt>
                        <dd>{selectedItem.raw.expires_at ? relTime(selectedItem.raw.expires_at) : "-"}</dd>
                        <dt>Reason</dt>
                        <dd>{selectedItem.raw.reason || "No justification supplied"}</dd>
                      </dl>
                    ) : (
                      <dl className="kv mt-sm">
                        <dt>Task ID</dt>
                        <dd className="entity-id">{selectedItem.raw.id}</dd>
                        <dt>Status</dt>
                        <dd><Badge tone="info">{selectedItem.raw.status}</Badge></dd>
                        <dt>Description</dt>
                        <dd>{selectedItem.raw.description || "-"}</dd>
                        <dt>Touches</dt>
                        <dd className="path">{selectedItem.raw.touches?.join(", ") || "-"}</dd>
                        <dt>Result / Notes</dt>
                        <dd>{selectedItem.raw.result || selectedItem.raw.review_notes || "-"}</dd>
                      </dl>
                    )}
                  </div>

                  <div className="context-box">
                    <div className="row">
                      <GitCompare size={14} aria-hidden="true" />
                      <strong>Workspace Diff Context</strong>
                    </div>
                    {diffLines.length === 0 ? (
                      <div className="muted small mt-xs">No uncommitted diff in workspace worktree.</div>
                    ) : (
                      <div className="ide-editor mt-sm">
                        {diffLines.map((line, idx) => (
                          <div
                            key={idx}
                            className={`diff-line ${line.startsWith("+") ? "add" : line.startsWith("-") ? "del" : ""}`}
                          >
                            <span className="diff-ln">{idx + 1}</span>
                            <span>{line}</span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  {evidence.length > 0 ? (
                    <div className="context-box">
                      <div className="row">
                        <FileCheck2 size={14} aria-hidden="true" />
                        <strong>Verified Evidence ({evidence.length})</strong>
                      </div>
                      <ul className="list mt-sm">
                        {evidence.map((ev) => (
                          <li key={ev.id} className="item">
                            <div className="grow">
                              <div className="title">
                                {ev.acceptance_criterion_id} ({ev.evidence_type})
                              </div>
                              <div className="meta entity-id">
                                sha256:{shortId(ev.checksum)} | by {ev.creator}
                              </div>
                            </div>
                            <span className="muted small">{relTime(ev.created_at)}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  ) : null}

                  <label className="field">
                    <span>Supervisor Decision Note / Change Request Feedback</span>
                    <textarea
                      value={reasonInput}
                      onChange={(e) => setReasonInput(e.target.value)}
                      placeholder="Optional rationale for Approve, or required guidance for Request Changes / Reject..."
                    />
                  </label>

                  <div className="entity-actions">
                    <button
                      type="button"
                      className="btn primary"
                      disabled={busyAction}
                      onClick={() => void handleDecision("approve")}
                    >
                      <CheckCircle2 size={14} />
                      <span>Approve</span>
                    </button>
                    <button
                      type="button"
                      className="btn"
                      disabled={busyAction}
                      onClick={() => void handleDecision("changes")}
                    >
                      <MessageSquareWarning size={14} />
                      <span>Request Changes</span>
                    </button>
                    <button
                      type="button"
                      className="btn danger"
                      disabled={busyAction}
                      onClick={() => void handleDecision("reject")}
                    >
                      <XCircle size={14} />
                      <span>Reject</span>
                    </button>
                  </div>
                </div>
              </Card>
            ) : null}
          </div>
        )
      ) : null}

      {tab === "history" ? (
        <Card title="Audit Trail &amp; Decided Approvals" sub="Immutable log of operator grants, denials, and expirations">
          {decidedApprovals.length === 0 ? (
            <EmptyState title="No decided approvals yet" />
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>ID</th>
                    <th>Risk</th>
                    <th>Operation</th>
                    <th>Target</th>
                    <th>Decision</th>
                    <th>Decided By</th>
                    <th>Reason</th>
                    <th>When</th>
                  </tr>
                </thead>
                <tbody>
                  {decidedApprovals.map((row) => (
                    <tr key={row.id}>
                      <td className="entity-id">{shortId(row.id)}</td>
                      <td><Badge tone={riskTone(row.risk_class)}>{row.risk_class}</Badge></td>
                      <td className="entity-id">{row.operation}</td>
                      <td className="path">{row.target || "-"}</td>
                      <td>
                        <Badge tone={row.decision === "granted" ? "good" : "bad"}>
                          {row.decision || row.status}
                        </Badge>
                      </td>
                      <td>{row.decided_by || "-"}</td>
                      <td>{row.reason || "-"}</td>
                      <td className="muted small">{relTime(row.decided_at || row.requested_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      ) : null}

      {tab === "policy" ? (
        <Card
          title="Operation Risk Classification Matrix"
          sub="Operations classified as high pause execution until granted in Approvals"
        >
          {riskClasses.length === 0 ? (
            <EmptyState title="No risk classes loaded" />
          ) : (
            <div className="list">
              {riskClasses.map((rc) => (
                <div key={rc.operation} className="item">
                  <div className="grow">
                    <div className="row">
                      {rc.risk_class === "high" ? (
                        <ShieldAlert size={14} aria-hidden="true" />
                      ) : (
                        <ShieldCheck size={14} aria-hidden="true" />
                      )}
                      <strong className="entity-id">{rc.operation}</strong>
                      <Badge tone={riskTone(rc.risk_class)}>{rc.risk_class}</Badge>
                    </div>
                    {rc.description ? <div className="meta">{rc.description}</div> : null}
                  </div>
                  <SearchableSelect
                    ariaLabel={`Risk class for ${rc.operation}`}
                    value={rc.risk_class}
                    onChange={(val) => void updateRiskPolicy(rc.operation, val)}
                    options={[
                      { value: "low", label: "low", subtitle: "Auto-allowed in supervised mode" },
                      { value: "medium", label: "medium", subtitle: "Pauses in assisted/supervised modes" },
                      { value: "high", label: "high", subtitle: "Always requires explicit human approval" },
                    ]}
                  />
                </div>
              ))}
            </div>
          )}
        </Card>
      ) : null}
    </div>
  );
}

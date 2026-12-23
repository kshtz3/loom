import {
  CheckCircle2,
  FileCheck2,
  GitCompare,
  MessageSquareWarning,
  ShieldAlert,
  ShieldCheck,
  Terminal,
  XCircle,
} from "lucide-react";
import { relTime, shortId } from "../core/format.ts";
import { SearchableSelect } from "../ui/searchable-select.tsx";
import { Badge, Card, EmptyState } from "../ui/shared.tsx";

export interface ApprovalRow {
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

export interface TaskRow {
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

export interface EvidenceRow {
  id: string;
  acceptance_criterion_id: string;
  evidence_type: string;
  checksum: string;
  storage_ref?: string;
  creator: string;
  created_at?: string;
}

export interface RiskClassRow {
  operation: string;
  risk_class: string;
  description?: string;
}

export type InboxItem =
  | { kind: "approval"; id: string; risk: string; title: string; subtitle: string; projectId: string; taskId?: string | null; timestamp?: string; raw: ApprovalRow }
  | { kind: "task"; id: string; risk: string; title: string; subtitle: string; projectId: string; taskId: string; timestamp?: string; raw: TaskRow };

export function riskTone(risk: string): "bad" | "warn" | "info" {
  const r = risk.toLowerCase();
  if (r === "high") return "bad";
  if (r === "medium") return "warn";
  return "info";
}

export function ApprovalDetailCard({
  selectedItem,
  diffLines,
  evidence,
  reasonInput,
  busyAction,
  onChangeReason,
  onDecision,
}: {
  selectedItem: InboxItem;
  diffLines: string[];
  evidence: EvidenceRow[];
  reasonInput: string;
  busyAction: boolean;
  onChangeReason: (next: string) => void;
  onDecision: (action: "approve" | "reject" | "changes") => void;
}) {
  return (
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
                <div key={idx} className={`diff-line ${line.startsWith("+") ? "add" : line.startsWith("-") ? "del" : ""}`}>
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
                    <div className="title">{ev.acceptance_criterion_id} ({ev.evidence_type})</div>
                    <div className="meta entity-id">sha256:{shortId(ev.checksum)} | by {ev.creator}</div>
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
            onChange={(e) => onChangeReason(e.target.value)}
            placeholder="Optional rationale for Approve, or required guidance for Request Changes / Reject..."
          />
        </label>

        <div className="entity-actions">
          <button type="button" className="btn primary" disabled={busyAction} onClick={() => onDecision("approve")}>
            <CheckCircle2 size={14} /><span>Approve</span>
          </button>
          <button type="button" className="btn" disabled={busyAction} onClick={() => onDecision("changes")}>
            <MessageSquareWarning size={14} /><span>Request Changes</span>
          </button>
          <button type="button" className="btn danger" disabled={busyAction} onClick={() => onDecision("reject")}>
            <XCircle size={14} /><span>Reject</span>
          </button>
        </div>
      </div>
    </Card>
  );
}

export function ApprovalsHistoryCard({ decidedApprovals }: { decidedApprovals: ApprovalRow[] }) {
  return (
    <Card title="Audit Trail &amp; Decided Approvals" sub="Immutable log of operator grants, denials, and expirations">
      {decidedApprovals.length === 0 ? (
        <EmptyState title="No decided approvals yet" />
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>ID</th><th>Risk</th><th>Operation</th><th>Target</th><th>Decision</th><th>Decided By</th><th>Reason</th><th>When</th>
              </tr>
            </thead>
            <tbody>
              {decidedApprovals.map((row) => (
                <tr key={row.id}>
                  <td className="entity-id">{shortId(row.id)}</td>
                  <td><Badge tone={riskTone(row.risk_class)}>{row.risk_class}</Badge></td>
                  <td className="entity-id">{row.operation}</td>
                  <td className="path">{row.target || "-"}</td>
                  <td><Badge tone={row.decision === "granted" ? "good" : "bad"}>{row.decision || row.status}</Badge></td>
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
  );
}

export function ApprovalsPolicyCard({
  riskClasses,
  onUpdateRisk,
}: {
  riskClasses: RiskClassRow[];
  onUpdateRisk: (operation: string, nextRisk: string) => void;
}) {
  return (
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
                  {rc.risk_class === "high" ? <ShieldAlert size={14} aria-hidden="true" /> : <ShieldCheck size={14} aria-hidden="true" />}
                  <strong className="entity-id">{rc.operation}</strong>
                  <Badge tone={riskTone(rc.risk_class)}>{rc.risk_class}</Badge>
                </div>
                {rc.description ? <div className="meta">{rc.description}</div> : null}
              </div>
              <SearchableSelect
                ariaLabel={`Risk class for ${rc.operation}`}
                value={rc.risk_class}
                onChange={(val) => onUpdateRisk(rc.operation, val)}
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
  );
}

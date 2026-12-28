import { useCallback, useEffect, useState, type ReactNode } from "react";
import {
  Activity, AlertCircle, Bot, CheckCircle2, ChevronDown, ChevronRight, ChevronUp,
  FolderKanban, FolderOpen, FolderPlus, GitCommitHorizontal, KeyRound, Play, RefreshCw, ShieldAlert, Sparkles,
} from "lucide-react";
import { api } from "../core/api-client.ts";
import { fmtNum, fmtUsd, relTime, shortId } from "../core/format.ts";
import { setProjectId, useConsoleStore, type ProjectSummary } from "../core/store.ts";
import { selectActivitySection, useWorkbenchStore } from "../core/workbench-store.ts";
import { navigate } from "../routes.ts";
import { Badge, Card, EmptyState, ErrorState, KpiCard, LoadingState } from "../ui/shared.tsx";

interface MapAgent {
  agent_id: string;
  name: string;
  role_id?: string | null;
  project_id?: string | null;
  state?: string | null;
  worktree: { task_id: string | null; branch: string } | null;
}

interface RunItem { id: string; task_id: string | null; project_id: string; status: string; }
interface FailedItem { id: string; project_id: string; error: string; }
interface CommitItem { sha: string; subject: string; author: string; timestamp: string; project_id: string; }
interface ShotItem { id: string; project_id: string; source?: string | null; created_at?: string | null; }

export interface DashboardSummary {
  generated_at: string;
  projects: { count: number };
  active_runs: { count: number; items: RunItem[] };
  agent_map: MapAgent[];
  pending_approvals: number;
  failed_executions: { count: number; items: FailedItem[] };
  container_health: { by_status: Record<string, number>; unreachable_projects: number };
  usage: { calls: number; input_tokens: number; output_tokens: number; cost_cents: number };
  recent_commits: CommitItem[];
  recent_screenshots: ShotItem[];
  daily_brief: { closed: number; stalled_agents: number; pending_approvals: number };
}

interface ChecklistAction { label: string; onClick: () => void; }
interface ChecklistItem { id: string; status: "done" | "pending" | "bad"; title: string; hint: string; actions: ChecklistAction[]; }
interface StartActionDef { id: string; label: string; desc: string; icon: ReactNode; featured?: boolean; onClick: () => void; }

const REFRESH_MS = 30000;
const SSE_DEBOUNCE_MS = 500;

/** Fill any section the server left out so the view never reads an undefined list. */
export function normalizeSummary(raw: Partial<DashboardSummary> | null | undefined): DashboardSummary {
  const r = raw && !Array.isArray(raw) ? raw : {};
  return {
    generated_at: r.generated_at || "",
    projects: r.projects || { count: 0 },
    active_runs: { count: r.active_runs?.count ?? 0, items: r.active_runs?.items ?? [] },
    agent_map: r.agent_map ?? [],
    pending_approvals: r.pending_approvals ?? 0,
    failed_executions: { count: r.failed_executions?.count ?? 0, items: r.failed_executions?.items ?? [] },
    container_health: {
      by_status: r.container_health?.by_status ?? {},
      unreachable_projects: r.container_health?.unreachable_projects ?? 0,
    },
    usage: r.usage || { calls: 0, input_tokens: 0, output_tokens: 0, cost_cents: 0 },
    recent_commits: r.recent_commits ?? [],
    recent_screenshots: r.recent_screenshots ?? [],
    daily_brief: r.daily_brief || { closed: 0, stalled_agents: 0, pending_approvals: 0 },
  };
}

const isValidItem = (item: { project_id?: string | null }, pid: string) => !pid || item.project_id === pid;
const isAgentLive = (a: MapAgent) => a.state === "connected" || a.state === "running" || a.worktree !== null;
function triggerOpenLocalFolder(): void {
  selectActivitySection("explorer");
  setTimeout(() => window.dispatchEvent(new CustomEvent("aide:open-folder")), 0);
}
function openAgentAutopilot(agent: MapAgent): void {
  if (agent.project_id) { setProjectId(agent.project_id); navigate(`/projects/${encodeURIComponent(agent.project_id)}`); return; }
  navigate("/projects");
}
function buildChecklist(args: {
  hasWorkspace: boolean; runtimeReady: boolean; agentCount: number; pendingApprovals: number;
  containersHealthy: boolean; containersUp: number; containerTotal: number; unreachable: number;
}): ChecklistItem[] {
  return [
    { id: "workspace", status: args.hasWorkspace ? "done" : "pending", title: args.hasWorkspace ? "Workspace ready" : "No workspace opened yet", hint: args.hasWorkspace ? "Project context is linked for agents." : "Open a local folder or register a project to begin.", actions: args.hasWorkspace ? [] : [{ label: "Open Folder", onClick: triggerOpenLocalFolder }, { label: "New Workspace", onClick: () => navigate("/projects") }] },
    { id: "runtime", status: args.runtimeReady ? "done" : "pending", title: args.runtimeReady ? "Runtime connected" : "No local runner or provider ready", hint: args.runtimeReady ? "Local model or runner is online." : "Start Ollama, connect a runner, or configure a key.", actions: args.runtimeReady ? [] : [{ label: "Connect Provider", onClick: () => navigate("/governance?tab=cells") }] },
    { id: "agents", status: args.agentCount > 0 ? "done" : "pending", title: args.agentCount > 0 ? "Agent fleet registered" : "No agents registered yet", hint: args.agentCount > 0 ? `${args.agentCount} agent(s) active in scope.` : "Register an agent or launch a Mission.", actions: args.agentCount > 0 ? [] : [{ label: "Manage Agents", onClick: () => navigate("/agents") }] },
    { id: "approvals", status: args.pendingApprovals === 0 ? "done" : "pending", title: args.pendingApprovals === 0 ? "Approvals queue clear" : "Supervisor sign-offs waiting", hint: args.pendingApprovals === 0 ? "No gated actions waiting." : "Review blocked actions so work can resume.", actions: args.pendingApprovals === 0 ? [] : [{ label: "Review Approvals", onClick: () => navigate("/approvals") }] },
    { id: "containers", status: args.containersHealthy ? "done" : "bad", title: args.containersHealthy ? "Sandbox containers healthy" : "Sandbox containers need attention", hint: `${args.containersUp} of ${args.containerTotal} running, ${args.unreachable} unreachable.`, actions: args.containersHealthy ? [] : [{ label: "Inspect Cells", onClick: () => navigate("/governance") }] },
  ];
}

function HeroSection({ sseConnected, degraded, autopilotTarget, onRefresh }: {
  sseConnected: boolean; degraded: boolean; autopilotTarget: string; onRefresh: () => void;
}) {
  const dotTone = degraded ? "warn" : sseConnected ? "live" : "";
  const statusLabel = degraded ? "Attention needed" : sseConnected ? "Live stream connected" : "Ready";
  const actions: StartActionDef[] = [
    { id: "open", label: "Open Local Folder", desc: "Browse files from disk", icon: <FolderOpen size={16} />, featured: true, onClick: triggerOpenLocalFolder },
    { id: "new", label: "New Workspace", desc: "Create or register a project", icon: <FolderPlus size={16} />, onClick: () => navigate("/projects") },
    { id: "provider", label: "Connect AI Provider", desc: "Keys, cells, and local models", icon: <KeyRound size={16} />, onClick: () => navigate("/governance?tab=cells") },
    { id: "mission", label: "Launch Mission", desc: "Start autopilot on a workspace", icon: <Sparkles size={16} />, onClick: () => navigate(autopilotTarget) },
  ];
  return (
    <header className="ide-home-hero ide-stagger-1">
      <div className="ide-home-hero-top">
        <div className="ide-home-brand-copy">
          <div className="ide-home-eyebrow">
            <span className={`ide-live-dot ${dotTone}`} aria-hidden="true" />
            <span>Loom</span>
            <span className="muted">{statusLabel}</span>
          </div>
          <h1 className="ide-home-title">Welcome to Loom</h1>
          <p className="ide-home-subtitle">
            Local-first autonomous engineering workspace for calm supervision, verified diffs, and clean delivery.
          </p>
        </div>
        <button className="btn ghost small" type="button" onClick={onRefresh}>
          <RefreshCw size={14} aria-hidden="true" />
          <span>Refresh</span>
        </button>
      </div>
      <div className="ide-start-grid" role="group" aria-label="Start actions">
        {actions.map((a) => (
          <button key={a.id} className={`ide-start-btn ${a.featured ? "featured" : ""}`} type="button" onClick={a.onClick}>
            <span className="ide-start-icon" aria-hidden="true">{a.icon}</span>
            <span className="ide-start-copy">
              <span className="ide-start-label">{a.label}</span>
              <span className="ide-start-desc">{a.desc}</span>
            </span>
          </button>
        ))}
      </div>
    </header>
  );
}

function NoticesStrip({ pendingApprovals, containersUp, containerTotal, unreachable, healthPct }: {
  pendingApprovals: number; containersUp: number; containerTotal: number; unreachable: number; healthPct: number;
}) {
  if (pendingApprovals <= 0 && unreachable <= 0 && healthPct >= 100) return null;
  return (
    <div className="stack">
      {pendingApprovals > 0 ? (
        <div className="notice warn row" role="status">
          <ShieldAlert size={16} aria-hidden="true" />
          <span className="grow">
            <strong>{pendingApprovals} pending approval(s)</strong> require supervisor sign-off before execution can resume.
          </span>
          <button className="btn small" type="button" onClick={() => navigate("/approvals")}>Review Approvals</button>
        </div>
      ) : null}
      {unreachable > 0 || healthPct < 100 ? (
        <div className="notice bad" role="alert">
          Container health degraded: {containersUp} of {containerTotal} running, {unreachable} project(s) unreachable.
        </div>
      ) : null}
    </div>
  );
}

function RecentWorkspacesPanel({ projects, activeProjectId, localRoot, localName }: {
  projects: ProjectSummary[]; activeProjectId: string; localRoot: string; localName: string;
}) {
  const visible = [...projects]
    .filter((p) => !p.deleted_at)
    .sort((a, b) => Number(Boolean(a.archived_at)) - Number(Boolean(b.archived_at)))
    .slice(0, 6);
  return (
    <section className="ide-panel ide-stagger-2" aria-labelledby="ide-recent-ws-heading">
      <div className="ide-panel-head">
        <div>
          <h2 id="ide-recent-ws-heading">Recent Workspaces</h2>
          <p className="ide-panel-sub">Select a workspace to switch context and open Autopilot.</p>
        </div>
        <button className="btn ghost small" type="button" onClick={() => navigate("/projects")}>View All</button>
      </div>
      {visible.length === 0 && !localRoot ? (
        <EmptyState title="No workspaces opened yet" how="Use Open Local Folder or New Workspace above to start building." />
      ) : (
        <ul className="ide-ws-list">
          {localRoot ? (
            <li>
              <button className="ide-ws-item" type="button" onClick={() => selectActivitySection("explorer")}>
                <FolderOpen className="ide-ws-icon" size={16} aria-hidden="true" />
                <span className="ide-ws-meta">
                  <span className="ide-ws-name">{localName || localRoot}</span>
                  <span className="ide-ws-path">{localRoot}</span>
                </span>
                <Badge tone="info">Local</Badge>
                <ChevronRight className="ide-ws-arrow" size={14} aria-hidden="true" />
              </button>
            </li>
          ) : null}
          {visible.map((p) => (
            <li key={p.id}>
              <button
                className={`ide-ws-item ${p.id === activeProjectId ? "active" : ""}`}
                type="button"
                onClick={() => { setProjectId(p.id); navigate(`/projects/${encodeURIComponent(p.id)}`); }}
              >
                <FolderKanban className="ide-ws-icon" size={16} aria-hidden="true" />
                <span className="ide-ws-meta">
                  <span className="ide-ws-name">{p.name}</span>
                  <span className="ide-ws-path">{p.root_path}</span>
                </span>
                {p.id === activeProjectId ? <Badge tone="good">Active</Badge> : null}
                <ChevronRight className="ide-ws-arrow" size={14} aria-hidden="true" />
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function ReadinessChecklistPanel({ items }: { items: ChecklistItem[] }) {
  const ready = items.filter((item) => item.status === "done").length;
  const allReady = ready === items.length;
  return (
    <section className="ide-panel ide-stagger-3" aria-labelledby="ide-readiness-heading">
      <div className="ide-panel-head">
        <div>
          <h2 id="ide-readiness-heading">Setup Pending</h2>
          <p className="ide-panel-sub">Workspace readiness checks for autonomous execution.</p>
        </div>
        <Badge tone={allReady ? "good" : "warn"}>{allReady ? "All ready" : `${ready} / ${items.length} ready`}</Badge>
      </div>
      <ul className="ide-check-list">
        {items.map((item) => (
          <li key={item.id} className={`ide-check-row ${item.status !== "done" ? "pending" : ""}`}>
            {item.status === "done"
              ? <CheckCircle2 className="ide-check-icon done" size={16} aria-hidden="true" />
              : <AlertCircle className={`ide-check-icon ${item.status}`} size={16} aria-hidden="true" />}
            <div className="ide-check-copy">
              <span className="ide-check-title">{item.title}</span>
              <span className="ide-check-hint">{item.hint}</span>
            </div>
            {item.actions.length > 0 ? (
              <div className="ide-check-actions">
                {item.actions.map((act) => (
                  <button key={act.label} className="btn small" type="button" onClick={act.onClick}>{act.label}</button>
                ))}
              </div>
            ) : null}
          </li>
        ))}
      </ul>
    </section>
  );
}

function CompactAgentAndCommitRows({ agents, commits }: { agents: MapAgent[]; commits: CommitItem[] }) {
  return (
    <>
      <div className="ide-sub-group">
        <div className="ide-sub-heading">
          <span>Agents ({agents.length})</span>
          <button className="btn ghost small" type="button" onClick={() => navigate("/agents")}>Manage</button>
        </div>
        {agents.length === 0 ? <div className="ide-panel-sub">No agents registered in this scope yet.</div> : (
          <ul className="ide-compact-list">
            {agents.slice(0, 4).map((ag) => (
              <li key={ag.agent_id} className="ide-compact-row">
                <Bot size={14} aria-hidden="true" />
                <strong className="ide-compact-main">{ag.name}</strong>
                <Badge tone={isAgentLive(ag) ? "good" : ag.state === "stalled" ? "bad" : "muted"}>{ag.state || "idle"}</Badge>
                <button className="btn ghost small" type="button" onClick={() => openAgentAutopilot(ag)} aria-label={`Open Autopilot for ${ag.name}`}>
                  <Play size={12} aria-hidden="true" />
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
      <div className="ide-sub-group">
        <div className="ide-sub-heading"><span>Recent Commits</span><span className="mono">{commits.length}</span></div>
        {commits.length === 0 ? <div className="ide-panel-sub">No recent commits yet.</div> : (
          <ul className="ide-compact-list">
            {commits.slice(0, 3).map((c) => (
              <li key={`${c.project_id}-${c.sha}`} className="ide-compact-row">
                <GitCommitHorizontal size={14} aria-hidden="true" />
                <span className="entity-id">{shortId(c.sha)}</span>
                <span className="ide-compact-main">{c.subject}</span>
                <span className="ide-panel-sub">{relTime(c.timestamp)}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </>
  );
}

function ActiveWorkPanel({ summary, agents, commits, shotsCount, showTelemetry, onToggleTelemetry }: {
  summary: DashboardSummary; agents: MapAgent[]; commits: CommitItem[]; shotsCount: number; showTelemetry: boolean; onToggleTelemetry: () => void;
}) {
  const tokens = summary.usage.input_tokens + summary.usage.output_tokens;
  return (
    <section className="ide-panel ide-stagger-3" aria-labelledby="ide-active-work-heading">
      <div className="ide-panel-head">
        <div>
          <h2 id="ide-active-work-heading">Active Agent Work</h2>
          <p className="ide-panel-sub">Compact live snapshot across runs, approvals, and recent commits.</p>
        </div>
        <Badge tone={summary.active_runs.count > 0 ? "info" : "muted"}>
          {summary.active_runs.count > 0 ? `${summary.active_runs.count} running` : "Idle"}
        </Badge>
      </div>
      <div className="ide-stat-strip">
        <div className="ide-mini-stat"><span className="ide-mini-stat-label">Active Runs</span><span className="ide-mini-stat-val">{summary.active_runs.count}</span></div>
        <div className="ide-mini-stat"><span className="ide-mini-stat-label">Pending Approvals</span><span className={`ide-mini-stat-val ${summary.pending_approvals > 0 ? "warn" : ""}`}>{summary.pending_approvals}</span></div>
        <div className="ide-mini-stat"><span className="ide-mini-stat-label">Failed Executions</span><span className={`ide-mini-stat-val ${summary.failed_executions.count > 0 ? "bad" : ""}`}>{summary.failed_executions.count}</span></div>
        <div className="ide-mini-stat"><span className="ide-mini-stat-label">Daily Brief Closed</span><span className="ide-mini-stat-val">{summary.daily_brief.closed}</span></div>
      </div>
      <div className="ide-usage-bar">
        <span>24h usage</span>
        <span><strong>{fmtUsd(summary.usage.cost_cents)}</strong> ({fmtNum(tokens)} tokens, {summary.usage.calls} calls)</span>
      </div>
      <CompactAgentAndCommitRows agents={agents} commits={commits} />
      <div className="ide-telemetry-foot">
        <span className="ide-panel-sub">Recent Screenshots: {shotsCount}</span>
        <button className="btn small" type="button" aria-expanded={showTelemetry} aria-controls="ide-full-telemetry" onClick={onToggleTelemetry}>
          <Activity size={13} aria-hidden="true" />
          <span>{showTelemetry ? "Hide Full Telemetry" : "Show Full Telemetry"}</span>
          {showTelemetry ? <ChevronUp size={13} aria-hidden="true" /> : <ChevronDown size={13} aria-hidden="true" />}
        </button>
      </div>
    </section>
  );
}

function TelemetryLists({ activeCount, runs, failed, commits, shots }: {
  activeCount: number; runs: RunItem[]; failed: FailedItem[]; commits: CommitItem[]; shots: ShotItem[];
}) {
  return (
    <div className="split">
      <div className="stack">
        <Card title="Active Runs" sub={`${activeCount} queued, claimed or running`}>
          {runs.length === 0 ? <EmptyState title="No active runs" how="Dispatch a task to see runs here." /> : (
            <ul className="list">{runs.map((r) => (
              <li key={r.id} className="item"><span className="grow entity-id">{shortId(r.id)}</span><span className="meta">{shortId(r.project_id)}</span><Badge tone="info">{r.status}</Badge></li>
            ))}</ul>
          )}
        </Card>
        <Card title="Failed Executions" sub="Last 24 hours">
          {failed.length === 0 ? <EmptyState title="All clear" how="No failed runs in the last 24 hours." /> : (
            <ul className="list attention">{failed.map((r) => (
              <li key={r.id} className="item"><div className="grow"><div className="title">{shortId(r.id)}</div><div className="meta">{shortId(r.project_id)} - {r.error || "no error text"}</div></div></li>
            ))}</ul>
          )}
        </Card>
      </div>
      <div className="stack">
        <Card title="Recent Commits" sub="Newest across projects">
          {commits.length === 0 ? <EmptyState title="No commits yet" /> : (
            <div className="feed">{commits.slice(0, 6).map((c) => (
              <div key={`${c.project_id}-${c.sha}`} className="feed-item"><span className="feed-time">{relTime(c.timestamp)}</span><span className="feed-kind">{shortId(c.sha)}</span><span className="feed-text">{c.subject}</span></div>
            ))}</div>
          )}
        </Card>
        <Card title="Recent Screenshots" sub="Evidence captured by agents">
          {shots.length === 0 ? <EmptyState title="No screenshots yet" how="Agents attach screenshots while verifying UI work." /> : (
            <ul className="list">{shots.slice(0, 5).map((s) => (
              <li key={s.id} className="item"><FolderKanban size={16} aria-hidden="true" /><span className="grow">{s.source || "capture"} - {shortId(s.project_id)}</span><span className="meta">{relTime(s.created_at)}</span></li>
            ))}</ul>
          )}
        </Card>
      </div>
    </div>
  );
}

function FullTelemetrySection({ summary, projectId, projectCount, agents, runs, failed, commits, shots }: {
  summary: DashboardSummary; projectId: string; projectCount: number; agents: MapAgent[]; runs: RunItem[]; failed: FailedItem[]; commits: CommitItem[]; shots: ShotItem[];
}) {
  const activeAgents = agents.filter(isAgentLive);
  const containerTotal = Object.values(summary.container_health.by_status).reduce((a, b) => a + b, 0);
  const containersUp = summary.container_health.by_status.running || 0;
  const healthPct = containerTotal > 0 ? (containersUp / containerTotal) * 100 : 100;
  const agentUtilPct = agents.length > 0 ? (activeAgents.length / agents.length) * 100 : 0;
  const tokens = summary.usage.input_tokens + summary.usage.output_tokens;
  const attention = failed.length + summary.pending_approvals + summary.daily_brief.stalled_agents;
  return (
    <section id="ide-full-telemetry" className="ide-telemetry-panel" aria-label="Full telemetry">
      <div className="grid cols-4">
        <KpiCard label="Workspaces" value={projectCount} hint={projectId ? `Focused: ${shortId(projectId)}` : "All workspaces active"} />
        <KpiCard label="Parallel Agents" value={`${activeAgents.length} / ${agents.length}`} hint={`${summary.active_runs.count} active run(s)`} percent={agentUtilPct} />
        <KpiCard label="Container Health" value={`${containersUp} / ${containerTotal}`} hint="Running containers" percent={healthPct} />
        <KpiCard label="Tokens and Cost (24h)" value={fmtUsd(summary.usage.cost_cents)} hint={`${fmtNum(tokens)} tokens, ${summary.usage.calls} calls`} />
      </div>
      <Card title="Daily Brief" sub="Last 24 hours" actions={<button className="btn small" type="button" onClick={() => navigate("/approvals")}>Approvals Inbox</button>}>
        <div className="grid cols-4">
          <KpiCard label="Tasks closed" value={summary.daily_brief.closed} />
          <KpiCard label="Stalled agents" value={summary.daily_brief.stalled_agents} />
          <KpiCard label="Failed runs" value={summary.failed_executions.count} />
          <KpiCard label="Needs attention" value={attention} />
        </div>
      </Card>
      <Card title="Parallel Agent Map" sub="Live agent lanes across your active workspaces" actions={<button className="btn small" type="button" onClick={() => navigate("/agents")}>Manage Agents</button>}>
        {agents.length === 0 ? <EmptyState title="No agents registered yet" how="Open Project Autopilot to launch a Mission." /> : (
          <div className="agent-lanes">
            {agents.slice(0, 8).map((ag) => (
              <div key={ag.agent_id} className={`agent-lane ${isAgentLive(ag) ? "running" : ""} ${ag.state === "stalled" ? "blocked" : ""}`}>
                <div className="row">
                  <Bot size={15} aria-hidden="true" /><strong>{ag.name}</strong><span className="spacer" />
                  <Badge tone={isAgentLive(ag) ? "good" : ag.state === "stalled" ? "bad" : "muted"}>{ag.state || "idle"}</Badge>
                </div>
                <div className="muted small">{ag.role_id || "no role"} - {ag.worktree ? ag.worktree.branch : "no active worktree"}</div>
                <div className="row">
                  <span className="entity-id">{shortId(ag.project_id || "global")}</span><span className="spacer" />
                  <button className="btn ghost small" type="button" onClick={() => openAgentAutopilot(ag)}><Play size={12} aria-hidden="true" /><span>Autopilot</span></button>
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>
      <TelemetryLists activeCount={summary.active_runs.count} runs={runs} failed={failed} commits={commits} shots={shots} />
    </section>
  );
}

export function CommandCenterView() {
  const { projectId, projects, liveEvents, health: systemHealth, sseConnected } = useConsoleStore();
  const { localWorkspaceRoot, localWorkspaceName } = useWorkbenchStore();
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [showTelemetry, setShowTelemetry] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    try {
      setSummary(normalizeSummary(await api.get<Partial<DashboardSummary>>("/api/dashboard/summary")));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load command center");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
    const timer = setInterval(load, REFRESH_MS);
    return () => clearInterval(timer);
  }, [load]);

  const latestEvent = liveEvents[0]?.id;
  useEffect(() => {
    if (!latestEvent) return undefined;
    const timer = setTimeout(load, SSE_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [latestEvent, load]);

  if (loading) return <LoadingState label="Loading Command Center..." />;
  if (error || !summary) return <ErrorState message={error || "No dashboard data"} onRetry={load} />;

  const agents = summary.agent_map.filter((a) => isValidItem(a, projectId));
  const runs = summary.active_runs.items.filter((r) => isValidItem(r, projectId));
  const failed = summary.failed_executions.items.filter((r) => isValidItem(r, projectId));
  const commits = summary.recent_commits.filter((c) => isValidItem(c, projectId));
  const shots = summary.recent_screenshots.filter((s) => isValidItem(s, projectId));
  const containerTotal = Object.values(summary.container_health.by_status).reduce((a, b) => a + b, 0);
  const containersUp = summary.container_health.by_status.running || 0;
  const healthPct = containerTotal > 0 ? (containersUp / containerTotal) * 100 : 100;
  const containersHealthy = summary.container_health.unreachable_projects === 0 && healthPct >= 100;
  const ollamaStatus = systemHealth?.ollama as { reachable?: boolean } | boolean | string | undefined;
  const runtimeReady =
    ollamaStatus === true ||
    ollamaStatus === "ok" ||
    (typeof ollamaStatus === "object" && ollamaStatus !== null && ollamaStatus.reachable === true) ||
    Number(systemHealth?.runners_online ?? 0) > 0;
  const visibleProjects = projects.filter((p) => !p.deleted_at);
  const autopilotTarget = projectId ? `/projects/${encodeURIComponent(projectId)}` : "/projects";
  const checklist = buildChecklist({
    hasWorkspace: visibleProjects.length > 0 || Boolean(localWorkspaceRoot),
    runtimeReady, agentCount: agents.length, pendingApprovals: summary.pending_approvals,
    containersHealthy, containersUp, containerTotal, unreachable: summary.container_health.unreachable_projects,
  });

  return (
    <div className="ide-home">
      <HeroSection sseConnected={sseConnected} degraded={!containersHealthy || summary.pending_approvals > 0} autopilotTarget={autopilotTarget} onRefresh={() => void load()} />
      <NoticesStrip pendingApprovals={summary.pending_approvals} containersUp={containersUp} containerTotal={containerTotal} unreachable={summary.container_health.unreachable_projects} healthPct={healthPct} />
      <div className="ide-home-main">
        <div className="ide-home-col">
          <RecentWorkspacesPanel projects={projects} activeProjectId={projectId} localRoot={localWorkspaceRoot} localName={localWorkspaceName} />
          <ReadinessChecklistPanel items={checklist} />
        </div>
        <div className="ide-home-col">
          <ActiveWorkPanel summary={summary} agents={agents} commits={commits} shotsCount={shots.length} showTelemetry={showTelemetry} onToggleTelemetry={() => setShowTelemetry((v) => !v)} />
        </div>
      </div>
      {showTelemetry ? (
        <FullTelemetrySection summary={summary} projectId={projectId} projectCount={visibleProjects.length || summary.projects.count} agents={agents} runs={runs} failed={failed} commits={commits} shots={shots} />
      ) : null}
    </div>
  );
}

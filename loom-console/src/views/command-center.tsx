import { useCallback, useEffect, useState } from "react";
import { Bot, FolderKanban, Play, RefreshCw, ShieldAlert, Sparkles } from "lucide-react";
import { api } from "../core/api-client.ts";
import { fmtNum, fmtUsd, relTime, shortId } from "../core/format.ts";
import { setProjectId, useConsoleStore } from "../core/store.ts";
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

interface RunItem {
  id: string;
  task_id: string | null;
  project_id: string;
  status: string;
}

interface FailedItem {
  id: string;
  project_id: string;
  error: string;
}

interface CommitItem {
  sha: string;
  subject: string;
  author: string;
  timestamp: string;
  project_id: string;
}

interface ShotItem {
  id: string;
  project_id: string;
  source?: string | null;
  created_at?: string | null;
}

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

function ownedBy(item: { project_id?: string | null }, projectId: string): boolean {
  return !projectId || item.project_id === projectId;
}

export function CommandCenterView() {
  const { projectId, projects, liveEvents } = useConsoleStore();
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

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

  const agents = summary.agent_map.filter((a) => ownedBy(a, projectId));
  const running = (a: MapAgent) => a.state === "connected" || a.state === "running" || a.worktree !== null;
  const activeAgents = agents.filter(running);
  const runs = summary.active_runs.items.filter((r) => ownedBy(r, projectId));
  const failed = summary.failed_executions.items.filter((r) => ownedBy(r, projectId));
  const commits = summary.recent_commits.filter((c) => ownedBy(c, projectId));
  const shots = summary.recent_screenshots.filter((s) => ownedBy(s, projectId));
  const health = summary.container_health;
  const containerTotal = Object.values(health.by_status).reduce((a, b) => a + b, 0);
  const containersUp = health.by_status.running || 0;
  const healthPct = containerTotal > 0 ? (containersUp / containerTotal) * 100 : 100;
  const agentUtilPct = agents.length > 0 ? (activeAgents.length / agents.length) * 100 : 0;
  const tokens = summary.usage.input_tokens + summary.usage.output_tokens;
  const attention = failed.length + summary.pending_approvals + summary.daily_brief.stalled_agents;
  const autopilotTarget = projectId ? `/projects/${encodeURIComponent(projectId)}` : "/projects";

  return (
    <div className="stack section-gap">
      <div className="view-head">
        <div>
          <h1>Command Center</h1>
          <p className="muted small">AIDE portfolio health, parallel SDLC agent lanes, and supervisor control plane.</p>
        </div>
        <div className="row">
          <button className="btn ghost" type="button" onClick={load}>
            <RefreshCw size={14} />
            <span>Refresh</span>
          </button>
          <button className="btn primary" type="button" onClick={() => navigate(autopilotTarget)}>
            <Sparkles size={14} />
            <span>Open Autopilot</span>
          </button>
        </div>
      </div>

      {summary.pending_approvals > 0 ? (
        <div className="notice warn row" role="status">
          <ShieldAlert size={16} aria-hidden="true" />
          <span className="grow">
            <strong>{summary.pending_approvals} pending approval(s)</strong> require supervisor sign-off before execution can resume.
          </span>
          <button className="btn small" type="button" onClick={() => navigate("/approvals")}>
            Review Approvals
          </button>
        </div>
      ) : null}

      {health.unreachable_projects > 0 || healthPct < 100 ? (
        <div className="notice bad" role="alert">
          Container health degraded: {containersUp} of {containerTotal} running, {health.unreachable_projects} project(s) unreachable.
        </div>
      ) : null}

      <div className="grid cols-4">
        <KpiCard
          label="Workspaces"
          value={projects.length || summary.projects.count}
          hint={projectId ? `Focused: ${shortId(projectId)}` : "All workspaces active"}
        />
        <KpiCard
          label="Parallel Agents"
          value={`${activeAgents.length} / ${agents.length}`}
          hint={`${summary.active_runs.count} active run(s)`}
          percent={agentUtilPct}
        />
        <KpiCard
          label="Container Health"
          value={`${containersUp} / ${containerTotal}`}
          hint="Running containers"
          percent={healthPct}
        />
        <KpiCard
          label="Tokens and Cost (24h)"
          value={fmtUsd(summary.usage.cost_cents)}
          hint={`${fmtNum(tokens)} tokens, ${summary.usage.calls} calls`}
        />
      </div>

      <Card
        title="Daily Brief"
        sub="Last 24 hours"
        actions={
          <button className="btn small" type="button" onClick={() => navigate("/approvals")}>
            Approvals Inbox
          </button>
        }
      >
        <div className="grid cols-4">
          <KpiCard label="Tasks closed" value={summary.daily_brief.closed} />
          <KpiCard label="Stalled agents" value={summary.daily_brief.stalled_agents} />
          <KpiCard label="Failed runs" value={summary.failed_executions.count} />
          <KpiCard label="Needs attention" value={attention} />
        </div>
      </Card>

      <Card
        title="Parallel Agent Map"
        sub="Live agent lanes across your active workspaces"
        actions={
          <button className="btn small" type="button" onClick={() => navigate("/agents")}>
            Manage Agents
          </button>
        }
      >
        {agents.length === 0 ? (
          <EmptyState
            title="No agents registered yet"
            how="Open Project Autopilot to launch a Mission or register a sandbox agent."
          />
        ) : (
          <div className="agent-lanes">
            {agents.slice(0, 8).map((ag) => {
              const live = running(ag);
              const stalled = ag.state === "stalled";
              return (
                <div key={ag.agent_id} className={`agent-lane ${live ? "running" : ""} ${stalled ? "blocked" : ""}`}>
                  <div className="row">
                    <Bot size={15} />
                    <strong>{ag.name}</strong>
                    <span className="spacer" />
                    <Badge tone={live ? "good" : stalled ? "bad" : "muted"}>{ag.state || "idle"}</Badge>
                  </div>
                  <div className="muted small">
                    {ag.role_id || "no role"} - {ag.worktree ? ag.worktree.branch : "no active worktree"}
                  </div>
                  <div className="row">
                    <span className="entity-id">{shortId(ag.project_id || "global")}</span>
                    <span className="spacer" />
                    <button
                      className="btn ghost small"
                      type="button"
                      onClick={() => {
                        if (ag.project_id) {
                          setProjectId(ag.project_id);
                          navigate(`/projects/${encodeURIComponent(ag.project_id)}`);
                        } else {
                          navigate("/projects");
                        }
                      }}
                    >
                      <Play size={12} />
                      <span>Autopilot</span>
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </Card>

      <div className="split">
        <div className="stack">
          <Card title="Active Runs" sub={`${summary.active_runs.count} queued, claimed or running`}>
            {runs.length === 0 ? (
              <EmptyState title="No active runs" how="Dispatch a task to see runs here." />
            ) : (
              <ul className="list">
                {runs.map((r) => (
                  <li key={r.id} className="item">
                    <span className="grow entity-id">{shortId(r.id)}</span>
                    <span className="meta">{shortId(r.project_id)}</span>
                    <Badge tone="info">{r.status}</Badge>
                  </li>
                ))}
              </ul>
            )}
          </Card>
          <Card title="Failed Executions" sub="Last 24 hours">
            {failed.length === 0 ? (
              <EmptyState title="All clear" how="No failed runs in the last 24 hours." />
            ) : (
              <ul className="list attention">
                {failed.map((r) => (
                  <li key={r.id} className="item">
                    <div className="grow">
                      <div className="title">{shortId(r.id)}</div>
                      <div className="meta">{shortId(r.project_id)} - {r.error || "no error text"}</div>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>

        <div className="stack">
          <Card title="Recent Commits" sub="Newest across projects">
            {commits.length === 0 ? (
              <EmptyState title="No commits yet" />
            ) : (
              <div className="feed">
                {commits.slice(0, 6).map((c) => (
                  <div key={`${c.project_id}-${c.sha}`} className="feed-item">
                    <span className="feed-time">{relTime(c.timestamp)}</span>
                    <span className="feed-kind">{shortId(c.sha)}</span>
                    <span className="feed-text">{c.subject}</span>
                  </div>
                ))}
              </div>
            )}
          </Card>
          <Card title="Recent Screenshots" sub="Evidence captured by agents">
            {shots.length === 0 ? (
              <EmptyState title="No screenshots yet" how="Agents attach screenshots while verifying UI work." />
            ) : (
              <ul className="list">
                {shots.slice(0, 5).map((s) => (
                  <li key={s.id} className="item">
                    <FolderKanban size={16} />
                    <span className="grow">{s.source || "capture"} - {shortId(s.project_id)}</span>
                    <span className="meta">{relTime(s.created_at)}</span>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      </div>
    </div>
  );
}
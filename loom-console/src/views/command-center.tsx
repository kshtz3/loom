import { useCallback, useEffect, useState } from "react";
import { Bot, FolderKanban, Play, RefreshCw, ShieldAlert, Sparkles } from "lucide-react";
import { api } from "../core/api-client.ts";
import { relTime, shortId } from "../core/format.ts";
import { pushToast, setProjectId, useConsoleStore } from "../core/store.ts";
import { navigate } from "../routes.ts";
import { Badge, Card, EmptyState, ErrorState, KpiCard, LoadingState } from "../ui/shared.tsx";

interface AgentItem {
  id: string;
  display_name: string;
  runtime: string;
  model?: string;
  state?: string;
  status?: string;
  project_id?: string | null;
  role_id?: string | null;
}

interface TaskItem {
  id: string;
  title: string;
  status: string;
  priority?: string;
  project_id: string;
  assigned_agent_name?: string | null;
}

interface EventItem {
  id?: string;
  kind: string;
  message?: string;
  summary?: string;
  created_at?: string;
  project_id?: string | null;
}

interface ApprovalSummary {
  id: string;
  operation: string;
  risk_class: string;
  status: string;
}

export function CommandCenterView() {
  const { projectId, projects } = useConsoleStore();
  const [agents, setAgents] = useState<AgentItem[]>([]);
  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [events, setEvents] = useState<EventItem[]>([]);
  const [pendingApprovals, setPendingApprovals] = useState<ApprovalSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
      const apQs = projectId
        ? `?project_id=${encodeURIComponent(projectId)}&status=pending`
        : "?status=pending";
      const [ag, tk, ev, ap] = await Promise.all([
        api.get<AgentItem[]>(`/api/agents${qs}`).catch(() => []),
        api.get<TaskItem[]>(`/api/tasks${qs}`).catch(() => []),
        api.get<EventItem[]>(`/api/events${qs}`).catch(() => []),
        api.get<ApprovalSummary[]>(`/api/approvals${apQs}`).catch(() => []),
      ]);
      setAgents(Array.isArray(ag) ? ag : []);
      setTasks(Array.isArray(tk) ? tk : []);
      setEvents(Array.isArray(ev) ? ev : []);
      setPendingApprovals(Array.isArray(ap) ? ap : []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load command center");
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    load();
    const timer = setInterval(load, 6000);
    return () => clearInterval(timer);
  }, [load]);

  if (loading) return <LoadingState label="Loading Command Center..." />;
  if (error) return <ErrorState message={error} onRetry={load} />;

  const activeAgents = agents.filter((a) => a.state === "connected" || a.status === "running");
  const doneTasks = tasks.filter((t) => t.status === "done").length;
  const blockedTasks = tasks.filter((t) => t.status === "blocked" || t.status === "failed");
  const reviewTasks = tasks.filter((t) => t.status === "in_review");
  const completionPct = tasks.length > 0 ? Math.round((doneTasks / tasks.length) * 100) : 0;
  const agentUtilPct = agents.length > 0 ? Math.round((activeAgents.length / agents.length) * 100) : 0;
  const autopilotTarget = projectId ? `/projects/${encodeURIComponent(projectId)}` : "/projects";

  return (
    <div className="stack section-gap">
      <div className="view-head">
        <div>
          <h1>Command Center</h1>
          <p className="muted small">Portfolio health, parallel SDLC agent lanes, and supervisor control plane.</p>
        </div>
        <div className="row">
          <button className="btn" type="button" onClick={load}>
            <RefreshCw size={14} />
            <span>Refresh</span>
          </button>
          <button className="btn primary" type="button" onClick={() => navigate(autopilotTarget)}>
            <Sparkles size={14} />
            <span>Open Autopilot</span>
          </button>
        </div>
      </div>

      {pendingApprovals.length > 0 ? (
        <div className="notice warn row" role="status">
          <ShieldAlert size={16} aria-hidden="true" />
          <span className="grow">
            <strong>{pendingApprovals.length} pending approval(s)</strong> require supervisor sign-off before execution can resume.
          </span>
          <button className="btn small" type="button" onClick={() => navigate("/approvals")}>
            Review Approvals
          </button>
        </div>
      ) : null}

      <div className="grid cols-4">
        <KpiCard
          label="Workspaces"
          value={projects.length}
          hint={projectId ? `Focused: ${shortId(projectId)}` : "All workspaces active"}
        />
        <KpiCard
          label="Parallel Agents"
          value={`${activeAgents.length} / ${agents.length}`}
          hint="Connected & running"
          percent={agentUtilPct}
        />
        <KpiCard
          label="Task Completion"
          value={`${doneTasks} / ${tasks.length}`}
          hint={`${reviewTasks.length} in review`}
          percent={completionPct}
        />
        <KpiCard
          label="Attention"
          value={blockedTasks.length + reviewTasks.length + pendingApprovals.length}
          hint={`${pendingApprovals.length} approvals, ${blockedTasks.length} blocked`}
        />
      </div>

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
            {agents.slice(0, 6).map((ag) => {
              const running = ag.state === "connected" || ag.status === "running";
              const blocked = ag.status === "blocked" || ag.status === "failed";
              return (
                <div
                  key={ag.id}
                  className={`agent-lane ${running ? "running" : ""} ${blocked ? "blocked" : ""}`}
                >
                  <div className="row">
                    <Bot size={15} />
                    <strong>{ag.display_name}</strong>
                    <span className="spacer" />
                    <Badge tone={running ? "good" : blocked ? "bad" : "muted"}>
                      {ag.state || ag.status || "idle"}
                    </Badge>
                  </div>
                  <div className="muted small">
                    {ag.runtime}{ag.model ? ` - ${ag.model}` : ""}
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
        <Card title="Live Event Stream" sub="Recent orchestration and workspace activity">
          {events.length === 0 ? (
            <EmptyState title="No recent events" how="Dispatch tasks or start an agent run to see live events." />
          ) : (
            <div className="feed">
              {events.slice(0, 8).map((ev, idx) => (
                <div key={ev.id || `${ev.kind}-${idx}`} className="feed-item">
                  <span className="feed-time">{relTime(ev.created_at)}</span>
                  <span className="feed-kind">{ev.kind}</span>
                  <span className="feed-text">{ev.message || ev.summary || "-"}</span>
                </div>
              ))}
            </div>
          )}
        </Card>

        <div className="stack">
          <Card
            title="Attention"
            sub="Blocked tasks and pending reviews"
            actions={
              <button className="btn small" type="button" onClick={() => navigate("/approvals")}>
                Approvals Inbox
              </button>
            }
          >
            {blockedTasks.length === 0 && reviewTasks.length === 0 ? (
              <EmptyState title="All clear" how="No blocked tasks or pending reviews." />
            ) : (
              <ul className="list attention">
                {[...blockedTasks, ...reviewTasks].slice(0, 5).map((t) => (
                  <li key={t.id} className="item">
                    <div className="grow">
                      <div className="title">{t.title}</div>
                      <div className="meta">
                        {shortId(t.project_id)} - {t.status}
                        {t.assigned_agent_name ? ` - ${t.assigned_agent_name}` : ""}
                      </div>
                    </div>
                    <button className="btn small" type="button" onClick={() => navigate("/approvals")}>
                      Review
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card
            title="Workspaces"
            sub="Jump into a project's Autopilot cockpit"
            actions={
              <button className="btn small" type="button" onClick={() => navigate("/projects")}>
                All Projects
              </button>
            }
          >
            {projects.length === 0 ? (
              <EmptyState title="No workspaces yet" how="Create a project in Project Autopilot to start." />
            ) : (
              <ul className="list">
                {projects.slice(0, 4).map((p) => (
                  <li key={p.id} className="item">
                    <FolderKanban size={16} />
                    <div className="grow">
                      <div className="title">{p.name}</div>
                      <div className="meta path">{p.root_path}</div>
                    </div>
                    <button
                      className="btn small"
                      type="button"
                      onClick={() => {
                        setProjectId(p.id);
                        pushToast(`Switched to ${p.name}`, "info");
                        navigate(`/projects/${encodeURIComponent(p.id)}`);
                      }}
                    >
                      Autopilot
                    </button>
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

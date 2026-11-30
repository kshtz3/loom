import { useCallback, useEffect, useState } from "react";
import { Bot, Code2, FolderKanban, Play, RefreshCw } from "lucide-react";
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

export function CommandCenterView() {
  const { projectId, projects } = useConsoleStore();
  const [agents, setAgents] = useState<AgentItem[]>([]);
  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [events, setEvents] = useState<EventItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
      const [ag, tk, ev] = await Promise.all([
        api.get<AgentItem[]>(`/api/agents${qs}`).catch(() => []),
        api.get<TaskItem[]>(`/api/tasks${qs}`).catch(() => []),
        api.get<EventItem[]>(`/api/events${qs}`).catch(() => []),
      ]);
      setAgents(Array.isArray(ag) ? ag : []);
      setTasks(Array.isArray(tk) ? tk : []);
      setEvents(Array.isArray(ev) ? ev : []);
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

  return (
    <div className="stack section-gap">
      <div className="row">
        <div>
          <h1>Command Center</h1>
          <p className="muted small">Multi-workspace IDE &amp; parallel agent control plane</p>
        </div>
        <span className="spacer" />
        <button className="btn" type="button" onClick={load}>
          <RefreshCw size={14} />
          <span>Refresh</span>
        </button>
        <button className="btn primary" type="button" onClick={() => navigate("/ide")}>
          <Code2 size={14} />
          <span>Open IDE Workbench</span>
        </button>
      </div>

      <div className="grid cols-4">
        <KpiCard
          label="Workspaces"
          value={projects.length}
          hint={projectId ? `Focused: ${projectId}` : "All workspaces active"}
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
          value={blockedTasks.length + reviewTasks.length}
          hint={`${blockedTasks.length} blocked/failed`}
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
            how="Start a Mission in Orchestrator or register a sandbox/IDE agent."
          />
        ) : (
          <div className="agent-lanes">
            {agents.slice(0, 8).map((ag) => {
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
                    {ag.runtime} {ag.model ? `• ${ag.model}` : ""} {ag.role_id ? `• ${ag.role_id}` : ""}
                  </div>
                  <div className="row">
                    <span className="entity-id">{shortId(ag.project_id || "global")}</span>
                    <span className="spacer" />
                    <button
                      className="btn small"
                      type="button"
                      onClick={() => {
                        if (ag.project_id) setProjectId(ag.project_id);
                        navigate("/ide");
                      }}
                    >
                      <Play size={12} />
                      <span>Workspace</span>
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </Card>

      <div className="split">
        <Card title="Live Event Stream" sub="Recent orchestration, tool, and workspace activity">
          {events.length === 0 ? (
            <EmptyState title="No recent events" how="Dispatch tasks or start an agent run to see live events." />
          ) : (
            <div className="feed">
              {events.slice(0, 20).map((ev, idx) => (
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
          <Card title="Daily Brief & Attention" sub="What stalled, what needs review, quick jump">
            {blockedTasks.length === 0 && reviewTasks.length === 0 ? (
              <EmptyState title="All clear" how="No blocked tasks or pending reviews." />
            ) : (
              <ul className="list attention">
                {[...blockedTasks, ...reviewTasks].slice(0, 6).map((t) => (
                  <li key={t.id} className="item">
                    <div className="grow">
                      <div className="title">{t.title}</div>
                      <div className="meta">
                        {t.project_id} • {t.status} {t.assigned_agent_name ? `• ${t.assigned_agent_name}` : ""}
                      </div>
                    </div>
                    <button className="btn small" type="button" onClick={() => navigate("/tasks")}>
                      Open
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card
            title="Workspaces"
            sub="Jump straight into any project IDE"
            actions={
              <button className="btn small" type="button" onClick={() => navigate("/projects")}>
                All Projects
              </button>
            }
          >
            {projects.length === 0 ? (
              <EmptyState title="No workspaces yet" how="Create a project in Projects to start." />
            ) : (
              <ul className="list">
                {projects.slice(0, 5).map((p) => (
                  <li key={p.id} className="item">
                    <FolderKanban size={16} />
                    <div className="grow">
                      <div className="title">{p.name}</div>
                      <div className="meta path">{p.root_path}</div>
                    </div>
                    <button
                      className="btn small primary"
                      type="button"
                      onClick={() => {
                        setProjectId(p.id);
                        pushToast(`Switched to ${p.name}`, "info");
                        navigate("/ide");
                      }}
                    >
                      IDE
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

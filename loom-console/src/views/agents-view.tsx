import { useCallback, useEffect, useState } from "react";
import { Pause, Play, RefreshCw, Square } from "lucide-react";
import { api } from "../core/api-client.ts";
import { pushToast, useConsoleStore } from "../core/store.ts";
import { Badge, Card, EmptyState, ErrorState, LoadingState } from "../ui/shared.tsx";

interface AgentRow {
  id: string;
  display_name: string;
  runtime: string;
  model?: string;
  state?: string;
  status?: string;
  project_id?: string | null;
  role_id?: string | null;
  max_concurrency?: number;
  accepting_work?: boolean;
}

interface WorkspaceTopologyRow {
  id: string;
  name: string;
  paused: boolean;
  activeAgents: number;
  maxConcurrency: number | null;
}

function normalizeTopology(raw: unknown): WorkspaceTopologyRow[] {
  const list = Array.isArray(raw)
    ? raw
    : (raw as { workspaces?: unknown[]; topology?: unknown[] } | null)?.workspaces
      ?? (raw as { topology?: unknown[] } | null)?.topology
      ?? [];
  if (!Array.isArray(list)) return [];
  return list
    .map((item) => {
      if (!item || typeof item !== "object") return null;
      const row = item as Record<string, unknown>;
      const id = String(row.workspace_id ?? row.project_id ?? row.id ?? "");
      if (!id) return null;
      const stateStr = String(row.state ?? row.status ?? "").toLowerCase();
      const paused = Boolean(row.paused ?? row.throttled ?? (stateStr === "paused" || stateStr === "throttled"));
      const activeAgents = Number(row.active_agents ?? row.agent_count ?? row.running ?? 0);
      const maxRaw = row.max_concurrency ?? row.concurrency_limit;
      const maxConcurrency = typeof maxRaw === "number" ? maxRaw : null;
      return {
        id,
        name: String(row.name ?? row.workspace_name ?? id),
        paused,
        activeAgents: Number.isFinite(activeAgents) ? activeAgents : 0,
        maxConcurrency,
      };
    })
    .filter((entry): entry is WorkspaceTopologyRow => entry !== null);
}

export function AgentsView() {
  const { projectId } = useConsoleStore();
  const [agents, setAgents] = useState<AgentRow[]>([]);
  const [topology, setTopology] = useState<WorkspaceTopologyRow[]>([]);
  const [throttlingId, setThrottlingId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
      const [rows, topo] = await Promise.all([
        api.get<AgentRow[]>(`/api/agents${qs}`),
        api.get<unknown>("/api/swarms/topology").catch(() => ({ workspaces: [] })),
      ]);
      setAgents(Array.isArray(rows) ? rows : []);
      setTopology(normalizeTopology(topo));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load agents");
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  const act = async (agentId: string, action: "pause" | "resume" | "stop") => {
    try {
      await api.post(`/api/agents/${encodeURIComponent(agentId)}/${action}`);
      pushToast(`Agent ${agentId} ${action}d`, "good");
      void load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : `Failed to ${action}`, "bad");
    }
  };

  const toggleThrottle = async (ws: WorkspaceTopologyRow) => {
    const nextPaused = !ws.paused;
    setThrottlingId(ws.id);
    try {
      await api.post("/api/swarms/throttle", {
        workspace_id: ws.id,
        project_id: ws.id,
        paused: nextPaused,
        action: nextPaused ? "pause" : "resume",
      });
      pushToast(`Workspace ${ws.name} ${nextPaused ? "paused" : "resumed"}`, "good");
      await load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to update workspace throttle", "bad");
    } finally {
      setThrottlingId(null);
    }
  };

  if (loading) return <LoadingState label="Loading Agents..." />;
  if (error) return <ErrorState message={error} onRetry={load} />;

  return (
    <div className="stack">
      <div className="row">
        <h1>Agents &amp; Swarm Control</h1>
        <span className="spacer" />
        <button className="btn" type="button" onClick={load}>
          <RefreshCw size={14} />
          <span>Refresh</span>
        </button>
      </div>

      <Card
        title="Swarm Topology & Workspace Throttle"
        sub="Pause or resume agent dispatch per workspace"
        actions={<Badge tone="muted">{topology.length} workspace(s)</Badge>}
      >
        {topology.length === 0 ? (
          <EmptyState
            title="No active swarm workspaces"
            how="Workspaces appear here when agents or swarms are registered."
          />
        ) : (
          <div className="stack">
            {topology.map((ws) => (
              <div key={ws.id} className="item">
                <div className="grow">
                  <div className="title">{ws.name}</div>
                  <div className="meta">
                    Active agents: {ws.activeAgents} | Max concurrency: {ws.maxConcurrency ?? "auto"}
                  </div>
                </div>
                <div className="row">
                  <Badge tone={ws.paused ? "warn" : "good"}>
                    {ws.paused ? "Paused" : "Active"}
                  </Badge>
                  <button
                    className="btn small"
                    type="button"
                    disabled={throttlingId === ws.id}
                    onClick={() => toggleThrottle(ws)}
                  >
                    {ws.paused ? <Play size={12} /> : <Pause size={12} />}
                    <span>{ws.paused ? "Resume" : "Pause"}</span>
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>

      {agents.length === 0 ? (
        <EmptyState title="No agents registered" how="Start a Mission or launch a sandbox/IDE agent." />
      ) : (
        <div className="card-grid">
          {agents.map((ag) => (
            <Card
              key={ag.id}
              title={ag.display_name}
              sub={`${ag.runtime} • ${ag.id}`}
              actions={
                <Badge tone={ag.state === "connected" || ag.status === "running" ? "good" : "muted"}>
                  {ag.state || ag.status || "idle"}
                </Badge>
              }
            >
              <div className="stack">
                <dl className="kv">
                  <dt>Project</dt><dd>{ag.project_id || "global"}</dd>
                  <dt>Role</dt><dd>{ag.role_id || "general"}</dd>
                  <dt>Model</dt><dd>{ag.model || "default"}</dd>
                  <dt>Concurrency</dt><dd>{ag.max_concurrency ?? 1}</dd>
                </dl>
                <div className="entity-actions">
                  <button className="btn small" type="button" onClick={() => act(ag.id, "pause")}>
                    <Pause size={12} /> Pause
                  </button>
                  <button className="btn small" type="button" onClick={() => act(ag.id, "resume")}>
                    <Play size={12} /> Resume
                  </button>
                  <button className="btn small danger" type="button" onClick={() => act(ag.id, "stop")}>
                    <Square size={12} /> Stop
                  </button>
                </div>
              </div>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}

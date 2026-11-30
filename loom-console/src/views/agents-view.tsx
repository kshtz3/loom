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

export function AgentsView() {
  const { projectId } = useConsoleStore();
  const [agents, setAgents] = useState<AgentRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
      const rows = await api.get<AgentRow[]>(`/api/agents${qs}`);
      setAgents(Array.isArray(rows) ? rows : []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load agents");
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    load();
  }, [load]);

  const act = async (agentId: string, action: "pause" | "resume" | "stop") => {
    try {
      await api.post(`/api/agents/${encodeURIComponent(agentId)}/${action}`);
      pushToast(`Agent ${agentId} ${action}d`, "good");
      load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : `Failed to ${action}`, "bad");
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

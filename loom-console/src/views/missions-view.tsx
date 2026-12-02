import { useCallback, useEffect, useState } from "react";
import { RefreshCw, XCircle } from "lucide-react";
import { api } from "../core/api-client.ts";
import { relTime } from "../core/format.ts";
import { pushToast, useConsoleStore } from "../core/store.ts";
import { Badge, Card, EmptyState, ErrorState, LoadingState } from "../ui/shared.tsx";

interface MissionItem {
  id: string;
  project_id: string;
  objective: string;
  status: string;
  created_at?: string;
}

export function MissionsView() {
  const { projectId } = useConsoleStore();
  const [missions, setMissions] = useState<MissionItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
      const rows = await api.get<MissionItem[]>(`/api/missions${qs}`);
      setMissions(Array.isArray(rows) ? rows : []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load missions");
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  const cancelMission = async (id: string) => {
    try {
      await api.post(`/api/missions/${encodeURIComponent(id)}/cancel`);
      pushToast("Mission cancelled", "info");
      void load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Cancel failed", "bad");
    }
  };

  if (loading) return <LoadingState label="Loading Missions..." />;
  if (error) return <ErrorState message={error} onRetry={load} />;

  return (
    <div className="stack">
      <div className="row">
        <h1>Missions</h1>
        <span className="spacer" />
        <button className="btn" type="button" onClick={load}>
          <RefreshCw size={14} />
          <span>Refresh</span>
        </button>
      </div>
      {missions.length === 0 ? (
        <EmptyState title="No missions yet" how="Launch one from the Orchestrator view." />
      ) : (
        <div className="stack">
          {missions.map((m) => (
            <Card
              key={m.id}
              title={m.objective}
              sub={`${m.project_id} • ${m.id} • ${relTime(m.created_at)}`}
              actions={
                <>
                  <Badge tone={m.status === "completed" ? "good" : m.status === "failed" ? "bad" : "info"}>
                    {m.status}
                  </Badge>
                  {m.status === "running" || m.status === "planning" ? (
                    <button className="btn small danger" type="button" onClick={() => cancelMission(m.id)}>
                      <XCircle size={12} /> Cancel
                    </button>
                  ) : null}
                </>
              }
            >
              <span className="muted small">Mission tracked by hierarchical orchestrator.</span>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}

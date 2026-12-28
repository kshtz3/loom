import { useCallback, useEffect, useState } from "react";
import { Play, RefreshCw, RotateCw, Square } from "lucide-react";

import { api } from "../core/api-client.ts";
import { Badge, EmptyState } from "../ui/shared.tsx";

interface ProjectContainer {
  id: string;
  name: string;
  image: string;
  status: string;
  task_id?: string | null;
}

interface ContainerStats {
  id: string;
  cpu_percent: number;
  memory_bytes: number;
  memory_limit_bytes: number;
  pids?: number | null;
}

const STATS_POLL_MS = 5000;

function formatMiB(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 MiB";
  return `${Math.round(bytes / (1024 * 1024))} MiB`;
}

export function ProjectContainersPanel({ projectId }: { projectId: string }) {
  const [containers, setContainers] = useState<ProjectContainer[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [stats, setStats] = useState<ContainerStats | null>(null);
  const [logs, setLogs] = useState("");
  const [message, setMessage] = useState("");
  const [busyId, setBusyId] = useState<string | null>(null);

  const pid = encodeURIComponent(projectId);

  const loadContainers = useCallback(async () => {
    try {
      const rows = await api.get<ProjectContainer[]>(`/api/projects/${pid}/containers`);
      const list = Array.isArray(rows) ? rows : [];
      setContainers(list);
      setSelectedId((prev) => (prev && list.some((c) => c.id === prev) ? prev : list[0]?.id || ""));
    } catch (err) {
      setMessage(`Failed to load containers: ${err instanceof Error ? err.message : String(err)}`);
    }
  }, [pid]);

  const loadDetails = useCallback(
    async (cid: string) => {
      const enc = encodeURIComponent(cid);
      const [s, l] = await Promise.all([
        api.get<ContainerStats>(`/api/projects/${pid}/containers/${enc}/stats`).catch(() => null),
        api.get<{ logs?: string }>(`/api/projects/${pid}/containers/${enc}/logs?tail=200`).catch(() => ({ logs: "" })),
      ]);
      setStats(s);
      setLogs(l?.logs || "");
    },
    [pid],
  );

  useEffect(() => {
    void loadContainers();
  }, [loadContainers]);

  useEffect(() => {
    if (!selectedId) {
      setStats(null);
      setLogs("");
      return;
    }
    void loadDetails(selectedId);
    const timer = window.setInterval(() => {
      void api
        .get<ContainerStats>(`/api/projects/${pid}/containers/${encodeURIComponent(selectedId)}/stats`)
        .then((next) => setStats(next))
        .catch(() => {});
    }, STATS_POLL_MS);
    return () => window.clearInterval(timer);
  }, [loadDetails, pid, selectedId]);

  async function operate(cid: string, action: "start" | "stop" | "restart") {
    setBusyId(cid);
    setMessage("");
    try {
      await api.post(`/api/projects/${pid}/containers/${encodeURIComponent(cid)}/${action}`, {});
      setMessage(`Container ${action} requested.`);
      await loadContainers();
      await loadDetails(cid);
    } catch (err) {
      setMessage(`Container ${action} failed: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="stack">
      <div className="row wrap">
        <button className="btn ghost small" type="button" onClick={() => void loadContainers()}>
          <RefreshCw size={12} /> Refresh Containers
        </button>
        {message ? <span className="muted">{message}</span> : null}
      </div>

      {containers.length === 0 ? (
        <EmptyState title="No project containers" how="Containers appear here when sandbox tasks run." />
      ) : (
        containers.map((ctr) => {
          const busy = busyId === ctr.id;
          const tone = ctr.status === "running" ? "good" : "muted";
          return (
            <div key={ctr.id} className="item">
              <div className="grow">
                <button
                  className="btn ghost small"
                  type="button"
                  onClick={() => setSelectedId(ctr.id)}
                >
                  {ctr.name || ctr.id}
                </button>
                <div className="meta">
                  <Badge tone={tone}>{ctr.status}</Badge> {ctr.image}
                  {ctr.task_id ? ` | task ${ctr.task_id}` : ""}
                </div>
              </div>
              <div className="row">
                <button className="btn small" type="button" disabled={busy} onClick={() => void operate(ctr.id, "start")}>
                  <Play size={12} /> Start
                </button>
                <button className="btn small" type="button" disabled={busy} onClick={() => void operate(ctr.id, "restart")}>
                  <RotateCw size={12} /> Restart
                </button>
                <button className="btn small danger" type="button" disabled={busy} onClick={() => void operate(ctr.id, "stop")}>
                  <Square size={12} /> Stop
                </button>
              </div>
            </div>
          );
        })
      )}

      {selectedId ? (
        <div className="stack">
          <div className="muted">
            {stats
              ? `CPU: ${stats.cpu_percent.toFixed(1)}% | Memory: ${formatMiB(stats.memory_bytes)} / ${formatMiB(stats.memory_limit_bytes)} | PIDs: ${stats.pids ?? "n/a"}`
              : "Stats unavailable for selected container."}
          </div>
          <pre className="ide-terminal">{logs || "No container log output yet."}</pre>
        </div>
      ) : null}
    </div>
  );
}

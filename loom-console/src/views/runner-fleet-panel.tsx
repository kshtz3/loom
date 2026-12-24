import { useCallback, useEffect, useState } from "react";
import { Cpu, HardDrive, PauseCircle, PlayCircle, RefreshCw, Server } from "lucide-react";
import { api } from "../core/api-client.ts";
import { relTime } from "../core/format.ts";
import { pushToast } from "../core/store.ts";
import { Badge, Card, EmptyState } from "../ui/shared.tsx";

export interface RunnerFleetNode {
  node_id: string;
  arch: string;
  gpu: boolean;
  tags: string[];
  max_sandboxes: number;
  active_sandboxes: number;
  status: "ready" | "draining" | "offline" | string;
  healthy: boolean;
  has_capacity: boolean;
  load_ratio: number | null;
  last_heartbeat: string;
  cpu_percent?: number | null;
  memory_percent?: number | null;
}

export interface RunnerFleetResponse {
  total_nodes: number;
  ready_nodes: number;
  draining_nodes: number;
  offline_nodes: number;
  total_capacity: number;
  active_sandboxes: number;
  nodes: RunnerFleetNode[];
}

function statusTone(status: string): "good" | "warn" | "bad" | "muted" {
  if (status === "ready") return "good";
  if (status === "draining") return "warn";
  if (status === "offline") return "bad";
  return "muted";
}

function formatPercent(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "n/a";
  return `${Math.round(value)}%`;
}

export function RunnerFleetPanel() {
  const [fleet, setFleet] = useState<RunnerFleetResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [busyNodeId, setBusyNodeId] = useState<string | null>(null);

  const loadFleet = useCallback(async () => {
    try {
      const data = await api.get<RunnerFleetResponse>("/api/runners/fleet");
      setFleet(data);
    } catch {
      setFleet(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadFleet();
  }, [loadFleet]);

  const setDrainState = async (nodeId: string, action: "drain" | "uncordon") => {
    setBusyNodeId(nodeId);
    try {
      await api.post(`/api/runners/${encodeURIComponent(nodeId)}/${action}`);
      pushToast(
        action === "drain" ? `Draining runner ${nodeId}` : `Uncordoned runner ${nodeId}`,
        action === "drain" ? "info" : "good",
      );
      await loadFleet();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : `Failed to ${action} ${nodeId}`, "bad");
    } finally {
      setBusyNodeId(null);
    }
  };

  const nodes = Array.isArray(fleet?.nodes) ? fleet.nodes : [];

  return (
    <Card
      title="Runner Fleet Federation"
      sub="Persisted runner nodes with CPU/RAM/GPU telemetry and zero-downtime drain controls"
      actions={
        <div className="row gap-sm">
          {fleet ? (
            <>
              <Badge tone="good">{fleet.ready_nodes} ready</Badge>
              {fleet.draining_nodes > 0 ? <Badge tone="warn">{fleet.draining_nodes} draining</Badge> : null}
              {fleet.offline_nodes > 0 ? <Badge tone="bad">{fleet.offline_nodes} offline</Badge> : null}
              <Badge tone="info">
                {fleet.active_sandboxes}/{fleet.total_capacity} sandboxes
              </Badge>
            </>
          ) : null}
          <button
            type="button"
            className="btn ghost small"
            aria-label="Refresh runner fleet"
            onClick={() => void loadFleet()}
          >
            <RefreshCw size={12} /> Refresh
          </button>
        </div>
      }
    >
      {loading ? (
        <div className="muted small">Loading runner fleet...</div>
      ) : nodes.length === 0 ? (
        <EmptyState
          title="No federated runners registered"
          how="Send a heartbeat to POST /api/runners/heartbeat to register a node."
        />
      ) : (
        <div className="grid-2">
          {nodes.map((node) => {
            const isDraining = node.status === "draining";
            const busy = busyNodeId === node.node_id;
            return (
              <div key={node.node_id} className="item stack gap-sm" data-runner-node={node.node_id}>
                <div className="row">
                  <Server size={14} aria-hidden="true" />
                  <strong className="mono">{node.node_id}</strong>
                  <Badge tone="muted">{node.arch}</Badge>
                  {node.gpu ? <Badge tone="info">GPU</Badge> : null}
                  <span className="spacer" />
                  <Badge tone={statusTone(node.status)}>{node.status}</Badge>
                </div>

                <div className="row gap-sm small muted">
                  <span className="row gap-xs">
                    <Cpu size={12} aria-hidden="true" />
                    <span>CPU {formatPercent(node.cpu_percent)}</span>
                  </span>
                  <span className="row gap-xs">
                    <HardDrive size={12} aria-hidden="true" />
                    <span>RAM {formatPercent(node.memory_percent)}</span>
                  </span>
                  <span className="mono">
                    Sandboxes {node.active_sandboxes}/{node.max_sandboxes}
                  </span>
                  <span className="spacer" />
                  <span>{relTime(node.last_heartbeat)}</span>
                </div>

                <div className="row gap-sm">
                  <div className="row gap-xs grow">
                    {node.tags.map((tag) => (
                      <Badge key={tag} tone="muted">{tag}</Badge>
                    ))}
                  </div>
                  {isDraining ? (
                    <button
                      type="button"
                      className="btn small primary"
                      disabled={busy}
                      onClick={() => void setDrainState(node.node_id, "uncordon")}
                    >
                      <PlayCircle size={12} /> Uncordon
                    </button>
                  ) : (
                    <button
                      type="button"
                      className="btn small"
                      disabled={busy}
                      onClick={() => void setDrainState(node.node_id, "drain")}
                    >
                      <PauseCircle size={12} /> Drain
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </Card>
  );
}

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Background,
  Controls,
  Handle,
  Position,
  ReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { RefreshCw, X } from "lucide-react";
import { api } from "../core/api-client.ts";
import { useConsoleStore } from "../core/store.ts";
import { injectOrchestratorPrompt, setWorkbenchState, useWorkbenchStore } from "../core/workbench-store.ts";
import { Badge, EmptyState, LoadingState } from "../ui/shared.tsx";

interface BackendTopoNode {
  id: string;
  tier?: string;
  label?: string;
  position?: { x: number; y: number };
  data?: Record<string, unknown>;
}

interface BackendTopoEdge {
  id: string;
  source: string;
  target: string;
  label?: string;
  animated?: boolean;
  data?: Record<string, unknown>;
}

interface TopologyPayload {
  project_id: string;
  tiers?: string[];
  nodes: BackendTopoNode[];
  edges: BackendTopoEdge[];
  summary?: Record<string, unknown>;
}

export interface AideTopoNodeData extends Record<string, unknown> {
  label: string;
  tier: string;
  status: string;
  subtitle?: string;
  raw?: Record<string, unknown>;
}

type AideNode = Node<AideTopoNodeData, "aideNode">;

function resolveNodeStatus(raw: Record<string, unknown> | undefined): string {
  if (!raw) return "idle";
  if (typeof raw.status === "string" && raw.status) return raw.status;
  if (typeof raw.loop_status === "string" && raw.loop_status) return raw.loop_status;
  if (raw.active_task_id) return "working";
  if (typeof raw.state === "string" && raw.state) {
    if (raw.state === "connected") return "working";
    return raw.state;
  }
  return "idle";
}

function statusBadgeTone(status: string): "good" | "warn" | "bad" | "info" | "muted" {
  const s = status.toLowerCase();
  if (s === "pass" || s === "verified" || s === "gate_pass" || s === "done") return "good";
  if (s === "working" || s === "running" || s === "thinking" || s === "active") return "info";
  if (s === "stale" || s === "paused" || s === "pending") return "warn";
  if (s === "fail" || s === "failed" || s === "error") return "bad";
  return "muted";
}

function AideTopologyNode({ data, selected }: NodeProps<AideNode>) {
  const statusClass = data.status.toLowerCase().replace(/[^a-z0-9_-]/g, "");
  return (
    <div
      className={`wb-topo-node tier-${data.tier} status-${statusClass} ${selected ? "selected" : ""}`}
      data-node-status={data.status}
    >
      <Handle type="target" position={Position.Left} className="wb-topo-handle" />
      <div className="wb-topo-node-head">
        <span className="wb-topo-tier-tag">{data.tier.replace("_", " ")}</span>
        <Badge tone={statusBadgeTone(data.status)}>{data.status}</Badge>
      </div>
      <div className="wb-topo-node-label">{data.label}</div>
      {data.subtitle ? <div className="wb-topo-node-sub">{data.subtitle}</div> : null}
      <Handle type="source" position={Position.Right} className="wb-topo-handle" />
    </div>
  );
}

const NODE_TYPES = { aideNode: AideTopologyNode };

function buildSubtitle(raw: Record<string, unknown> | undefined): string {
  if (!raw) return "";
  if (typeof raw.active_task_title === "string" && raw.active_task_title) return raw.active_task_title;
  if (typeof raw.loop_phase === "string" && raw.loop_phase) return `Phase: ${raw.loop_phase}`;
  if (typeof raw.role_id === "string" && raw.role_id) return raw.role_id;
  if (typeof raw.verified_count === "number") {
    return `${raw.verified_count} ok / ${Number(raw.stale_count ?? 0)} stale`;
  }
  if (typeof raw.active_keys === "number") return `${raw.active_keys} active key(s)`;
  return "";
}

export function AgentTopologyCanvas({ projectId }: { projectId: string }) {
  const { streamTopics } = useConsoleStore();
  const { selectedNodeId } = useWorkbenchStore();
  const [payload, setPayload] = useState<TopologyPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadTopology = useCallback(async () => {
    if (!projectId) {
      setPayload(null);
      setError(null);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const data = await api.get<TopologyPayload>(
        `/api/projects/${encodeURIComponent(projectId)}/topology`,
      );
      if (data && Array.isArray(data.nodes)) {
        setPayload(data);
      } else {
        setPayload({ project_id: projectId, nodes: [], edges: [] });
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load topology");
      setPayload(null);
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void loadTopology();
  }, [loadTopology]);

  const activeFlows = useMemo(() => {
    const edgeSet = new Set<string>();
    const nodeStatusMap = new Map<string, string>();
    for (const evt of streamTopics.topology_flow.slice(0, 12)) {
      const d = evt.data;
      if (!d) continue;
      if (typeof d.edge_id === "string") edgeSet.add(d.edge_id);
      if (typeof d.source === "string" && typeof d.target === "string") {
        edgeSet.add(`${d.source}->${d.target}`);
      }
      if (typeof d.node_id === "string" && typeof d.status === "string") {
        nodeStatusMap.set(d.node_id, d.status);
      }
    }
    return { edgeSet, nodeStatusMap };
  }, [streamTopics.topology_flow]);

  const nodes = useMemo<AideNode[]>(() => {
    const rawNodes = payload?.nodes || [];
    return rawNodes.map((n, idx) => {
      const tier = n.tier || "specialists";
      const overrideStatus = activeFlows.nodeStatusMap.get(n.id);
      const status = overrideStatus || resolveNodeStatus(n.data);
      return {
        id: n.id,
        type: "aideNode",
        position: n.position || { x: idx * 240, y: 80 },
        selected: n.id === selectedNodeId,
        data: {
          label: n.label || n.id,
          tier,
          status,
          subtitle: buildSubtitle(n.data),
          raw: n.data,
        },
      };
    });
  }, [payload, activeFlows.nodeStatusMap, selectedNodeId]);

  const edges = useMemo<Edge[]>(() => {
    const rawEdges = payload?.edges || [];
    return rawEdges.map((e) => {
      const liveFlow =
        Boolean(e.animated) ||
        activeFlows.edgeSet.has(e.id) ||
        activeFlows.edgeSet.has(`${e.source}->${e.target}`);
      return {
        id: e.id,
        source: e.source,
        target: e.target,
        label: e.label,
        animated: liveFlow,
        className: liveFlow ? "wb-topo-edge active" : "wb-topo-edge",
      };
    });
  }, [payload, activeFlows.edgeSet]);

  const selectedNode = useMemo(
    () => nodes.find((n) => n.id === selectedNodeId) || null,
    [nodes, selectedNodeId],
  );

  if (!projectId) {
    return (
      <div className="wb-dock-pad">
        <EmptyState
          title="No project selected"
          how="Choose a workspace to inspect its live Incoming -> Orchestrator -> Specialists -> Gates topology."
        />
      </div>
    );
  }

  return (
    <div className="wb-topo-wrap">
      <div className="wb-topo-toolbar">
        <div className="row gap-sm">
          <Badge tone={streamTopics.topology_flow.length > 0 ? "good" : "muted"}>
            {streamTopics.topology_flow.length > 0
              ? `${streamTopics.topology_flow.length} live flow(s)`
              : "Topology Snapshot"}
          </Badge>
          <span className="muted small">{nodes.length} nodes | {edges.length} edges</span>
        </div>
        <button
          type="button"
          className="btn ghost small"
          aria-label="Refresh topology"
          onClick={() => void loadTopology()}
        >
          <RefreshCw size={13} />
        </button>
      </div>

      {loading ? <LoadingState label="Loading agent topology..." /> : null}
      {error ? <div className="notice bad">{error}</div> : null}

      {!loading && !error && nodes.length === 0 ? (
        <div className="wb-dock-pad">
          <EmptyState
            title="No topology nodes returned"
            how="Start a mission or register agents for this workspace to populate the live flow graph."
          />
        </div>
      ) : (
        <div className="wb-topo-canvas" aria-label="Live animated agent topology canvas">
          <ReactFlow
            nodes={nodes}
            edges={edges}
            nodeTypes={NODE_TYPES}
            fitView
            nodesDraggable={false}
            nodesConnectable={false}
            proOptions={{ hideAttribution: true }}
            onNodeClick={(_evt, node) => setWorkbenchState({ selectedNodeId: node.id })}
          >
            <Background gap={20} size={1} />
            <Controls showInteractive={false} />
          </ReactFlow>
        </div>
      )}

      {selectedNode ? (
        <div className="wb-topo-inspector" role="region" aria-label="Selected topology node inspector">
          <div className="row">
            <strong>{selectedNode.data.label}</strong>
            <Badge tone={statusBadgeTone(selectedNode.data.status)}>{selectedNode.data.status}</Badge>
            <span className="spacer" />
            <button
              type="button"
              className="btn ghost small"
              aria-label="Close node inspector"
              onClick={() => setWorkbenchState({ selectedNodeId: null })}
            >
              <X size={13} />
            </button>
          </div>
          <div className="muted small mono">{selectedNode.id} | tier: {selectedNode.data.tier}</div>
          {selectedNode.data.subtitle ? <div className="small">{selectedNode.data.subtitle}</div> : null}
          {selectedNode.data.raw ? (
            <pre className="log wb-topo-raw">{JSON.stringify(selectedNode.data.raw, null, 2)}</pre>
          ) : null}
          <div className="row end">
            <button
              type="button"
              className="btn small"
              onClick={() =>
                injectOrchestratorPrompt(
                  `Inspect status and next action for topology node "${selectedNode.data.label}" (${selectedNode.id}).`,
                )
              }
            >
              Ask Orchestrator
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
}

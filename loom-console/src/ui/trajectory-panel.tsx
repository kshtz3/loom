import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  AlertCircle,
  ArrowRight,
  Bot,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Circle,
  Clock,
  Cpu,
  GitCommitHorizontal,
  Loader2,
  MessageSquareText,
  Pause,
  Play,
  RefreshCw,
  SkipBack,
  SkipForward,
  Square,
  Terminal,
  Wrench,
} from "lucide-react";
import { api, subscribeSse } from "../core/api-client.ts";
import { relTime, shortId } from "../core/format.ts";
import { pushToast, useConsoleStore } from "../core/store.ts";
import { Badge, EmptyState, LoadingState } from "./shared.tsx";

export type StepStatus = "pending" | "in_progress" | "done" | "failed";

export interface ChecklistItem {
  id: string;
  title: string;
  status: StepStatus;
  detail?: string;
}

export interface ReasoningStep {
  id: string;
  kind: "reasoning" | "tool_call" | "handoff" | "event";
  title: string;
  actor: string;
  status: string;
  timestamp?: string;
  summary: string;
  details?: string;
  latencyMs?: number | null;
  runId?: string;
  metaTags?: string[];
}

interface LoopStatusPayload {
  loop_id?: string;
  project_id?: string;
  goal?: string;
  mode?: string;
  status?: string;
  iteration?: number;
  phase_index?: number;
  phase?: string;
  phases_completed?: string[];
  failure_streak?: number;
  no_progress_streak?: number;
  approval_id?: string | null;
  pause_reason?: string | null;
  updated_at?: string;
}

interface DecisionRow {
  id: string;
  project_id?: string | null;
  kind: string;
  model?: string;
  latency_ms?: number | null;
  summary?: string;
  output?: Record<string, unknown>;
  accepted?: string[];
  rejected?: string[];
  error?: string | null;
  created_at?: string;
}

interface TaskRow {
  id: string;
  title: string;
  status: string;
  priority?: number | string;
  assigned_agent_name?: string | null;
  updated_at?: string;
}

interface AgentRow {
  id: string;
  display_name: string;
  runtime: string;
  model?: string;
  state?: string;
  status?: string;
  role_id?: string | null;
  home_project_id?: string | null;
  project_id?: string | null;
  max_concurrency?: number;
  ide?: string;
}

interface RunRow {
  id: string;
  task_id?: string | null;
  kind?: string;
  agent_id?: string | null;
  status: string;
  cwd?: string;
  exit_code?: number | null;
  finish_reason?: string | null;
  result_text?: string;
  error?: string | null;
  created_at?: string;
  started_at?: string;
  finished_at?: string;
}

interface RunLogRow {
  id?: number | string;
  stream?: string;
  line?: string;
  text?: string;
  created_at?: string;
}

interface AgentMessageRow {
  id: string;
  project_id?: string;
  task_id?: string | null;
  mission_id?: string | null;
  sender_agent_id?: string;
  sender?: string;
  recipient_agent_id?: string | null;
  recipient?: string | null;
  message_type?: string;
  kind?: string;
  payload?: Record<string, unknown>;
  body?: string;
  status?: string;
  created_at?: string;
  acked_at?: string | null;
}

interface EventRow {
  id?: string | number;
  kind: string;
  message?: string;
  summary?: string;
  actor?: string;
  created_at?: string;
  ts?: string;
}

const LOOP_PHASES = [
  "understand",
  "research",
  "requirements",
  "plan",
  "execute",
  "verify",
  "repair",
  "integrate",
  "evaluate",
  "continue",
];

function unwrapArray<T>(raw: unknown): T[] {
  if (Array.isArray(raw)) return raw as T[];
  if (raw && typeof raw === "object" && "data" in raw) {
    const inner = (raw as { data?: unknown }).data;
    if (Array.isArray(inner)) return inner as T[];
  }
  return [];
}

function mapTaskToStepStatus(status: string): StepStatus {
  if (status === "done") return "done";
  if (status === "running" || status === "claimed" || status === "in_review") return "in_progress";
  if (status === "blocked" || status === "failed") return "failed";
  return "pending";
}

function stepTone(status: StepStatus): "good" | "info" | "bad" | "muted" {
  if (status === "done") return "good";
  if (status === "in_progress") return "info";
  if (status === "failed") return "bad";
  return "muted";
}

function StepIcon({ status }: { status: StepStatus }) {
  if (status === "done") return <CheckCircle2 size={14} className="step-icon-done" aria-hidden="true" />;
  if (status === "in_progress") return <Loader2 size={14} className="step-icon-active" aria-hidden="true" />;
  if (status === "failed") return <AlertCircle size={14} className="step-icon-failed" aria-hidden="true" />;
  return <Circle size={14} className="step-icon-pending" aria-hidden="true" />;
}

export function LiveStepChecklist({
  title,
  items,
}: {
  title: string;
  items: ChecklistItem[];
}) {
  const doneCount = items.filter((i) => i.status === "done").length;
  const pct = items.length > 0 ? Math.round((doneCount / items.length) * 100) : 0;

  return (
    <div className="step-checklist-card">
      <div className="step-checklist-head">
        <strong>{title}</strong>
        <span className="muted small">{doneCount} / {items.length} done ({pct}%)</span>
      </div>
      <progress className="progress-meter slim" value={pct} max={100} aria-label={title} />
      {items.length === 0 ? (
        <div className="muted small">No active steps yet.</div>
      ) : (
        <ul className="step-checklist" aria-label={title}>
          {items.map((item) => (
            <li key={item.id} className={`step-check-row step-state-${item.status}`}>
              <StepIcon status={item.status} />
              <div className="grow">
                <span className="step-check-title">{item.title}</span>
                {item.detail ? <span className="step-check-detail">{item.detail}</span> : null}
              </div>
              <Badge tone={stepTone(item.status)}>{item.status.replace("_", " ")}</Badge>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function CollapsibleStepCard({
  step,
  defaultOpen = false,
  logs,
  onExpand,
}: {
  step: ReasoningStep;
  defaultOpen?: boolean;
  logs?: RunLogRow[];
  onExpand?: (step: ReasoningStep) => void;
}) {
  const [open, setOpen] = useState(defaultOpen);

  const toggle = () => {
    const next = !open;
    setOpen(next);
    if (next && onExpand) {
      onExpand(step);
    }
  };

  const icon =
    step.kind === "tool_call" ? (
      <Wrench size={13} aria-hidden="true" />
    ) : step.kind === "handoff" ? (
      <MessageSquareText size={13} aria-hidden="true" />
    ) : step.kind === "reasoning" ? (
      <Cpu size={13} aria-hidden="true" />
    ) : (
      <Activity size={13} aria-hidden="true" />
    );

  const tone =
    step.status === "failed" || step.status === "error"
      ? "bad"
      : step.status === "completed" || step.status === "done" || step.status === "ok"
      ? "good"
      : step.status === "running"
      ? "info"
      : "muted";

  return (
    <div className={`step-card ${open ? "open" : ""}`}>
      <button
        type="button"
        className="step-card-head"
        aria-expanded={open}
        onClick={toggle}
      >
        <span className="step-chevron">
          {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
        </span>
        <span className="step-kind-icon">{icon}</span>
        <span className="step-card-title">{step.title}</span>
        <span className="spacer" />
        {step.latencyMs ? <span className="muted small">{step.latencyMs}ms</span> : null}
        <Badge tone={tone}>{step.status}</Badge>
        <span className="muted small">{relTime(step.timestamp)}</span>
      </button>
      {open ? (
        <div className="step-card-body">
          <div className="step-meta-row">
            <span className="entity-id">{step.actor}</span>
            {step.metaTags?.map((tag) => (
              <Badge key={tag} tone="muted">{tag}</Badge>
            ))}
          </div>
          <p className="step-summary">{step.summary}</p>
          {step.details ? <pre className="log">{step.details}</pre> : null}
          {logs && logs.length > 0 ? (
            <div className="log" aria-label="Tool execution logs">
              {logs.slice(-30).map((entry, idx) => (
                <div
                  key={entry.id ?? idx}
                  className={
                    entry.stream === "stderr" ? "l-error" : entry.stream === "tool" ? "l-tool" : "l-text"
                  }
                >
                  {entry.line || entry.text || ""}
                </div>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

export interface TrajectoryPanelProps {
  projectId: string;
  compact?: boolean;
  onSteerPrompt?: (prompt: string) => void;
}

export function TrajectoryPanel({ projectId, compact = false, onSteerPrompt }: TrajectoryPanelProps) {
  const { token } = useConsoleStore();
  const [tab, setTab] = useState<"steps" | "swarm" | "timeline">("steps");
  const [loopStatus, setLoopStatus] = useState<LoopStatusPayload | null>(null);
  const [decisions, setDecisions] = useState<DecisionRow[]>([]);
  const [tasks, setTasks] = useState<TaskRow[]>([]);
  const [agents, setAgents] = useState<AgentRow[]>([]);
  const [runs, setRuns] = useState<RunRow[]>([]);
  const [agentMessages, setAgentMessages] = useState<AgentMessageRow[]>([]);
  const [events, setEvents] = useState<EventRow[]>([]);
  const [runLogsMap, setRunLogsMap] = useState<Record<string, RunLogRow[]>>({});
  const [scrubIndex, setScrubIndex] = useState<number | null>(null);
  const [sseLive, setSseLive] = useState(false);
  const [loading, setLoading] = useState(true);
  const [busyLoop, setBusyLoop] = useState(false);

  const load = useCallback(async () => {
    const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
    try {
      const [loopRes, decRes, tkRes, agRes, runRes, evRes, msgV1Res, msgLegacyRes] = await Promise.all([
        projectId
          ? api.get<LoopStatusPayload>(`/api/orchestrator/loop/status?project_id=${encodeURIComponent(projectId)}`).catch(() => null)
          : Promise.resolve(null),
        api.get<DecisionRow[]>(`/api/orchestrator/decisions${qs}${qs ? "&" : "?"}limit=20`).catch(() => []),
        api.get<TaskRow[]>(`/api/tasks${qs}`).catch(() => []),
        api.get<AgentRow[]>(`/api/agents${qs}`).catch(() => []),
        api.get<RunRow[]>(`/api/runs${qs}${qs ? "&" : "?"}limit=20`).catch(() => []),
        api.get<EventRow[]>(`/api/events${qs}${qs ? "&" : "?"}limit=30`).catch(() => []),
        projectId
          ? api.get<unknown>(`/api/v1/agent-messages?project_id=${encodeURIComponent(projectId)}`).catch(() => [])
          : Promise.resolve([]),
        api.get<AgentMessageRow[]>(`/api/messages${qs}`).catch(() => []),
      ]);

      setLoopStatus(loopRes);
      setDecisions(Array.isArray(decRes) ? decRes : []);
      setTasks(Array.isArray(tkRes) ? tkRes : []);
      setAgents(Array.isArray(agRes) ? agRes : []);
      setRuns(Array.isArray(runRes) ? runRes : []);
      setEvents(Array.isArray(evRes) ? evRes : []);

      const v1Msgs = unwrapArray<AgentMessageRow>(msgV1Res);
      const legacyMsgs = Array.isArray(msgLegacyRes) ? msgLegacyRes : [];
      setAgentMessages(v1Msgs.length > 0 ? v1Msgs : legacyMsgs);
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    setLoading(true);
    setScrubIndex(null);
    void load();
    const timer = setInterval(() => void load(), 8000);
    return () => clearInterval(timer);
  }, [load]);

  useEffect(() => {
    if (!token) {
      setSseLive(false);
      return;
    }
    const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
    const close = subscribeSse(`/api/v1/events${qs}`, {
      onOpen: () => setSseLive(true),
      onError: () => setSseLive(false),
      onEvent: () => {
        void load();
      },
    });
    return () => {
      setSseLive(false);
      close();
    };
  }, [token, projectId, load]);

  const fetchRunLogs = useCallback(async (step: ReasoningStep) => {
    if (!step.runId || runLogsMap[step.runId]) return;
    const rows = await api.get<RunLogRow[]>(`/api/runs/${encodeURIComponent(step.runId)}/logs`).catch(() => []);
    setRunLogsMap((prev) => ({ ...prev, [step.runId as string]: Array.isArray(rows) ? rows : [] }));
  }, [runLogsMap]);

  const triggerLoop = async (action: "step" | "run") => {
    if (!projectId) return;
    setBusyLoop(true);
    try {
      await api.post(`/api/orchestrator/loop/${action}`, {
        project_id: projectId,
        operator_action: true,
      });
      pushToast(`Autonomous loop ${action} triggered`, "good");
      await load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : `Loop ${action} failed`, "bad");
    } finally {
      setBusyLoop(false);
    }
  };

  const actAgent = async (agentId: string, action: "pause" | "resume" | "stop") => {
    try {
      await api.post(`/api/agents/${encodeURIComponent(agentId)}/${action}`);
      pushToast(`Agent ${agentId} ${action}d`, "good");
      await load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : `Failed to ${action} agent`, "bad");
    }
  };

  const spawnSubAgent = async () => {
    if (!projectId) return;
    setBusyLoop(true);
    try {
      await api.post(`/api/projects/${encodeURIComponent(projectId)}/spawn-sub-agent`, {
        project_id: projectId,
      });
      pushToast("Sub-agent spawned", "good");
      await load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Sub-agent spawn failed", "bad");
    } finally {
      setBusyLoop(false);
    }
  };

  const ackMessage = async (msg: AgentMessageRow) => {
    try {
      if (msg.sender_agent_id) {
        await api.post(`/api/v1/agent-messages/${encodeURIComponent(msg.id)}/ack`);
      } else {
        await api.post(`/api/messages/${encodeURIComponent(msg.id)}/ack`);
      }
      pushToast("Handoff message acknowledged", "good");
      await load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Acknowledge failed", "bad");
    }
  };

  const loopChecklist = useMemo<ChecklistItem[]>(() => {
    const completed = new Set(loopStatus?.phases_completed || []);
    const activePhase = loopStatus?.phase || "";
    const isRunning = loopStatus?.status === "running";
    const isEscalated = loopStatus?.status === "escalated";
    return LOOP_PHASES.map((phase) => {
      let status: StepStatus = "pending";
      if (completed.has(phase)) status = "done";
      else if (phase === activePhase && isEscalated) status = "failed";
      else if (phase === activePhase && isRunning) status = "in_progress";
      return {
        id: `phase-${phase}`,
        title: phase.charAt(0).toUpperCase() + phase.slice(1),
        status,
        detail: phase === activePhase && loopStatus?.pause_reason ? loopStatus.pause_reason : undefined,
      };
    });
  }, [loopStatus]);

  const taskChecklist = useMemo<ChecklistItem[]>(() => {
    return tasks.slice(0, 8).map((t) => ({
      id: t.id,
      title: t.title,
      status: mapTaskToStepStatus(t.status),
      detail: t.assigned_agent_name ? `Assigned: ${t.assigned_agent_name}` : undefined,
    }));
  }, [tasks]);

  const reasoningSteps = useMemo<ReasoningStep[]>(() => {
    const decSteps: ReasoningStep[] = decisions.map((d) => ({
      id: `dec-${d.id}`,
      kind: "reasoning",
      title: `Decision: ${d.kind}`,
      actor: d.model || "orchestrator",
      status: d.error ? "error" : "ok",
      timestamp: d.created_at,
      summary: d.summary || d.error || "Orchestrator reasoning checkpoint",
      details: d.output && Object.keys(d.output).length > 0 ? JSON.stringify(d.output, null, 2) : undefined,
      latencyMs: d.latency_ms,
      metaTags: [
        ...(d.accepted?.length ? [`+${d.accepted.length} accepted`] : []),
        ...(d.rejected?.length ? [`${d.rejected.length} rejected`] : []),
      ],
    }));

    const runSteps: ReasoningStep[] = runs.map((r) => ({
      id: `run-${r.id}`,
      kind: "tool_call",
      title: `Run: ${r.kind || "execution"} (${shortId(r.id)})`,
      actor: r.agent_id || "sandbox-runner",
      status: r.status,
      timestamp: r.finished_at || r.started_at || r.created_at,
      summary: r.result_text || r.error || r.finish_reason || `Exit code: ${r.exit_code ?? "-"}`,
      details: r.cwd ? `cwd: ${r.cwd}` : undefined,
      runId: r.id,
    }));

    const eventSteps: ReasoningStep[] = events.slice(0, 12).map((ev, idx) => ({
      id: `ev-${ev.id ?? idx}`,
      kind: "event",
      title: ev.kind,
      actor: ev.actor || "system",
      status: ev.kind.includes("fail") || ev.kind.includes("error") ? "error" : "ok",
      timestamp: ev.created_at || ev.ts,
      summary: ev.message || ev.summary || "-",
    }));

    return [...decSteps, ...runSteps, ...eventSteps].sort((a, b) => {
      const ta = a.timestamp ? new Date(a.timestamp).getTime() : 0;
      const tb = b.timestamp ? new Date(b.timestamp).getTime() : 0;
      return tb - ta;
    });
  }, [decisions, runs, events]);

  const chronologicalTimeline = useMemo(() => {
    const handoffSteps: ReasoningStep[] = agentMessages.map((m) => ({
      id: `msg-${m.id}`,
      kind: "handoff",
      title: `Handoff: ${m.message_type || m.kind || "note"}`,
      actor: `${m.sender_agent_id || m.sender || "agent"} -> ${m.recipient_agent_id || m.recipient || "swarm"}`,
      status: m.acked_at || m.status === "acked" ? "done" : "pending",
      timestamp: m.created_at,
      summary: m.body || (m.payload ? JSON.stringify(m.payload) : "-"),
    }));
    return [...reasoningSteps, ...handoffSteps].sort((a, b) => {
      const ta = a.timestamp ? new Date(a.timestamp).getTime() : 0;
      const tb = b.timestamp ? new Date(b.timestamp).getTime() : 0;
      return ta - tb;
    });
  }, [reasoningSteps, agentMessages]);

  const maxIdx = Math.max(0, chronologicalTimeline.length - 1);
  const effectiveIdx = scrubIndex === null ? maxIdx : Math.min(scrubIndex, maxIdx);
  const inspectedStep = chronologicalTimeline[effectiveIdx] || null;

  if (loading) {
    return <LoadingState label="Loading Trajectory & Swarm..." />;
  }

  return (
    <div className={`trajectory-panel stack ${compact ? "compact" : ""}`}>
      <div className="trajectory-head row">
        <div className="tabs" role="tablist" aria-label="Trajectory views">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "steps"}
            className={tab === "steps" ? "active" : ""}
            onClick={() => setTab("steps")}
          >
            Checklist &amp; Steps
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "swarm"}
            className={tab === "swarm" ? "active" : ""}
            onClick={() => setTab("swarm")}
          >
            Swarm Roster ({agents.length})
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "timeline"}
            className={tab === "timeline" ? "active" : ""}
            onClick={() => setTab("timeline")}
          >
            Timeline ({chronologicalTimeline.length})
          </button>
        </div>
        <span className="spacer" />
        <span className={`pill ${sseLive ? "good" : ""}`}>
          <span className={`dot ${sseLive ? "good pulse" : ""}`} />
          <span>{sseLive ? "SSE Live" : "Polling"}</span>
        </span>
        <button className="btn ghost small" type="button" onClick={() => void load()} aria-label="Refresh trajectory">
          <RefreshCw size={13} />
        </button>
      </div>

      {tab === "steps" ? (
        <div className="stack">
          <div className="row">
            <Badge tone={loopStatus?.status === "escalated" ? "bad" : loopStatus?.status === "running" ? "good" : "info"}>
              Loop: {loopStatus?.status || "idle"}
            </Badge>
            {loopStatus?.mode ? <Badge tone="violet">{loopStatus.mode}</Badge> : null}
            {typeof loopStatus?.iteration === "number" ? (
              <span className="muted small">Iteration {loopStatus.iteration}</span>
            ) : null}
            <span className="spacer" />
            {projectId ? (
              <div className="row">
                <button
                  type="button"
                  className="btn small"
                  disabled={busyLoop}
                  onClick={() => void triggerLoop("step")}
                >
                  <SkipForward size={12} />
                  <span>Step</span>
                </button>
                <button
                  type="button"
                  className="btn small"
                  disabled={busyLoop}
                  onClick={() => void triggerLoop("run")}
                >
                  <Play size={12} />
                  <span>Run</span>
                </button>
              </div>
            ) : null}
          </div>

          <div className="grid cols-2">
            <LiveStepChecklist title="Autonomous Loop Phases" items={loopChecklist} />
            <LiveStepChecklist title="Task Execution Checklist" items={taskChecklist} />
          </div>

          <div className="stack">
            <div className="group-title">Reasoning &amp; Tool-Call Steps ({reasoningSteps.length})</div>
            {reasoningSteps.length === 0 ? (
              <EmptyState
                title="No trajectory steps recorded yet"
                how="Send a steering message or launch a mission to inspect reasoning and tool calls."
              />
            ) : (
              <div className="step-card-list">
                {reasoningSteps.slice(0, 15).map((step, i) => (
                  <CollapsibleStepCard
                    key={step.id}
                    step={step}
                    defaultOpen={i === 0}
                    logs={step.runId ? runLogsMap[step.runId] : undefined}
                    onExpand={(s) => void fetchRunLogs(s)}
                  />
                ))}
              </div>
            )}
          </div>
        </div>
      ) : null}

      {tab === "swarm" ? (
        <div className="stack">
          <div className="group-title">Live Swarm Roster ({agents.length})</div>
          <div className="row gap-sm">
            <button
              type="button"
              className="btn small"
              disabled={busyLoop || !projectId}
              onClick={() => void spawnSubAgent()}
            >
              <Bot size={12} />
              <span>Spawn Sub-Agent</span>
            </button>
            <span className="muted small">
              External agents connect via MCP: http://localhost:7061/mcp/
            </span>
          </div>
          {agents.length === 0 ? (
            <EmptyState
              title="No agents active in roster"
              how="Start a Mission or dispatch tasks to spin up specialized SDLC agents."
            />
          ) : (
            <div className="roster-grid">
              {agents.map((ag) => {
                const isRunning = ag.state === "connected" || ag.status === "running";
                const isBlocked = ag.state === "paused" || ag.status === "blocked" || ag.status === "failed";
                return (
                  <div key={ag.id} className={`roster-card ${isRunning ? "running" : isBlocked ? "blocked" : ""}`}>
                    <div className="row">
                      <Bot size={14} aria-hidden="true" />
                      <strong>{ag.display_name}</strong>
                      <span className="spacer" />
                      <Badge tone={isRunning ? "good" : isBlocked ? "warn" : "muted"}>
                        {ag.state || ag.status || "idle"}
                      </Badge>
                    </div>
                    <div className="muted small">
                      {ag.role_id || "general"} | {ag.runtime} {ag.model ? `| ${ag.model}` : ""}
                      {ag.ide ? <span className="muted small">• {ag.ide} external</span> : null}
                    </div>
                    <div className="row">
                      <button type="button" className="btn ghost small" onClick={() => void actAgent(ag.id, "pause")}>
                        <Pause size={12} /> Pause
                      </button>
                      <button type="button" className="btn ghost small" onClick={() => void actAgent(ag.id, "resume")}>
                        <Play size={12} /> Resume
                      </button>
                      <button type="button" className="btn danger small" onClick={() => void actAgent(ag.id, "stop")}>
                        <Square size={12} /> Stop
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          <div className="group-title">Append-Only AI-to-AI Handoff Message Board ({agentMessages.length})</div>
          {agentMessages.length === 0 ? (
            <EmptyState
              title="No agent handoffs yet"
              how="Typed AI-to-AI handoffs, blockers, and review notes appear here in chronological order."
            />
          ) : (
            <div className="handoff-list" aria-label="AI-to-AI Handoff Message Board">
              {agentMessages.map((msg) => {
                const sender = msg.sender_agent_id || msg.sender || "agent";
                const recipient = msg.recipient_agent_id || msg.recipient || "broadcast";
                const msgType = msg.message_type || msg.kind || "handoff";
                const body = msg.body || (msg.payload ? JSON.stringify(msg.payload) : "-");
                const isAcked = Boolean(msg.acked_at || msg.status === "acked");
                return (
                  <div key={msg.id} className="handoff-item">
                    <div className="row">
                      <span className="entity-id">{sender}</span>
                      <ArrowRight size={12} className="muted" aria-hidden="true" />
                      <span className="entity-id">{recipient}</span>
                      <Badge tone={msgType === "blocker" ? "bad" : "violet"}>{msgType}</Badge>
                      <span className="spacer" />
                      <span className="muted small">{relTime(msg.created_at)}</span>
                      {!isAcked ? (
                        <button type="button" className="btn ghost small" onClick={() => void ackMessage(msg)}>
                          Ack
                        </button>
                      ) : (
                        <Badge tone="good">acked</Badge>
                      )}
                    </div>
                    <div className="handoff-body">{body}</div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      ) : null}

      {tab === "timeline" ? (
        <div className="stack">
          {chronologicalTimeline.length === 0 ? (
            <EmptyState
              title="Trajectory timeline is empty"
              how="Decisions, tool runs, handoffs, and events will populate the timeline scrubber."
            />
          ) : (
            <div className="trajectory-scrubber-wrap">
              <div className="row">
                <button
                  type="button"
                  className="btn small"
                  disabled={effectiveIdx <= 0}
                  onClick={() => setScrubIndex(Math.max(0, effectiveIdx - 1))}
                  aria-label="Previous trajectory step"
                >
                  <SkipBack size={13} />
                </button>
                <input
                  type="range"
                  className="trajectory-range grow"
                  aria-label="Trajectory timeline scrubber"
                  min={0}
                  max={maxIdx}
                  value={effectiveIdx}
                  onChange={(e) => setScrubIndex(Number(e.target.value))}
                />
                <button
                  type="button"
                  className="btn small"
                  disabled={effectiveIdx >= maxIdx}
                  onClick={() => setScrubIndex(Math.min(maxIdx, effectiveIdx + 1))}
                  aria-label="Next trajectory step"
                >
                  <SkipForward size={13} />
                </button>
                <button
                  type="button"
                  className={`btn small ${scrubIndex === null ? "primary" : "ghost"}`}
                  onClick={() => setScrubIndex(null)}
                >
                  Live ({effectiveIdx + 1} / {chronologicalTimeline.length})
                </button>
              </div>

              <div className="trajectory-nodes" role="list" aria-label="Trajectory milestones">
                {chronologicalTimeline.slice(-16).map((item) => {
                  const realIdx = chronologicalTimeline.indexOf(item);
                  const active = realIdx === effectiveIdx;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      className={`trajectory-node ${active ? "active" : ""}`}
                      onClick={() => setScrubIndex(realIdx)}
                      title={`${item.title} (${relTime(item.timestamp)})`}
                    >
                      <GitCommitHorizontal size={12} aria-hidden="true" />
                      <span>{realIdx + 1}</span>
                    </button>
                  );
                })}
              </div>

              {inspectedStep ? (
                <div className="trajectory-detail">
                  <div className="row">
                    <Clock size={14} aria-hidden="true" />
                    <strong>{inspectedStep.title}</strong>
                    <Badge tone="info">{inspectedStep.kind}</Badge>
                    <Badge tone={inspectedStep.status === "error" || inspectedStep.status === "failed" ? "bad" : "good"}>
                      {inspectedStep.status}
                    </Badge>
                    <span className="spacer" />
                    <span className="muted small">{relTime(inspectedStep.timestamp)}</span>
                  </div>
                  <div className="entity-id">{inspectedStep.actor}</div>
                  <p className="step-summary">{inspectedStep.summary}</p>
                  {inspectedStep.details ? <pre className="log">{inspectedStep.details}</pre> : null}
                  {onSteerPrompt ? (
                    <div className="row end">
                      <button
                        type="button"
                        className="btn small"
                        onClick={() =>
                          onSteerPrompt(`Review trajectory step "${inspectedStep.title}" (${inspectedStep.actor}) and explain next actions.`)
                        }
                      >
                        <Terminal size={12} />
                        <span>Steer from this step</span>
                      </button>
                    </div>
                  ) : null}
                </div>
              ) : null}
            </div>
          )}
        </div>
      ) : null}
    </div>
  );
}

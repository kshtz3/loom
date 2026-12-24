import { useCallback, useEffect, useMemo, useState } from "react";
import { Activity, GitBranch, MessageSquare, Terminal } from "lucide-react";
import "../../css/ai-activity.css";
import { api } from "../core/api-client.ts";
import { relTime, shortId } from "../core/format.ts";
import { isAuthenticated, useConsoleStore, type LiveEventItem } from "../core/store.ts";
import { setBottomTab, setRightTab } from "../core/workbench-store.ts";
import { Badge } from "../ui/shared.tsx";

export interface RunItem {
  id: string;
  task_id?: string | null;
  kind?: string;
  agent_id?: string | null;
  status: string;
  result_text?: string | null;
  error?: string | null;
  created_at?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
}

export type ActivityPhaseId = "plan" | "execute" | "verify" | "integrate";
export type PhaseVisualState = "active" | "done" | "idle";
type NormalizedStatus = "running" | "queued" | "completed" | "failed";

interface LaneCard {
  id: string;
  label: string;
  status: NormalizedStatus;
  summary: string;
  ts: string | null | undefined;
  sourceLabel: string;
}

const PHASE_STEPS: ReadonlyArray<{ id: ActivityPhaseId; label: string }> = [
  { id: "plan", label: "Plan" },
  { id: "execute", label: "Execute" },
  { id: "verify", label: "Verify" },
  { id: "integrate", label: "Integrate" },
];

const ACTIVE_STATUSES = new Set(["running", "in_progress", "active", "starting"]);
const QUEUED_STATUSES = new Set(["queued", "pending", "waiting", "paused"]);
const DONE_STATUSES = new Set(["completed", "succeeded", "done", "passed"]);

function normalizeStatus(raw: string | undefined): NormalizedStatus {
  const s = (raw || "").trim().toLowerCase();
  if (ACTIVE_STATUSES.has(s)) return "running";
  if (QUEUED_STATUSES.has(s)) return "queued";
  if (DONE_STATUSES.has(s)) return "completed";
  return "failed";
}

function isLiveJobStatus(raw: string | undefined): boolean {
  const norm = normalizeStatus(raw);
  return norm === "running" || norm === "queued";
}

function badgeToneFor(status: NormalizedStatus): "info" | "warn" | "good" | "bad" {
  if (status === "running") return "info";
  if (status === "queued") return "warn";
  if (status === "completed") return "good";
  return "bad";
}

function phaseIndexFromToken(raw: string): number {
  const text = raw.toLowerCase();
  if (!text) return -1;
  if (/\b(integrate|integrating|merge|merged|evaluate|continue)\b/.test(text)) return 3;
  if (/\b(verify|verifying|repair|test|testing|pytest|audit|auditor|challenger|critic|approval|proof|gate)\b/.test(text)) {
    return 2;
  }
  if (/\b(execute|executing|worker|build|implement|patch|edit|file_changed|reasoning|handoff|run\.started)\b/.test(text)) {
    return 1;
  }
  if (/\b(plan|planning|understand|research|requirements|decision|architect|queued|pending)\b/.test(text)) {
    return 0;
  }
  return -1;
}

function phaseIndexFromEvent(ev: LiveEventItem): number {
  const explicitPhase = typeof ev.data?.phase === "string" ? ev.data.phase : "";
  const explicitIdx = phaseIndexFromToken(explicitPhase);
  if (explicitIdx >= 0) return explicitIdx;
  if (ev.topic === "done" || ev.kind.toLowerCase() === "done") return 3;
  if (ev.topic === "approval") return 2;
  if (ev.topic === "file_changed" || ev.topic === "reasoning" || ev.topic === "agent_message" || ev.topic === "topology_flow") {
    return 1;
  }
  return phaseIndexFromToken(`${ev.kind} ${ev.event} ${ev.summary}`);
}

function phaseIndexFromRun(run: RunItem): number {
  const norm = normalizeStatus(run.status);
  const kindIdx = phaseIndexFromToken(run.kind || "");
  if (kindIdx >= 0) return kindIdx;
  if (norm === "queued") return 0;
  if (norm === "running" || norm === "completed") return 1;
  return -1;
}

function isTerminalEvent(ev: LiveEventItem): boolean {
  const k = ev.kind.toLowerCase();
  const s = typeof ev.data?.status === "string" ? ev.data.status.toLowerCase() : "";
  return (
    ev.topic === "done" ||
    k === "done" ||
    k.endsWith(".done") ||
    k.endsWith(".completed") ||
    k.endsWith(".passed") ||
    DONE_STATUSES.has(s)
  );
}

function isFailureEvent(ev: LiveEventItem): boolean {
  const k = ev.kind.toLowerCase();
  const s = typeof ev.data?.status === "string" ? ev.data.status.toLowerCase() : "";
  return k.endsWith(".failed") || k.endsWith(".error") || s === "failed" || s === "error";
}

function derivePhaseStates(runs: RunItem[], events: LiveEventItem[]): Record<ActivityPhaseId, PhaseVisualState> {
  const states: Record<ActivityPhaseId, PhaseVisualState> = {
    plan: "idle",
    execute: "idle",
    verify: "idle",
    integrate: "idle",
  };
  if (runs.length === 0 && events.length === 0) return states;

  const activeRuns = runs.filter((r) => isLiveJobStatus(r.status));
  const latestEvent = events[0];
  let activeIdx = -1;

  if (latestEvent && !isTerminalEvent(latestEvent) && !isFailureEvent(latestEvent)) {
    const evIdx = phaseIndexFromEvent(latestEvent);
    if (evIdx >= 0) activeIdx = evIdx;
  }

  if (activeIdx < 0 && activeRuns.length > 0) {
    activeIdx = Math.max(...activeRuns.map((r) => phaseIndexFromRun(r)));
  }

  if (activeIdx >= 0) {
    PHASE_STEPS.forEach((step, idx) => {
      if (idx < activeIdx) states[step.id] = "done";
      else if (idx === activeIdx) states[step.id] = "active";
    });
    return states;
  }

  let doneIdx = -1;
  if (latestEvent && isTerminalEvent(latestEvent)) {
    doneIdx = phaseIndexFromEvent(latestEvent);
  }
  const latestCompletedRun = runs.find((r) => normalizeStatus(r.status) === "completed");
  if (doneIdx < 0 && latestCompletedRun) {
    doneIdx = phaseIndexFromRun(latestCompletedRun);
  }
  if (doneIdx >= 0) {
    PHASE_STEPS.forEach((step, idx) => {
      if (idx <= doneIdx) states[step.id] = "done";
    });
  }
  return states;
}

function buildRunLanes(runs: RunItem[], limit: number): LaneCard[] {
  return runs.slice(0, limit).map((run) => {
    const status = normalizeStatus(run.status);
    const label = run.kind?.trim() || (run.agent_id ? `agent:${shortId(run.agent_id)}` : `run:${shortId(run.id)}`);
    const rawSummary = (run.error || run.result_text || "").trim();
    const summary = rawSummary || `${status} (${shortId(run.id)})`;
    return {
      id: run.id,
      label,
      status,
      summary,
      ts: run.finished_at || run.started_at || run.created_at,
      sourceLabel: run.agent_id ? shortId(run.agent_id) : shortId(run.id),
    };
  });
}

function buildEventLanes(events: LiveEventItem[], limit: number): LaneCard[] {
  const seen = new Set<string>();
  const lanes: LaneCard[] = [];
  for (const ev of events) {
    const key = ev.actor || ev.kind || ev.event;
    if (seen.has(key)) continue;
    seen.add(key);
    const status: NormalizedStatus = isFailureEvent(ev)
      ? "failed"
      : isTerminalEvent(ev)
        ? "completed"
        : "running";
    lanes.push({
      id: ev.id,
      label: ev.actor || ev.kind || ev.event,
      status,
      summary: ev.summary || ev.message || ev.kind,
      ts: ev.ts || ev.created_at,
      sourceLabel: ev.topic || ev.event,
    });
    if (lanes.length >= limit) break;
  }
  return lanes;
}

export function AiActivityStrip({
  projectId,
  compact = false,
}: {
  projectId?: string;
  compact?: boolean;
}) {
  const store = useConsoleStore();
  const effectiveProjectId = projectId ?? store.projectId;
  const authed = isAuthenticated(store);
  const [runs, setRuns] = useState<RunItem[]>([]);

  const loadRuns = useCallback(async (signal?: { cancelled: boolean }) => {
    if (!authed) {
      setRuns([]);
      return;
    }
    const path = effectiveProjectId
      ? `/api/runs?project_id=${encodeURIComponent(effectiveProjectId)}&limit=6`
      : "/api/runs?limit=6";
    try {
      const data = await api.get<RunItem[]>(path);
      if (signal?.cancelled) return;
      setRuns(Array.isArray(data) ? data : []);
    } catch {
      if (signal?.cancelled) return;
      setRuns([]);
    }
  }, [authed, effectiveProjectId]);

  const latestEventId = store.liveEvents[0]?.id || "";
  useEffect(() => {
    const token = { cancelled: false };
    void loadRuns(token);
    return () => {
      token.cancelled = true;
    };
  }, [loadRuns, latestEventId]);

  const scopedEvents = useMemo(() => {
    if (!effectiveProjectId) return store.liveEvents;
    return store.liveEvents.filter((ev) => !ev.project_id || ev.project_id === effectiveProjectId);
  }, [effectiveProjectId, store.liveEvents]);

  const maxLanes = compact ? 4 : 6;
  const lanes = useMemo(
    () => (runs.length > 0 ? buildRunLanes(runs, maxLanes) : buildEventLanes(scopedEvents, maxLanes)),
    [runs, scopedEvents, maxLanes],
  );

  const activeJobCount = useMemo(() => {
    const activeRuns = runs.filter((r) => isLiveJobStatus(r.status)).length;
    if (activeRuns > 0) return activeRuns;
    return lanes.filter((l) => l.status === "running" || l.status === "queued").length;
  }, [runs, lanes]);

  const phaseStates = useMemo(() => derivePhaseStates(runs, scopedEvents), [runs, scopedEvents]);
  const dotState: "working" | "live" | "idle" = activeJobCount > 0 ? "working" : store.sseConnected ? "live" : "idle";
  const summaryText = activeJobCount === 0
    ? "Agents idle"
    : `${activeJobCount} active ${activeJobCount === 1 ? "job" : "jobs"}`;

  return (
    <section className={`ai-act-strip${compact ? " compact" : ""}`} aria-label="Live AI activity">
      <div className="ai-act-head">
        <div className="ai-act-status-group">
          <span
            className={`ai-act-dot ${dotState}`}
            data-status={dotState}
            aria-hidden="true"
          />
          <span className="ai-act-summary">{summaryText}</span>
          <span className={`ai-act-conn${store.sseConnected ? " online" : ""}`}>
            {store.sseConnected ? "Live" : "Offline"}
          </span>
        </div>

        <div className="ai-act-actions" role="group" aria-label="Activity inspect actions">
          <button
            type="button"
            className="ai-act-action-btn"
            onClick={() => setRightTab("trajectory", true)}
          >
            <GitBranch size={12} aria-hidden="true" />
            <span>Trajectory</span>
          </button>
          <button
            type="button"
            className="ai-act-action-btn"
            onClick={() => setRightTab("threads", true)}
          >
            <MessageSquare size={12} aria-hidden="true" />
            <span>Threads</span>
          </button>
          <button
            type="button"
            className="ai-act-action-btn"
            onClick={() => setBottomTab("sandbox", true)}
          >
            <Terminal size={12} aria-hidden="true" />
            <span>Sandbox Logs</span>
          </button>
        </div>
      </div>

      <ol className="ai-phase-rail" aria-label="Execution phase rail">
        {PHASE_STEPS.map((step, idx) => {
          const state = phaseStates[step.id];
          return (
            <li
              key={step.id}
              className={`ai-phase-step ${state}`}
              data-phase={step.id}
              data-phase-state={state}
              aria-current={state === "active" ? "step" : undefined}
            >
              <span className="ai-phase-label">{step.label}</span>
              <span className="ai-phase-index">{idx + 1}</span>
            </li>
          );
        })}
      </ol>

      {lanes.length === 0 ? (
        <div className="ai-act-empty" role="status">
          <Activity size={12} aria-hidden="true" />{" "}
          <span>No active agent runs yet.</span>
        </div>
      ) : (
        <div className="ai-act-lanes" role="list" aria-label="Agent activity lanes">
          {lanes.map((lane) => (
            <article key={lane.id} className={`ai-act-lane status-${lane.status}`} role="listitem">
              <div className="ai-act-lane-head">
                <span className="ai-act-lane-kind" title={lane.label}>
                  {lane.label}
                </span>
                <Badge tone={badgeToneFor(lane.status)}>{lane.status}</Badge>
              </div>
              <p className="ai-act-lane-summary" title={lane.summary}>
                {lane.summary}
              </p>
              <div className="ai-act-lane-meta">
                <span>{lane.sourceLabel}</span>
                <span>{relTime(lane.ts)}</span>
              </div>
            </article>
          ))}
        </div>
      )}
    </section>
  );
}

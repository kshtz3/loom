import { useCallback, useEffect, useState } from "react";
import { api } from "../core/api-client.ts";
import { Badge } from "./shared.tsx";

export const LOOP_PHASES = [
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
] as const;

interface LoopState {
  status?: string;
  phase?: string;
  iteration?: number;
  pause_reason?: string | null;
  stop_reason?: string | null;
  phases_completed?: string[];
}

type StepTone = "good" | "info" | "warn" | "bad" | "muted";

function toneFor(status: string | undefined): StepTone {
  if (status === "completed") return "good";
  if (status === "escalated") return "bad";
  if (status === "paused") return "warn";
  if (status === "running") return "info";
  return "muted";
}

export function stepState(phase: string, state: LoopState): "done" | "current" | "todo" {
  if (state.status === "completed") return "done";
  if (state.phase === phase) return "current";
  return (state.phases_completed ?? []).includes(phase) ? "done" : "todo";
}

export function LoopStepper({ projectId }: { projectId: string }) {
  const [state, setState] = useState<LoopState | null>(null);

  const load = useCallback(async () => {
    if (!projectId) {
      setState(null);
      return;
    }
    try {
      setState(await api.get<LoopState>(`/api/orchestrator/loop/status?project_id=${encodeURIComponent(projectId)}`));
    } catch {
      setState(null);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(), 5000);
    return () => window.clearInterval(timer);
  }, [load]);

  const detail = state?.pause_reason || state?.stop_reason || "";

  return (
    <div className="loop-stepper" aria-label="Autonomous loop phase stepper">
      <div className="row">
        <strong>Loop status</strong>
        <Badge tone={toneFor(state?.status)}>{state?.status ?? "not started"}</Badge>
        {typeof state?.iteration === "number" ? <span className="muted small">iteration {state.iteration}</span> : null}
        {detail ? <span className="muted small">{detail.replace(/_/g, " ")}</span> : null}
      </div>
      <ol className="loop-steps">
        {LOOP_PHASES.map((phase) => {
          const mark = state ? stepState(phase, state) : "todo";
          return (
            <li key={phase} className={`loop-step ${mark}`} aria-current={mark === "current" ? "step" : undefined}>
              {phase}
            </li>
          );
        })}
      </ol>
    </div>
  );
}

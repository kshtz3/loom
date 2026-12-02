import { useCallback, useEffect, useState } from "react";
import { OctagonX, Rocket } from "lucide-react";
import { api } from "../core/api-client.ts";
import { pushToast, useConsoleStore } from "../core/store.ts";
import { Badge, Card } from "../ui/shared.tsx";

const MIN_GOAL_LENGTH = 10;

/** Launch a mission from a goal for the selected project. */
export function MissionLauncher({ projectId }: { projectId: string }) {
  const [goal, setGoal] = useState("");
  const [busy, setBusy] = useState(false);
  const ready = Boolean(projectId) && goal.trim().length >= MIN_GOAL_LENGTH;
  const launch = async () => {
    setBusy(true);
    try {
      await api.post("/api/missions", { project_id: projectId, goal: goal.trim(), autostart: true });
      pushToast("Mission started", "good");
      setGoal("");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Could not start the mission", "bad");
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card title="Launch a mission" sub="Describe the outcome. The orchestrator plans and assigns the work.">
      <form className="form" onSubmit={(e) => { e.preventDefault(); if (ready) void launch(); }}>
        <label className="field">
          <span>Goal</span>
          <textarea rows={3} value={goal} onChange={(e) => setGoal(e.target.value)} aria-label="Mission goal" />
          <small>{projectId ? `At least ${MIN_GOAL_LENGTH} characters.` : "Select a project first."}</small>
        </label>
        <div className="entity-actions">
          <button className="btn primary" type="submit" disabled={!ready || busy}>
            <Rocket size={14} /> <span>{busy ? "Starting..." : "Start mission"}</span>
          </button>
        </div>
      </form>
    </Card>
  );
}

interface KillRow {
  scope: string;
  scope_id: string | null;
  mode: string;
}

interface KillState {
  platform?: KillRow | null;
  projects?: KillRow[];
  agents?: KillRow[];
}

/** Platform and project kill switch with pause and stop modes. */
export function KillSwitchPanel() {
  const { projectId } = useConsoleStore();
  const [state, setState] = useState<KillState | null>(null);
  const [denied, setDenied] = useState(false);
  const load = useCallback(async () => {
    try {
      setState(await api.get<KillState>("/api/system/kill-switch"));
      setDenied(false);
    } catch {
      setDenied(true);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);
  if (denied) return null;
  const act = async (path: "activate" | "release", scope: "platform" | "project", mode?: "pause" | "stop") => {
    try {
      await api.post(`/api/system/kill-switch/${path}`, {
        scope,
        scope_id: scope === "project" ? projectId : null,
        ...(mode ? { mode } : {}),
      });
      pushToast(`Kill switch ${path === "activate" ? "set" : "released"} (${scope})`, "good");
      void load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Kill switch request failed", "bad");
    }
  };
  const platformMode = state?.platform?.mode;
  const projectMode = projectId ? state?.projects?.find((row) => row.scope_id === projectId)?.mode : undefined;
  return (
    <Card title="Kill switch" sub="Administrators only. Pause stops new work, stop ends running work."
      actions={<Badge tone={platformMode ? "bad" : "good"}>{platformMode ? `Platform ${platformMode}` : "Platform running"}</Badge>}>
      <div className="entity-actions">
        <button className="btn small" type="button" onClick={() => act("activate", "platform", "pause")}>Pause platform</button>
        <button className="btn small danger" type="button" onClick={() => act("activate", "platform", "stop")}>
          <OctagonX size={12} /> Stop platform
        </button>
        <button className="btn small" type="button" disabled={!platformMode} onClick={() => act("release", "platform")}>Release platform</button>
      </div>
      {projectId ? (
        <div className="entity-actions">
          <Badge tone={projectMode ? "warn" : "muted"}>{projectMode ? `Project ${projectMode}` : "Project running"}</Badge>
          <button className="btn small" type="button" onClick={() => act("activate", "project", "pause")}>Pause project</button>
          <button className="btn small danger" type="button" onClick={() => act("activate", "project", "stop")}>Stop project</button>
          <button className="btn small" type="button" disabled={!projectMode} onClick={() => act("release", "project")}>Release project</button>
        </div>
      ) : null}
    </Card>
  );
}

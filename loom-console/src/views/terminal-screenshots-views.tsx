import { useCallback, useEffect, useState } from "react";
import { api } from "../core/api-client.ts";
import { relTime, shortId } from "../core/format.ts";
import { pushToast, useConsoleStore } from "../core/store.ts";
import { PtyTerminalPane } from "../ui/pty-terminal-pane.tsx";
import { Badge, Card, EmptyState, LoadingState } from "../ui/shared.tsx";

interface TerminalSessionRow {
  id: string;
  project_id: string;
  container_id: string;
  cwd: string;
  status: string;
  command_history?: { command: string; exit_code: number; timestamp?: string }[];
  buffer?: string;
}

interface ContainerRow {
  id: string;
  name: string;
  status: string;
  image?: string;
}

interface TerminalEventRow {
  id?: string | number;
  kind: string;
  summary?: string;
  message?: string;
  created_at?: string;
}

interface ScreenshotRow {
  id: string;
  project_id: string;
  task_id?: string | null;
  attempt_id?: string | null;
  source?: string;
  storage_ref?: string;
  annotations?: unknown[];
  analysis?: string;
  diff_ratio?: number | null;
  created_at?: string | null;
}

export function TerminalView() {
  const { projectId, projects } = useConsoleStore();
  const active = projects.find((p) => p.id === projectId) || projects[0];
  const activePid = active?.id || "";
  const [sessions, setSessions] = useState<TerminalSessionRow[]>([]);
  const [containers, setContainers] = useState<ContainerRow[]>([]);
  const [events, setEvents] = useState<TerminalEventRow[]>([]);
  const [selectedSessionId, setSelectedSessionId] = useState("");
  const [cmd, setCmd] = useState("");
  const [output, setOutput] = useState("AIDE sandbox terminal ready. Select or start a container session.");
  const [busy, setBusy] = useState(false);

  const loadSandboxState = useCallback(async () => {
    if (!activePid) {
      setSessions([]);
      setContainers([]);
      setEvents([]);
      return;
    }
    const pid = encodeURIComponent(activePid);
    const [sessRes, ctrRes, evRes] = await Promise.all([
      api.get<TerminalSessionRow[]>(`/api/projects/${pid}/terminal/sessions`).catch(() => []),
      api.get<ContainerRow[]>(`/api/projects/${pid}/containers`).catch(() => []),
      api.get<TerminalEventRow[]>(`/api/events?project_id=${pid}&limit=12`).catch(() => []),
    ]);
    const sessList = Array.isArray(sessRes) ? sessRes : [];
    setSessions(sessList);
    setContainers(Array.isArray(ctrRes) ? ctrRes : []);
    setEvents(Array.isArray(evRes) ? evRes : []);
    setSelectedSessionId((prev) => {
      const nextId = prev && sessList.some((s) => s.id === prev) ? prev : sessList[0]?.id || "";
      const activeSess = sessList.find((s) => s.id === nextId);
      if (activeSess?.buffer) setOutput(activeSess.buffer);
      return nextId;
    });
  }, [activePid]);

  useEffect(() => {
    void loadSandboxState();
  }, [loadSandboxState]);

  const startSession = async (): Promise<string | null> => {
    if (!activePid) return null;
    const targetCtr = containers.find((c) => c.status === "running")?.id || containers[0]?.id || "";
    if (!targetCtr) {
      pushToast("No running sandbox container available for this project", "bad");
      return null;
    }
    const pid = encodeURIComponent(activePid);
    const created = await api.post<TerminalSessionRow>(`/api/projects/${pid}/terminal/sessions`, {
      container_id: targetCtr,
      cwd: active?.root_path || "",
    });
    if (created?.id) {
      setSelectedSessionId(created.id);
      setOutput(created.buffer || `$ attached to ${targetCtr}\n`);
      await loadSandboxState();
      return created.id;
    }
    return null;
  };

  const runCmd = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = cmd.trim();
    if (!trimmed || !activePid) return;
    setBusy(true);
    try {
      let sid = selectedSessionId;
      if (!sid) sid = (await startSession()) || "";
      if (!sid) return;
      const pid = encodeURIComponent(activePid);
      const res = await api.post<{ output?: string; buffer?: string; exit_code?: number }>(
        `/api/projects/${pid}/terminal/sessions/${encodeURIComponent(sid)}/exec`,
        { command: trimmed },
      );
      setCmd("");
      if (typeof res?.buffer === "string" && res.buffer) {
        setOutput(res.buffer);
      } else {
        setOutput((prev) => `${prev}\n$ ${trimmed}\n${res?.output ?? ""}`);
      }
      await loadSandboxState();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Sandbox exec failed", "bad");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="stack">
      <h1>Terminal &amp; Runners</h1>
      <PtyTerminalPane cwd={active?.root_path} />
      <Card
        title={active ? `${active.name} - Sandbox Shell` : "Sandbox Shell"}
        sub={`${sessions.length} active session(s) | ${containers.length} container(s)`}
        actions={
          <div className="row gap-sm">
            <Badge tone={containers.some((c) => c.status === "running") ? "good" : "muted"}>
              {containers.filter((c) => c.status === "running").length} running
            </Badge>
            <button type="button" className="btn small" onClick={() => void startSession()} disabled={!activePid || busy}>
              New Session
            </button>
            <button type="button" className="btn ghost small" onClick={() => void loadSandboxState()}>
              Refresh
            </button>
          </div>
        }
      >
        <div className="stack">
          {sessions.length > 0 ? (
            <div className="row gap-sm">
              {sessions.map((s) => (
                <button
                  key={s.id}
                  type="button"
                  className={`chip-btn ${s.id === selectedSessionId ? "active" : ""}`}
                  onClick={() => {
                    setSelectedSessionId(s.id);
                    setOutput(s.buffer || `$ session ${shortId(s.id)} (${s.status})\n`);
                  }}
                >
                  {shortId(s.id)} ({s.status})
                </button>
              ))}
            </div>
          ) : null}
          <pre className="ide-terminal">{output}</pre>
          <form className="row" onSubmit={(e) => void runCmd(e)}>
            <input
              className="grow"
              value={cmd}
              onChange={(e) => setCmd(e.target.value)}
              placeholder="Enter command to run in workspace container..."
            />
            <button className="btn primary" type="submit" disabled={busy || !activePid || !cmd.trim()}>
              {busy ? "Running..." : "Run"}
            </button>
          </form>
        </div>
      </Card>
      {events.length > 0 ? (
        <Card title="Recent Container &amp; Terminal Events" sub={`${events.length} event(s)`}>
          <div className="feed">
            {events.map((ev, i) => (
              <div key={ev.id ?? i} className="feed-item">
                <span className="feed-time">{relTime(ev.created_at)}</span>
                <span className="feed-kind">{ev.kind}</span>
                <span className="feed-text">{ev.summary || ev.message || "-"}</span>
              </div>
            ))}
          </div>
        </Card>
      ) : null}
    </div>
  );
}

export function ScreenshotsView() {
  const { projectId, projects } = useConsoleStore();
  const activePid = projectId || projects[0]?.id || "";
  const [shots, setShots] = useState<ScreenshotRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [analyzingId, setAnalyzingId] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!activePid) {
      setShots([]);
      setLoading(false);
      return;
    }
    setLoading(true);
    try {
      const rows = await api.get<ScreenshotRow[]>(`/api/projects/${encodeURIComponent(activePid)}/screenshots`);
      setShots(Array.isArray(rows) ? rows : []);
    } catch {
      setShots([]);
    } finally {
      setLoading(false);
    }
  }, [activePid]);

  useEffect(() => {
    void load();
  }, [load]);

  const analyzeShot = async (sid: string) => {
    if (!activePid) return;
    setAnalyzingId(sid);
    try {
      await api.post(`/api/projects/${encodeURIComponent(activePid)}/screenshots/${encodeURIComponent(sid)}/analyze`, {
        prompt: "Inspect visual layout, alignment, and regressions.",
      });
      pushToast(`Analyzed screenshot ${shortId(sid)}`, "good");
      await load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Analysis failed", "bad");
    } finally {
      setAnalyzingId(null);
    }
  };

  if (loading) return <LoadingState label="Loading Screenshots..." />;

  return (
    <div className="stack">
      <h1>Screenshots &amp; Visual QA</h1>
      <Card
        title="Project Captures"
        sub={activePid || "All workspaces"}
        actions={
          <button type="button" className="btn small" onClick={() => void load()}>
            Refresh
          </button>
        }
      >
        {shots.length === 0 ? (
          <EmptyState
            title="No screenshots captured yet"
            how="Capture screenshots from the AIDE browser preview or agent verification runs."
          />
        ) : (
          <ul className="list">
            {shots.map((shot) => (
              <li key={shot.id} className="item">
                <div className="grow">
                  <div className="row">
                    <strong className="entity-id">{shortId(shot.id)}</strong>
                    <Badge tone="info">{shot.source || "manual"}</Badge>
                    {shot.task_id ? <Badge tone="violet">task {shortId(shot.task_id)}</Badge> : null}
                    {typeof shot.diff_ratio === "number" ? (
                      <Badge tone={shot.diff_ratio > 0 ? "warn" : "good"}>
                        diff {(shot.diff_ratio * 100).toFixed(1)}%
                      </Badge>
                    ) : null}
                    <span className="spacer" />
                    <span className="meta">{relTime(shot.created_at)}</span>
                  </div>
                  {shot.storage_ref ? <div className="meta path">{shot.storage_ref}</div> : null}
                  {shot.analysis ? <div className="meta">{shot.analysis}</div> : null}
                </div>
                <button
                  type="button"
                  className="btn small"
                  disabled={analyzingId === shot.id}
                  onClick={() => void analyzeShot(shot.id)}
                >
                  {analyzingId === shot.id ? "Analyzing..." : "Analyze"}
                </button>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}

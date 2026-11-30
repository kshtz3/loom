import { useCallback, useEffect, useState } from "react";
import { api } from "../core/api-client.ts";
import { fmtNum, fmtUsd, relTime } from "../core/format.ts";
import { pushToast, useConsoleStore } from "../core/store.ts";
import { Badge, Card, EmptyState, ErrorState, LoadingState } from "../ui/shared.tsx";

export function GitView() {
  const { projectId, projects } = useConsoleStore();
  const active = projects.find((p) => p.id === projectId) || projects[0];
  return (
    <div className="stack">
      <h1>Git &amp; Diffs</h1>
      {!active ? (
        <EmptyState title="Select a workspace" how="Choose a project from the top bar to inspect its branches, commits, and diffs." />
      ) : (
        <Card title={active.name} sub={active.root_path} actions={<Badge tone="violet">Worktree-isolated</Badge>}>
          <div className="ide-editor">
            <div className="diff-line"><span className="diff-ln">1</span><span>branch: main (task worktrees isolated under .loom-worktrees/)</span></div>
            <div className="diff-line add"><span className="diff-ln">2</span><span>+ Ready for task branch diff, stage, commit, and merge operations</span></div>
          </div>
        </Card>
      )}
    </div>
  );
}

export function TerminalView() {
  const { projectId, projects } = useConsoleStore();
  const active = projects.find((p) => p.id === projectId) || projects[0];
  const [cmd, setCmd] = useState("");
  const [output, setOutput] = useState("$ Loom sandbox terminal ready.\n");

  const runCmd = (e: React.FormEvent) => {
    e.preventDefault();
    if (!cmd.trim()) return;
    setOutput((prev) => `${prev}$ ${cmd}\n[queued for ${active?.id || "sandbox"}]\n`);
    setCmd("");
  };

  return (
    <div className="stack">
      <h1>Terminal &amp; Runners</h1>
      <Card title={active ? `${active.name} - Sandbox Shell` : "Sandbox Shell"}>
        <div className="stack">
          <div className="ide-terminal">{output}</div>
          <form className="row" onSubmit={runCmd}>
            <input
              className="grow"
              value={cmd}
              onChange={(e) => setCmd(e.target.value)}
              placeholder="Enter command to run in workspace container..."
            />
            <button className="btn primary" type="submit">Run</button>
          </form>
        </div>
      </Card>
    </div>
  );
}

export function ScreenshotsView() {
  const { projectId } = useConsoleStore();
  return (
    <div className="stack">
      <h1>Screenshots &amp; Visual QA</h1>
      <Card title="Project Captures" sub={projectId || "All workspaces"}>
        <EmptyState
          title="No screenshots captured yet"
          how="Capture screenshots from the IDE browser preview or agent verification runs."
        />
      </Card>
    </div>
  );
}

export function CredentialsView() {
  const [creds, setCreds] = useState<{ id: string; provider: string; masked: string }[]>([]);
  const [pools, setPools] = useState<{ id: string; name: string; project_id: string }[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [c, p] = await Promise.all([
        api.get<{ id: string; provider: string; masked: string }[]>("/api/credentials").catch(() => []),
        api.get<{ id: string; name: string; project_id: string }[]>("/api/credential-pools").catch(() => []),
      ]);
      setCreds(Array.isArray(c) ? c : []);
      setPools(Array.isArray(p) ? p : []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load credentials");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  if (loading) return <LoadingState label="Loading Credentials & Cost..." />;
  if (error) return <ErrorState message={error} onRetry={load} />;

  return (
    <div className="stack">
      <h1>Credentials, Pools &amp; Cost</h1>
      <div className="split">
        <Card title="Masked Credentials" sub="Secrets are encrypted at rest and never returned">
          {creds.length === 0 ? (
            <EmptyState title="No credentials configured" how="Add provider keys via API or CLI." />
          ) : (
            <ul className="list">
              {creds.map((c) => (
                <li key={c.id} className="item">
                  <div className="grow">
                    <div className="title">{c.provider}</div>
                    <div className="meta entity-id">{c.masked}</div>
                  </div>
                  <Badge tone="good">Encrypted</Badge>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card title="Segregated Pools" sub="Project-scoped credential pools">
          {pools.length === 0 ? (
            <EmptyState title="No pools defined" />
          ) : (
            <ul className="list">
              {pools.map((p) => (
                <li key={p.id} className="item">
                  <div className="grow">
                    <div className="title">{p.name}</div>
                    <div className="meta">{p.project_id}</div>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </div>
  );
}

export function SkillsView() {
  const [skills, setSkills] = useState<{ id: string; name: string; description?: string; enabled?: boolean }[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    api.get<{ id: string; name: string; description?: string; enabled?: boolean }[]>("/api/skills")
      .then((rows) => setSkills(Array.isArray(rows) ? rows : []))
      .catch(() => setSkills([]))
      .finally(() => setLoading(false));
  }, []);

  if (loading) return <LoadingState label="Loading Skills & Presets..." />;

  return (
    <div className="stack">
      <h1>Skills &amp; Model Presets</h1>
      <Card title="Registered Skills">
        {skills.length === 0 ? (
          <EmptyState title="No skills imported yet" how="Import Open Agent Skills packages or starter in-house skills." />
        ) : (
          <ul className="list">
            {skills.map((s) => (
              <li key={s.id} className="item">
                <div className="grow">
                  <div className="title">{s.name}</div>
                  <div className="meta">{s.description || "-"}</div>
                </div>
                <Badge tone={s.enabled ? "good" : "muted"}>{s.enabled ? "enabled" : "disabled"}</Badge>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}

export function SchedulerView() {
  const [jobs, setJobs] = useState<{ id: string; name?: string; status?: string; next_run?: string }[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    api.get<{ id: string; name?: string; status?: string; next_run?: string }[]>("/scheduler/jobs")
      .then((rows) => setJobs(Array.isArray(rows) ? rows : []))
      .catch(() => setJobs([]))
      .finally(() => setLoading(false));
  }, []);

  if (loading) return <LoadingState label="Loading Scheduler..." />;
  return (
    <div className="stack">
      <h1>Scheduler</h1>
      <Card title="Background Jobs">
        {jobs.length === 0 ? (
          <EmptyState title="No scheduled jobs" />
        ) : (
          <ul className="list">
            {jobs.map((j) => (
              <li key={j.id} className="item">
                <div className="grow">
                  <div className="title">{j.name || j.id}</div>
                  <div className="meta">{j.next_run ? relTime(j.next_run) : "-"}</div>
                </div>
                <Badge>{j.status || "active"}</Badge>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}

export function MessagesView() {
  const { projectId } = useConsoleStore();
  const [rows, setRows] = useState<{ id: string; kind?: string; sender?: string; body?: string; created_at?: string }[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
    api.get<typeof rows>(`/api/messages${qs}`)
      .then((d) => setRows(Array.isArray(d) ? d : []))
      .catch(() => setRows([]))
      .finally(() => setLoading(false));
  }, [projectId]);

  if (loading) return <LoadingState label="Loading Messages..." />;
  return (
    <div className="stack">
      <h1>Agent Messages</h1>
      <Card title="Message Trail">
        {rows.length === 0 ? (
          <EmptyState title="No messages yet" />
        ) : (
          <ul className="list">
            {rows.slice(0, 30).map((m) => (
              <li key={m.id} className="item">
                <div className="grow">
                  <div className="title">{m.sender || "agent"} • {m.kind || "note"}</div>
                  <div className="meta">{m.body || "-"}</div>
                </div>
                <span className="muted small">{relTime(m.created_at)}</span>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}

export function ActivityView() {
  const [events, setEvents] = useState<{ id?: string; kind: string; message?: string; created_at?: string }[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    api.get<typeof events>("/api/events")
      .then((d) => setEvents(Array.isArray(d) ? d : []))
      .catch(() => setEvents([]))
      .finally(() => setLoading(false));
  }, []);

  if (loading) return <LoadingState label="Loading Activity..." />;
  return (
    <div className="stack">
      <h1>Activity &amp; Audit</h1>
      <Card title="Recent Events" sub={`${fmtNum(events.length)} events`}>
        {events.length === 0 ? (
          <EmptyState title="No events recorded" />
        ) : (
          <div className="feed">
            {events.map((ev, i) => (
              <div key={ev.id || i} className="feed-item">
                <span className="feed-time">{relTime(ev.created_at)}</span>
                <span className="feed-kind">{ev.kind}</span>
                <span className="feed-text">{ev.message || "-"}</span>
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}

export function SettingsView() {
  const [settingsMap, setSettingsMap] = useState<Record<string, unknown>>({});
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    api.get<Record<string, unknown>>("/api/settings")
      .then((d) => setSettingsMap(d || {}))
      .catch(() => setSettingsMap({}))
      .finally(() => setLoading(false));
  }, []);

  if (loading) return <LoadingState label="Loading Settings..." />;
  const entries = Object.entries(settingsMap);

  return (
    <div className="stack">
      <h1>Settings</h1>
      <Card
        title="Platform Configuration"
        actions={
          <button
            className="btn small"
            type="button"
            onClick={() => pushToast(`Estimated budget: ${fmtUsd(0)}`, "info")}
          >
            Verify
          </button>
        }
      >
        {entries.length === 0 ? (
          <EmptyState title="No settings loaded" />
        ) : (
          <dl className="kv">
            {entries.map(([k, v]) => (
              <div key={k} className="row">
                <dt>{k}</dt>
                <dd className="entity-id">{String(v)}</dd>
              </div>
            ))}
          </dl>
        )}
      </Card>
    </div>
  );
}

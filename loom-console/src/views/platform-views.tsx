import { useCallback, useEffect, useState } from "react";
import { api } from "../core/api-client.ts";
import { fmtNum, relTime } from "../core/format.ts";
import { pushToast, useConsoleStore } from "../core/store.ts";
import { Badge, Card, EmptyState, ErrorState, LoadingState } from "../ui/shared.tsx";
import { ExportEvidenceButton, RotateSecretButton } from "./governance-actions.tsx";
import { PluginMarketplace } from "./plugin-marketplace.tsx";

export { MessagesView } from "./messages-view.tsx";
export { ScreenshotsView, TerminalView } from "./terminal-screenshots-views.tsx";

interface SchedulerJobRow {
  id?: string;
  name?: string;
  description?: string;
  status?: string;
  paused?: boolean;
  running?: boolean;
  interval_seconds?: number;
  next_run?: string;
  next_run_at?: string | null;
  last_run_at?: string | null;
  last_outcome?: string | null;
}

export function CredentialsView() {
  const { projectId } = useConsoleStore();
  const [creds, setCreds] = useState<{ id: string; provider: string; masked: string }[]>([]);
  const [pools, setPools] = useState<{ id: string; name: string; project_id: string }[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [c, p] = await Promise.all([
        api.get<{ id: string; provider: string; masked: string }[]>("/api/credentials").catch(() => []),
        projectId
          ? api
              .get<{ id: string; name: string; project_id: string }[]>(
                `/api/projects/${encodeURIComponent(projectId)}/credential-pools`,
              )
              .catch(() => [])
          : Promise.resolve([]),
      ]);
      setCreds(Array.isArray(c) ? c : []);
      setPools(Array.isArray(p) ? p : []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load credentials");
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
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
                  <RotateSecretButton credentialId={c.id} label={c.provider} onRotated={load} />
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
      <PluginMarketplace />
    </div>
  );
}

export function SchedulerView() {
  const { projectId } = useConsoleStore();
  const [jobs, setJobs] = useState<SchedulerJobRow[]>([]);
  const [lastTickAge, setLastTickAge] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [busyTrigger, setBusyTrigger] = useState(false);

  const load = useCallback(async () => {
    try {
      const res = await api.get<{ jobs?: SchedulerJobRow[]; last_tick_age_seconds?: number | null } | SchedulerJobRow[]>(
        "/api/scheduler/jobs",
      );
      if (Array.isArray(res)) {
        setJobs(res);
        setLastTickAge(null);
      } else {
        setJobs(Array.isArray(res?.jobs) ? res.jobs : []);
        setLastTickAge(typeof res?.last_tick_age_seconds === "number" ? res.last_tick_age_seconds : null);
      }
    } catch {
      setJobs([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const triggerCycle = async () => {
    setBusyTrigger(true);
    try {
      await api.post("/api/orchestrator/cycle");
      pushToast("Orchestrator cycle queued", "good");
      await load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to queue cycle", "bad");
    } finally {
      setBusyTrigger(false);
    }
  };

  const triggerDispatch = async () => {
    setBusyTrigger(true);
    try {
      const res = await api.post<{ dispatch?: string }>("/api/orchestrator/dispatch", {
        project_id: projectId || undefined,
      });
      pushToast(res?.dispatch || "Dispatch executed", "good");
      await load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Dispatch failed", "bad");
    } finally {
      setBusyTrigger(false);
    }
  };

  const runJobNow = async (name: string) => {
    try {
      await api.post(`/api/scheduler/jobs/${encodeURIComponent(name)}/run`);
      pushToast(`Triggered job ${name}`, "good");
      await load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to trigger job", "bad");
    }
  };

  if (loading) return <LoadingState label="Loading Scheduler..." />;
  return (
    <div className="stack">
      <h1>Scheduler</h1>
      <Card
        title="Background Jobs"
        sub={lastTickAge !== null ? `Last scheduler tick: ${lastTickAge}s ago` : "AIDE orchestrator & watchdog loops"}
        actions={
          <div className="row gap-sm">
            <button type="button" className="btn small" disabled={busyTrigger} onClick={() => void triggerCycle()}>
              Run Cycle
            </button>
            <button type="button" className="btn primary small" disabled={busyTrigger} onClick={() => void triggerDispatch()}>
              Dispatch Now
            </button>
          </div>
        }
      >
        {jobs.length === 0 ? (
          <EmptyState title="No scheduled jobs" />
        ) : (
          <ul className="list">
            {jobs.map((j) => {
              const jobKey = j.name || j.id || "job";
              const label = j.paused ? "paused" : j.running ? "running" : j.status || "active";
              return (
                <li key={j.id || jobKey} className="item">
                  <div className="grow">
                    <div className="title">{j.name || j.id}</div>
                    <div className="meta">
                      {j.description ? `${j.description} | ` : ""}
                      {j.next_run || j.next_run_at ? relTime(j.next_run || j.next_run_at || undefined) : "-"}
                    </div>
                  </div>
                  <Badge tone={label === "paused" ? "warn" : label === "running" ? "info" : "good"}>{label}</Badge>
                  {j.name ? (
                    <button type="button" className="btn small" onClick={() => void runJobNow(j.name!)}>
                      Run Now
                    </button>
                  ) : null}
                </li>
              );
            })}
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
      <Card title="Recent Events" sub={`${fmtNum(events.length)} events`} actions={<ExportEvidenceButton />}>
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

import { Cpu, Layers, Pause, Play, Shield } from "lucide-react";
import { relTime } from "../core/format.ts";
import { Badge, Card, EmptyState } from "../ui/shared.tsx";
import type { AgentRow, JobRow, PresetRow, SdlcRoleProfile } from "./governance-types.ts";

export function GovernanceRolesTab({
  roleDepartments,
  agents,
  presets,
}: {
  roleDepartments: [string, SdlcRoleProfile[]][];
  agents: AgentRow[];
  presets: PresetRow[];
}) {
  return (
    <div className="stack">
      <Card
        title="13-Role Virtual Engineering Company Matrix"
        sub="7 departments with strict write scopes, model tiers, and downward-only privilege attenuation"
        actions={<Badge tone="violet">13 Standard Roles</Badge>}
      >
        <div className="stack">
          {roleDepartments.map(([dept, roles]) => (
            <div key={dept} className="stack">
              <div className="group-title">{dept}</div>
              <div className="role-grid">
                {roles.map((role) => {
                  const activeAgents = agents.filter((a) => a.role_id === role.id);
                  const rolePresets = presets.filter((p) => p.role_id === role.id);
                  return (
                    <div key={role.id} className="role-card">
                      <div className="row">
                        <Shield size={14} aria-hidden="true" />
                        <strong>{role.title}</strong>
                        <span className="spacer" />
                        <Badge tone={activeAgents.length > 0 ? "good" : "muted"}>
                          {activeAgents.length} agent(s)
                        </Badge>
                      </div>
                      <div className="entity-id">{role.id}</div>
                      <div className="meta"><strong>Phases:</strong> {role.sdlcPhases}</div>
                      <div className="meta"><strong>Write Scope:</strong> {role.writeScope}</div>
                      <div className="row">
                        <Badge tone="info"><Cpu size={11} /> {role.modelTier}</Badge>
                        {rolePresets.length > 0 ? <Badge tone="violet">{rolePresets.length} preset(s)</Badge> : null}
                      </div>
                      <div className="chips">
                        {role.rulebooks.map((rb) => (
                          <Badge key={rb} tone="muted"><Layers size={10} /> {rb}</Badge>
                        ))}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      </Card>
    </div>
  );
}

export function GovernanceSchedulerTab({
  jobs,
  lastTickAge,
  onTogglePause,
  onRunNow,
}: {
  jobs: JobRow[];
  lastTickAge: number | null;
  onTogglePause: (job: JobRow) => Promise<void>;
  onRunNow: (name: string) => Promise<void>;
}) {
  return (
    <Card
      title="Background Scheduler Jobs"
      sub={
        lastTickAge !== null
          ? `Last scheduler tick: ${lastTickAge}s ago`
          : "Watchdog, Mission Planner, Dispatcher, and Monitor loops"
      }
    >
      {jobs.length === 0 ? (
        <EmptyState title="No scheduler jobs registered" />
      ) : (
        <div className="list">
          {jobs.map((job) => (
            <div key={job.name} className="item">
              <div className="grow">
                <div className="row">
                  <strong>{job.name}</strong>
                  <Badge tone={job.paused ? "warn" : job.running ? "info" : "good"}>
                    {job.paused ? "paused" : job.running ? "running" : "active"}
                  </Badge>
                  {job.last_outcome ? <Badge tone="muted">{job.last_outcome}</Badge> : null}
                </div>
                {job.description ? <div className="meta">{job.description}</div> : null}
                <div className="meta">
                  Interval: {job.interval_seconds ?? "-"}s | Last run:{" "}
                  {job.last_run_at ? relTime(job.last_run_at) : "never"} | Next run:{" "}
                  {job.next_run_at ? relTime(job.next_run_at) : "-"}
                </div>
              </div>
              <div className="row">
                <button type="button" className="btn small" onClick={() => void onTogglePause(job)}>
                  {job.paused ? <Play size={12} /> : <Pause size={12} />}
                  <span>{job.paused ? "Resume" : "Pause"}</span>
                </button>
                <button type="button" className="btn small" onClick={() => void onRunNow(job.name)}>
                  Run Now
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}

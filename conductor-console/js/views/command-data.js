// Command Center data helpers: queue and project-scoped counts, scoping rules and the view model.
// Every request here is a read-only GET.
import { get as apiGet } from "../core/api.js";
import { get as storeGet } from "../core/store.js";

export const LIST_CAP = 500;
const TASK_CAP = 2000;
const ACTIVE_RUNS = "queued,claimed,running";
// Message status for dead-lettered messages, as used by the Messages view filter.
export const DEAD_STATUS = "dead";

function errorText(label, reason) {
  const msg = reason && reason.message ? reason.message : String(reason);
  return `${label}: ${msg}`;
}

// {n, capped} for a list fetched with a limit; capped means "at least n".
export function countOf(list, cap = LIST_CAP) {
  const n = Array.isArray(list) ? list.length : 0;
  return { n, capped: n >= cap };
}

export function countBy(list, key) {
  const out = {};
  for (const row of Array.isArray(list) ? list : []) {
    const value = String(row && row[key] !== undefined ? row[key] : "");
    out[value] = (out[value] || 0) + 1;
  }
  return out;
}

// Jobs the Scheduler would start on its next tick: enabled, not paused, not running, next run due.
export function dueJobs(jobs, now = Date.now()) {
  const list = Array.isArray(jobs) ? jobs : [];
  return list.filter((job) => {
    if (!job || !job.enabled || job.paused || job.running) return false;
    const next = Date.parse(job.next_run_at || "");
    return Number.isFinite(next) && next <= now;
  }).length;
}

function scoped(project, extra) {
  return project ? { project_id: project, ...extra } : { ...extra };
}

// Fetches queue depth (queued and dead-letter messages, due jobs) and, for a selected project,
// its task counts by status and active run counts. Never rejects; failures are listed in errors.
export async function fetchExtras(project) {
  const [queued, dead, jobs, tasks, runs] = await Promise.allSettled([
    apiGet("/api/messages", scoped(project, { status: "queued", limit: LIST_CAP })),
    apiGet("/api/messages", scoped(project, { status: DEAD_STATUS, limit: LIST_CAP })),
    apiGet("/api/scheduler/jobs"),
    project ? apiGet("/api/tasks", { project_id: project, limit: TASK_CAP }) : null,
    project ? apiGet("/api/runs", { project_id: project, status: ACTIVE_RUNS, limit: LIST_CAP }) : null,
  ]);
  const errors = [];
  const pick = (result, label, map) => {
    if (result.status === "fulfilled") return map(result.value);
    errors.push(errorText(label, result.reason));
    return null;
  };
  return {
    project,
    queued: pick(queued, "queued messages", (v) => countOf(v)),
    dead: pick(dead, "dead-letter messages", (v) => countOf(v)),
    due: pick(jobs, "scheduler jobs", (v) => dueJobs(v && v.jobs)),
    tasks: project ? pick(tasks, "project tasks", (v) => countBy(v, "status")) : null,
    runs: project ? pick(runs, "project runs", (v) => countBy(v, "status")) : null,
    errors,
  };
}

// API reachability for the health card, from the last snapshot attempt.
export function apiState(status, snapshotError, connection) {
  if (connection === "unauthorized") return "unauthorized";
  if (String(snapshotError || "").startsWith("status:")) return "down";
  return status ? "ok" : "unknown";
}

// Agents shown for a selected project: authorized for it or with it as home project.
export function scopeAgents(agents, project) {
  const ids = new Set((project.agent_ids || []).map(String));
  return agents.filter((a) => a && (ids.has(String(a.id)) || String(a.home_project_id || "") === String(project.id)));
}

// Attention items for the context: items without a project are system-wide and always shown.
export function scopeAttention(status, project) {
  const items = status && Array.isArray(status.attention) ? status.attention : [];
  if (!project) return items;
  return items.filter((item) => !item.project_id || String(item.project_id) === project);
}

function scopedCounts(project, extras, status, key) {
  if (project) return extras ? extras[key] : null;
  return (status && status[key]) || null;
}

// Builds the plain view model the card builders read. extras may belong to another project
// (a request still in flight after a context change); it is ignored then.
export function buildModel(extrasState, retryExtras) {
  const status = storeGet("status");
  const project = storeGet("project") || "";
  const projects = storeGet("projects") || [];
  const allAgents = storeGet("agents") || [];
  const snapshotError = storeGet("snapshotError") || "";
  const connection = storeGet("connection");
  const selected = project ? projects.find((p) => String(p.id) === project) || null : null;
  const extras = extrasState && extrasState.project === project ? extrasState : null;
  return {
    status, project, selected, allAgents, connection, snapshotError,
    api: apiState(status, snapshotError, connection),
    estop: status ? Boolean(status.emergency_stop) : null,
    projects: selected ? [selected] : projects,
    agents: selected ? scopeAgents(allAgents, selected) : allAgents,
    attention: scopeAttention(status, project),
    projectNames: Object.fromEntries(projects.map((p) => [p.id, p.name || p.id])),
    tasks: scopedCounts(project, extras, status, "tasks"),
    runs: scopedCounts(project, extras, status, "runs"),
    queue: extras,
    pending: !extras,
    retryExtras,
  };
}

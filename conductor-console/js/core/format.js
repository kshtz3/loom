// Formatting helpers and status maps. Every status returns {label, cls}; cls is a badge class
// from css/components.css (b-good, b-warn, b-bad, b-info, b-violet, b-muted). The label carries
// the state as text so color is never the only signal (Requirement 36.4).

const MINUTE = 60;
const HOUR = 3600;
const DAY = 86400;

function toDate(value) {
  if (value === null || value === undefined || value === "") return null;
  const date = value instanceof Date ? value : new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

export function relTime(value, now = Date.now()) {
  const date = toDate(value);
  if (!date) return "never";
  const diff = Math.round((now - date.getTime()) / 1000);
  const future = diff < 0;
  const secs = Math.abs(diff);
  let text;
  if (secs < 10) return "just now";
  if (secs < MINUTE) text = `${secs}s`;
  else if (secs < HOUR) text = `${Math.floor(secs / MINUTE)}m`;
  else if (secs < DAY) text = `${Math.floor(secs / HOUR)}h`;
  else text = `${Math.floor(secs / DAY)}d`;
  return future ? `in ${text}` : `${text} ago`;
}

export function absTime(value) {
  const date = toDate(value);
  if (!date) return "";
  const pad = (n) => String(n).padStart(2, "0");
  const day = `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
  return `${day} ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}

export function duration(ms) {
  if (ms === null || ms === undefined || !Number.isFinite(Number(ms))) return "";
  const total = Math.max(0, Number(ms));
  if (total < 1000) return `${Math.round(total)}ms`;
  const secs = Math.floor(total / 1000);
  if (secs < MINUTE) return `${(total / 1000).toFixed(secs < 10 ? 1 : 0)}s`;
  if (secs < HOUR) return `${Math.floor(secs / MINUTE)}m ${secs % MINUTE}s`;
  if (secs < DAY) return `${Math.floor(secs / HOUR)}h ${Math.floor((secs % HOUR) / MINUTE)}m`;
  return `${Math.floor(secs / DAY)}d ${Math.floor((secs % DAY) / HOUR)}h`;
}

export function elapsed(start, end = null, now = Date.now()) {
  const from = toDate(start);
  if (!from) return "";
  const to = toDate(end);
  return duration((to ? to.getTime() : now) - from.getTime());
}

export function bytes(n) {
  const value = Number(n);
  if (!Number.isFinite(value) || value < 0) return "";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let size = value;
  let unit = 0;
  while (size >= 1024 && unit < units.length - 1) {
    size /= 1024;
    unit += 1;
  }
  return unit === 0 ? `${size} B` : `${size.toFixed(size < 10 ? 1 : 0)} ${units[unit]}`;
}

// percent(0.42) -> "42%"; percent(3, 4) -> "75%"; percent(1, 0) -> "0%".
export function percent(part, total = undefined, digits = 0) {
  const p = Number(part);
  if (!Number.isFinite(p)) return "";
  let ratio = p;
  if (total !== undefined) {
    const t = Number(total);
    ratio = Number.isFinite(t) && t > 0 ? p / t : 0;
  }
  return `${(ratio * 100).toFixed(digits)}%`;
}

export function humanize(value) {
  const text = String(value ?? "").replace(/[_-]+/g, " ").trim();
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : "Unknown";
}

function entry(label, cls) {
  return Object.freeze({ label, cls });
}

function lookup(map, value) {
  const key = String(value ?? "");
  return map[key] || entry(humanize(key), "b-muted");
}

export const TASK_STATUS = Object.freeze({
  ready: entry("Ready", "b-info"),
  assigned: entry("Assigned", "b-violet"),
  running: entry("Running", "b-info"),
  review: entry("In review", "b-violet"),
  blocked: entry("Blocked", "b-warn"),
  done: entry("Done", "b-good"),
  failed: entry("Failed", "b-bad"),
  cancelled: entry("Cancelled", "b-muted"),
});

export const RUN_STATUS = Object.freeze({
  queued: entry("Queued", "b-muted"),
  claimed: entry("Claimed", "b-violet"),
  running: entry("Running", "b-info"),
  succeeded: entry("Succeeded", "b-good"),
  failed: entry("Failed", "b-bad"),
  expired: entry("Expired", "b-warn"),
  cancelled: entry("Cancelled", "b-muted"),
});

export const MISSION_STATUS = Object.freeze({
  planning: entry("Planning", "b-violet"),
  running: entry("Running", "b-info"),
  replanning: entry("Replanning", "b-warn"),
  completed: entry("Completed", "b-good"),
  completed_with_failures: entry("Completed with failures", "b-warn"),
  failed: entry("Failed", "b-bad"),
  cancelled: entry("Cancelled", "b-muted"),
});

export const AGENT_STATE = Object.freeze({
  offline: entry("Offline", "b-muted"),
  connected: entry("Connected", "b-info"),
  idle: entry("Idle", "b-good"),
  notified: entry("Notified", "b-info"),
  acknowledged: entry("Acknowledged", "b-info"),
  working: entry("Working", "b-violet"),
  awaiting_review: entry("Awaiting review", "b-violet"),
  reviewing: entry("Reviewing", "b-violet"),
  blocked: entry("Blocked", "b-warn"),
  stalled: entry("Stalled", "b-warn"),
  recovering: entry("Recovering", "b-warn"),
  error: entry("Error", "b-bad"),
});

export const MESSAGE_STATUS = Object.freeze({
  queued: entry("Queued", "b-muted"),
  delivered: entry("Delivered", "b-info"),
  acked: entry("Acknowledged", "b-good"),
});

export const JOB_OUTCOME = Object.freeze({
  "": entry("Not run yet", "b-muted"),
  ok: entry("OK", "b-good"),
  error: entry("Error", "b-bad"),
  running: entry("Running", "b-info"),
  paused: entry("Paused", "b-warn"),
  disabled: entry("Disabled", "b-muted"),
});

// Health also carries `dot`, the matching .dot modifier (good, warn, bad, or "" for unknown).
export const HEALTH = Object.freeze({
  good: Object.freeze({ label: "OK", cls: "b-good", dot: "good" }),
  warn: Object.freeze({ label: "Degraded", cls: "b-warn", dot: "warn" }),
  bad: Object.freeze({ label: "Down", cls: "b-bad", dot: "bad" }),
  unknown: Object.freeze({ label: "Unknown", cls: "b-muted", dot: "" }),
});

const HEALTH_ALIASES = Object.freeze({
  ok: "good", good: "good", up: "good", live: "good", online: "good", healthy: "good", true: "good",
  warn: "warn", degraded: "warn", stale: "warn", connecting: "warn", reconnecting: "warn",
  bad: "bad", down: "bad", error: "bad", offline: "bad", failed: "bad", unreachable: "bad", false: "bad",
});

export const taskStatus = (value) => lookup(TASK_STATUS, value);
export const runStatus = (value) => lookup(RUN_STATUS, value);
export const missionStatus = (value) => lookup(MISSION_STATUS, value);
export const agentState = (value) => lookup(AGENT_STATE, value);
export const messageStatus = (value) => lookup(MESSAGE_STATUS, value);

// jobOutcome accepts an outcome string or a job_json object (running and paused take precedence).
export function jobOutcome(value) {
  if (value && typeof value === "object") {
    if (value.running) return JOB_OUTCOME.running;
    if (value.enabled === false) return JOB_OUTCOME.disabled;
    if (value.paused) return JOB_OUTCOME.paused;
    return lookup(JOB_OUTCOME, value.last_outcome ?? "");
  }
  return lookup(JOB_OUTCOME, value ?? "");
}

// health(true) -> OK; health("stale") -> Degraded; health(null) -> Unknown. Optional label override.
export function health(value, label = "") {
  const key = value === null || value === undefined ? "" : String(value).toLowerCase();
  const base = HEALTH[HEALTH_ALIASES[key]] || HEALTH.unknown;
  return label ? Object.freeze({ ...base, label }) : base;
}

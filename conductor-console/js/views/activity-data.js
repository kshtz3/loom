// Activity view helpers: filter matching, actor types, time ranges and CSV export.
// Everything here is pure except downloadCsv, which saves a Blob in the browser.
//
// Server-side filters (sent to GET /api/events): q (summary contains, case-insensitive),
// kind (prefix) and project_id (exact). Client-side filters (over loaded rows): actor type,
// agent and time range. The backend has no "before" cursor, so older pages are reached by
// asking for a larger newest-first window (limit grows by PAGE_SIZE up to MAX_ROWS).

export const PAGE_SIZE = 200;
export const MAX_ROWS = 2000; // the API caps limit at 2000

export const TIME_RANGES = Object.freeze([
  { value: "", label: "Any time", seconds: 0 },
  { value: "1h", label: "Last hour", seconds: 3600 },
  { value: "24h", label: "Last 24 hours", seconds: 86400 },
  { value: "7d", label: "Last 7 days", seconds: 604800 },
  { value: "30d", label: "Last 30 days", seconds: 2592000 },
]);

export const ACTOR_TYPES = Object.freeze([
  { value: "", label: "Any actor" },
  { value: "operator", label: "Operator" },
  { value: "orchestrator", label: "Orchestrator" },
  { value: "scheduler", label: "Scheduler" },
  { value: "system", label: "System" },
  { value: "runner", label: "Runner" },
  { value: "agent", label: "Agent" },
  { value: "other", label: "Other" },
]);

const NAMED_ACTORS = new Set(["operator", "orchestrator", "scheduler", "system", "runner"]);
const AGENT_KEYS = ["agent_id", "assigned_agent_id", "recipient", "sender"];

export function emptyFilters(query = {}) {
  const pick = (key) => (typeof query[key] === "string" ? query[key] : "");
  return { q: pick("q"), kind: pick("kind"), actorType: pick("actor"), agent: pick("agent"), range: pick("range") };
}

// Query parameters for /api/events and /api/events/export.
export function serverParams(filters, projectId) {
  return { q: filters.q.trim(), kind: filters.kind.trim(), project_id: projectId || "" };
}

// Classifies an actor string. agentIds is a Set of agent id strings.
export function actorType(actor, agentIds = new Set()) {
  const raw = String(actor || "");
  const name = raw.toLowerCase();
  if (!name) return "system";
  if (NAMED_ACTORS.has(name)) return name;
  if (agentIds.has(raw)) return "agent";
  if (name.startsWith("runner")) return "runner";
  return "other";
}

// True when the event names the agent as actor or in a known data field.
export function involvesAgent(event, agentId) {
  if (!agentId) return true;
  if (String(event.actor || "") === agentId) return true;
  const data = event.data && typeof event.data === "object" ? event.data : {};
  return AGENT_KEYS.some((key) => data[key] !== undefined && String(data[key]) === agentId);
}

export function rangeCutoff(range, now = Date.now()) {
  const entry = TIME_RANGES.find((r) => r.value === range);
  return entry && entry.seconds ? now - entry.seconds * 1000 : null;
}

// Mirrors the backend filter so live events follow the same rules as fetched rows.
export function matchesServer(event, filters, projectId) {
  if (!event || typeof event !== "object") return false;
  const { q, kind, project_id: project } = serverParams(filters, projectId);
  if (project && String(event.project_id || "") !== project) return false;
  if (kind && !String(event.kind || "").startsWith(kind)) return false;
  if (q && !String(event.summary || "").toLowerCase().includes(q.toLowerCase())) return false;
  return true;
}

export function matchesClient(event, filters, agentIds = new Set(), now = Date.now()) {
  if (filters.actorType && actorType(event.actor, agentIds) !== filters.actorType) return false;
  if (!involvesAgent(event, filters.agent)) return false;
  const cutoff = rangeCutoff(filters.range, now);
  if (cutoff !== null) {
    const ts = Date.parse(event.ts || "");
    if (Number.isNaN(ts) || ts < cutoff) return false;
  }
  return true;
}

export const CSV_COLUMNS = Object.freeze(["id", "ts", "kind", "actor", "project_id", "summary", "data"]);

// One RFC 4180 cell. Objects become JSON. Cells that a spreadsheet would read as a formula
// get a leading apostrophe.
export function csvCell(value) {
  let text;
  if (value === null || value === undefined) text = "";
  else if (typeof value === "object") text = JSON.stringify(value);
  else text = String(value);
  if (typeof value === "string" && /^[=+\-@\t\r]/.test(text)) text = `'${text}`;
  if (/[",\r\n]/.test(text) || text !== text.trim()) return `"${text.replace(/"/g, '""')}"`;
  return text;
}

export function toCsv(rows) {
  const lines = [CSV_COLUMNS.join(",")];
  for (const row of rows) lines.push(CSV_COLUMNS.map((col) => csvCell(row ? row[col] : "")).join(","));
  return `\ufeff${lines.join("\r\n")}\r\n`;
}

export function exportName(ext, now = new Date()) {
  const pad = (n) => String(n).padStart(2, "0");
  const day = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}`;
  const time = `${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
  return `conductor-events-${day}-${time}.${ext}`;
}

// Saves rows as a CSV file through a Blob URL. Returns the filename.
export function downloadCsv(rows, filename = exportName("csv")) {
  const blob = new Blob([toCsv(rows)], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.rel = "noopener";
  link.style.display = "none";
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  return filename;
}

// Command Center cards: KPI row, system health and queue depth. Builders take the view model
// from command-data.js and return nodes; they never fetch.
import { taskStatus, runStatus, TASK_STATUS, RUN_STATUS, relTime } from "../core/format.js";
import { pillsFor } from "../shell/health.js";
import { h } from "../ui/dom.js";
import { errorState, loading } from "../ui/states.js";

const DOT_CLASS = Object.freeze({ good: "b-good", warn: "b-warn", bad: "b-bad" });

export function badge(state, label) {
  return h("span", { class: ["badge", state.cls] }, label === undefined ? state.label : label);
}

export function cardHead(title, sub, action) {
  return h("div", { class: "card-head" },
    h("div", null, h("h2", null, title), sub ? h("div", { class: "sub" }, sub) : null),
    action || null,
  );
}

export function navLink(href, label) {
  return h("a", { class: "btn small ghost", href }, label);
}

function sum(counts) {
  return Object.values(counts || {}).reduce((total, n) => total + (Number(n) || 0), 0);
}

// Badges "Ready 3", "Running 1" in the order of the status map, zero counts left out.
function countChips(counts, order, lookup) {
  const known = Object.keys(order);
  const extra = Object.keys(counts || {}).filter((key) => !known.includes(key));
  const chips = [...known, ...extra]
    .filter((key) => Number(counts && counts[key]) > 0)
    .map((key) => badge(lookup(key), `${lookup(key).label} ${counts[key]}`));
  return chips.length ? h("div", { class: "chips" }, chips) : null;
}

function kpiCard(label, value, hint, extra) {
  return h("div", { class: "card kpi" },
    h("span", { class: "label" }, label),
    h("span", { class: "value" }, value),
    hint ? h("span", { class: "hint" }, hint) : null,
    extra || null,
  );
}

function unavailable(label, pending, what) {
  return kpiCard(label, pending ? "..." : "?", pending ? `Loading ${what}...` : `Could not load ${what}`);
}

function tasksKpi(m) {
  const tasks = m.tasks;
  if (!tasks) return unavailable("Tasks", m.pending, "project tasks");
  const total = sum(tasks);
  const closed = (tasks.done || 0) + (tasks.cancelled || 0) + (tasks.failed || 0);
  const hint = total ? `${total - closed} open of ${total}` : "No tasks yet. Submit a mission in Orchestrator.";
  return kpiCard("Tasks", String(total), hint, countChips(tasks, TASK_STATUS, taskStatus));
}

function runsKpi(m) {
  const runs = m.runs;
  if (!runs) return unavailable("Active runs", m.pending, "project runs");
  const total = sum(runs);
  const hint = total ? "Headless runs queued, claimed or running" : "No headless runs in progress";
  return kpiCard("Active runs", String(total), hint, countChips(runs, RUN_STATUS, runStatus));
}

function capacityKpi(cap) {
  if (!cap) return kpiCard("Headless capacity", "?", "Capacity is not reported");
  const used = Number(cap.headless_in_use) || 0;
  const total = Number(cap.headless_capacity) || 0;
  const width = total ? Math.min(100, Math.round((used / total) * 100)) : 0;
  const factor = cap.limiting_factor || "unknown";
  const factorValue = cap.factors && cap.factors[factor] !== undefined ? ` (${cap.factors[factor]})` : "";
  const bar = h("div", {
    class: "progress", role: "progressbar", "aria-label": "Headless capacity in use",
    "aria-valuemin": "0", "aria-valuemax": String(total), "aria-valuenow": String(Math.min(used, total)),
  }, h("i", { style: { width: `${width}%` } }));
  const hint = `Limited by ${factor}${factorValue}. ${Number(cap.headless_free) || 0} free, system-wide.`;
  return kpiCard("Headless capacity", `${used} / ${total}`, hint, bar);
}

function ideKpi(cap) {
  if (!cap) return kpiCard("IDE capacity", "?", "Capacity is not reported");
  const hint = `IDE team lead slots online and accepting work. Total capacity ${Number(cap.total_capacity) || 0}.`;
  return kpiCard("IDE capacity", String(Number(cap.ide_capacity) || 0), hint);
}

export function kpiRow(m) {
  if (!m.status) return loading("Loading system status...");
  const cap = m.status.capacity || null;
  return h("div", { class: "grid cols-4" }, tasksKpi(m), runsKpi(m), capacityKpi(cap), ideKpi(cap));
}

// MCP_Server health is inferred from team lead heartbeats (the console cannot probe port 7051).
export function mcpItem(agents, now = Date.now()) {
  const list = Array.isArray(agents) ? agents : [];
  const beats = list.map((a) => Date.parse((a && a.last_heartbeat) || "")).filter(Number.isFinite);
  if (!beats.length) {
    return { name: "MCP", label: "No heartbeats yet", dot: "", title: "Inferred from team lead heartbeats" };
  }
  const title = `Last heartbeat ${relTime(Math.max(...beats), now)}`;
  const online = list.filter((a) => a && a.last_heartbeat && a.state !== "offline").length;
  if (online) return { name: "MCP", label: `${online} agent${online === 1 ? "" : "s"} reporting`, dot: "good", title };
  return { name: "MCP", label: "No recent heartbeats", dot: "warn", title };
}

// Health items in display order: API, Database, Ollama, Model, Scheduler, MCP, Runner, Live.
export function healthItems(m) {
  const items = pillsFor(m.status, m.api, m.connection);
  const at = items.findIndex((item) => item.name === "Scheduler");
  items.splice(at < 0 ? items.length : at + 1, 0, mcpItem(m.allAgents));
  return items;
}

function healthStat(item) {
  return h("div", { class: "stat" },
    h("span", { class: "label" }, item.name),
    h("span", { class: ["badge", DOT_CLASS[item.dot] || "b-muted"] }, item.label),
    item.title ? h("span", { class: "small muted", style: { display: "block", overflowWrap: "anywhere" } }, item.title) : null,
  );
}

export function healthCard(m) {
  return h("section", { class: "card", "aria-label": "System health" },
    cardHead("System health", "Every state is shown as text. MCP is inferred from team lead heartbeats."),
    h("div", { class: "stats" }, healthItems(m).map(healthStat)),
  );
}

function queueValue(count) {
  if (count === null || count === undefined) return "?";
  if (typeof count === "number") return String(count);
  return count.capped ? `${count.n}+` : String(count.n);
}

function queueStat(label, value, href, linkLabel) {
  return h("div", { class: "stat" },
    h("span", { class: "label" }, label),
    h("span", { class: "value" }, value),
    h("a", { class: "small", href }, linkLabel),
  );
}

function readyCount(m) {
  if (!m.tasks) return null;
  return Number(m.tasks.ready) || 0;
}

export function queueCard(m) {
  const q = m.queue;
  const head = cardHead("Queue depth", m.project ? "For the selected project; due jobs are system-wide" : "All projects");
  if (!q && m.pending) return h("section", { class: "card", "aria-label": "Queue depth" }, head, loading("Loading queues..."));
  const stats = h("div", { class: "stats" },
    queueStat("Ready tasks", queueValue(readyCount(m)), "#/tasks?status=ready", "Open tasks"),
    queueStat("Queued messages", queueValue(q && q.queued), "#/messages?status=queued", "Open messages"),
    queueStat("Dead-letter messages", queueValue(q && q.dead), "#/messages?status=dead", "Open dead letters"),
    queueStat("Due jobs", queueValue(q && q.due), "#/scheduler", "Open scheduler"),
  );
  const failed = q && q.errors.length ? errorState(`Could not load ${q.errors.join("; ")}`, m.retryExtras) : null;
  return h("section", { class: "card", "aria-label": "Queue depth" }, head, h("div", { class: "stack" }, stats, failed));
}

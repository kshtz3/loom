// Command Center (Requirement 37), the default landing view. Shows system health, KPIs
// (tasks by status, active runs, headless capacity with its limiting factor, IDE capacity),
// queue depth, projects with autonomy, pause and Emergency_Stop state, agents grouped by
// lifecycle state, needs-attention items with links, and a live activity feed.
// Respects the global project context (store "project"; "" means all projects).
import { get as storeGet, subscribe, onKind, loadSnapshot } from "../core/store.js";
import { h, mount } from "../ui/dom.js";
import { errorState } from "../ui/states.js";
import { buildModel, fetchExtras } from "./command-data.js";
import { kpiRow, healthCard, queueCard, cardHead, navLink } from "./command-panels.js";
import { projectsCard, agentsCard, attentionCard } from "./command-lists.js";
import { mountFeed } from "./command-feed.js";

const EXTRAS_MIN_MS = 8000;
const POLL_MS = 30000;
const SNAPSHOT_DEBOUNCE_MS = 1500;
const MINUTE_MS = 60000;
const SLOTS = ["scope", "alert", "kpis", "attention", "health", "queue", "projects", "agents"];

function createContext() {
  return {
    slots: {}, sigs: {}, extras: null, extrasGen: 0, extrasAt: 0,
    extrasTimer: null, pollTimer: null, snapTimer: null, offs: [], feed: null, disposed: false,
  };
}

function feedCard(ctx) {
  ctx.slots.feed = h("div");
  return h("section", { class: "card", "aria-label": "Live activity" },
    cardHead("Live activity", "Latest audited events. Heartbeats, scheduler ticks and run output are hidden.",
      navLink("#/activity", "Open Activity")),
    ctx.slots.feed,
  );
}

function layout(ctx, onRefresh) {
  for (const name of SLOTS) ctx.slots[name] = h("div");
  const s = ctx.slots;
  s.scope = h("p");
  return [
    h("div", { class: "view-head" },
      h("div", null, h("h1", null, "Command Center"), s.scope),
      h("button", { class: "btn", type: "button", onClick: onRefresh }, "Refresh"),
    ),
    s.alert,
    s.kpis,
    h("div", { class: "split" },
      h("div", { class: "stack" }, s.attention, feedCard(ctx)),
      h("div", { class: "stack" }, s.health, s.queue, s.projects, s.agents),
    ),
  ];
}

// Rebuilds a slot only when its input changed, so focus and scroll survive routine refreshes.
function paint(ctx, name, key, build) {
  const sig = JSON.stringify(key === undefined ? null : key);
  if (ctx.sigs[name] === sig) return;
  ctx.sigs[name] = sig;
  const node = build();
  const slot = ctx.slots[name];
  slot.hidden = !node;
  mount(slot, node);
}

function scopeText(m) {
  if (!m.project) return "All projects. System health, autonomy, agents, queues and problems at a glance.";
  const name = m.selected ? m.selected.name || m.selected.id : m.project;
  return `Project: ${name}. Capacity, health and due jobs are system-wide.`;
}

function alertNode(m) {
  if (!m.snapshotError) return null;
  const prefix = m.status ? "Some data could not be refreshed" : "Could not load the system status";
  return errorState(`${prefix}: ${m.snapshotError}`, () => loadSnapshot());
}

function healthKey(m) {
  const s = m.status;
  const core = s ? [s.database, s.ollama, s.scheduler, s.runners] : null;
  const beats = m.allAgents.map((a) => [a.id, a.state, a.last_heartbeat]);
  return [core, m.api, m.connection, beats, Math.floor(Date.now() / MINUTE_MS)];
}

function paintAll(ctx) {
  if (ctx.disposed) return;
  const m = buildModel(ctx.extras, () => requestExtras(ctx, true));
  const cap = m.status ? m.status.capacity : null;
  paint(ctx, "scope", scopeText(m), () => scopeText(m));
  paint(ctx, "alert", [m.snapshotError, Boolean(m.status)], () => alertNode(m));
  paint(ctx, "kpis", [m.tasks, m.runs, cap, Boolean(m.status), m.pending], () => kpiRow(m));
  paint(ctx, "attention", [m.attention, m.projectNames], () => attentionCard(m));
  paint(ctx, "health", healthKey(m), () => healthCard(m));
  paint(ctx, "queue", [m.project, m.tasks && m.tasks.ready, m.queue], () => queueCard(m));
  paint(ctx, "projects", [m.projects, m.estop], () => projectsCard(m));
  paint(ctx, "agents", [m.agents, m.project, Math.floor(Date.now() / MINUTE_MS)], () => agentsCard(m));
}

async function loadExtras(ctx) {
  const gen = ++ctx.extrasGen;
  ctx.extrasAt = Date.now();
  const extras = await fetchExtras(storeGet("project") || "");
  if (ctx.disposed || gen !== ctx.extrasGen) return;
  ctx.extras = extras;
  paintAll(ctx);
}

// Throttled refresh of queue depth and project counts; force runs it right away.
function requestExtras(ctx, force = false) {
  if (ctx.disposed) return;
  if (ctx.extrasTimer) {
    if (!force) return;
    clearTimeout(ctx.extrasTimer);
  }
  const wait = force ? 0 : Math.max(0, ctx.extrasAt + EXTRAS_MIN_MS - Date.now());
  ctx.extrasTimer = setTimeout(() => {
    ctx.extrasTimer = null;
    loadExtras(ctx);
  }, wait);
}

// Agent state signals are not audited events, so the shell does not refresh agents for them.
function scheduleSnapshot(ctx) {
  if (ctx.disposed || ctx.snapTimer) return;
  ctx.snapTimer = setTimeout(() => {
    ctx.snapTimer = null;
    if (!ctx.disposed) loadSnapshot();
  }, SNAPSHOT_DEBOUNCE_MS);
}

function onProjectChange(ctx) {
  paintAll(ctx);
  requestExtras(ctx, true);
  if (ctx.feed) ctx.feed.reload();
}

function wire(ctx) {
  const repaint = () => paintAll(ctx);
  ctx.offs.push(
    subscribe("status", () => {
      repaint();
      requestExtras(ctx);
    }),
    subscribe("projects", repaint),
    subscribe("agents", repaint),
    subscribe("connection", repaint),
    subscribe("snapshotError", repaint),
    subscribe("project", () => onProjectChange(ctx)),
    onKind(["message.new", "job."], () => requestExtras(ctx), { sources: ["signal", "event"] }),
    onKind("agent.state", () => scheduleSnapshot(ctx), { sources: ["signal"] }),
  );
  ctx.pollTimer = setInterval(() => {
    if (document.hidden) return;
    requestExtras(ctx);
    paintAll(ctx);
  }, POLL_MS);
}

function dispose(ctx) {
  ctx.disposed = true;
  ctx.offs.forEach((off) => off());
  ctx.offs = [];
  clearInterval(ctx.pollTimer);
  clearTimeout(ctx.extrasTimer);
  clearTimeout(ctx.snapTimer);
  if (ctx.feed) ctx.feed.destroy();
}

function refreshAll(ctx) {
  loadSnapshot();
  requestExtras(ctx, true);
  if (ctx.feed) ctx.feed.reload();
}

export async function render(root) {
  const ctx = createContext();
  mount(root, layout(ctx, () => refreshAll(ctx)));
  ctx.feed = mountFeed(ctx.slots.feed);
  wire(ctx);
  paintAll(ctx);
  if (!storeGet("status")) loadSnapshot();
  ctx.feed.reload();
  requestExtras(ctx, true);
  return () => dispose(ctx);
}

export default render;

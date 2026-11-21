// Command Center live feed: the last events from GET /api/events plus new Event_Stream events.
// Signals (agent.state, message.new, run.log, job.ran) never enter the feed, and noise events
// (heartbeats, listening challenges, no-op decisions) are filtered out (Requirement 37.6).
//
//   const feed = mountFeed(container);  feed.reload();  feed.destroy();
import { get as apiGet } from "../core/api.js";
import { get as storeGet, onKind } from "../core/store.js";
import { absTime, relTime } from "../core/format.js";
import { clear, h, mount } from "../ui/dom.js";
import { emptyState, errorState, loading } from "../ui/states.js";

export const FEED_LIMIT = 50;
const CLOCK_MS = 30000;
const NOISE_KINDS = new Set(["agent.heartbeat", "job.ran", "run.log"]);
const NOISE_PARTS = new Set(["heartbeat", "listening", "listening_challenge", "challenge", "noop", "no_op"]);

// True for events the Activity_Feed hides.
export function isNoise(event) {
  if (!event || typeof event !== "object") return true;
  const kind = String(event.kind || "").toLowerCase();
  if (!kind || NOISE_KINDS.has(kind)) return true;
  if (kind.split(".").some((part) => NOISE_PARTS.has(part))) return true;
  const data = event.data && typeof event.data === "object" ? event.data : {};
  return data.noop === true || data.no_op === true;
}

function eventId(event) {
  return Number(event && event.id) || 0;
}

function feedItem(event, names, fresh) {
  const project = event.project_id ? names[event.project_id] || event.project_id : "";
  const by = [event.actor ? `by ${event.actor}` : "", project ? `in ${project}` : ""].filter(Boolean).join(" ");
  return h("div", { class: ["feed-item", fresh ? "new" : ""] },
    h("span", { class: "feed-time", title: absTime(event.ts), dataset: { ts: event.ts || "" } }, relTime(event.ts)),
    h("span", { class: "feed-kind" }, event.kind),
    h("span", { class: "feed-text" }, event.summary || "", by ? h("span", { class: "muted" }, ` ${by}`) : null),
  );
}

function projectNames() {
  const projects = storeGet("projects") || [];
  return Object.fromEntries(projects.map((p) => [p.id, p.name || p.id]));
}

function feedEmpty() {
  return emptyState("No activity yet. This feed shows audited events such as task, run and mission changes.",
    "Submit a mission in Orchestrator or create a task; events appear here as they happen.");
}

function refreshClock(feed) {
  for (const node of feed.querySelectorAll(".feed-time")) {
    const ts = node.dataset.ts;
    if (ts) node.textContent = relTime(ts);
  }
}

function createState() {
  return { items: [], seen: new Set(), gen: 0, loading: false, failed: false, destroyed: false };
}

// Adds events not seen before, newest first, keeping at most FEED_LIMIT.
function merge(state, events) {
  for (const event of events) {
    const id = eventId(event);
    if (isNoise(event) || (id && state.seen.has(id))) continue;
    if (id) state.seen.add(id);
    state.items.push(event);
  }
  state.items.sort((a, b) => eventId(b) - eventId(a));
  state.items.length = Math.min(state.items.length, FEED_LIMIT);
}

function draw(feed, state) {
  const names = projectNames();
  if (!state.items.length) mount(feed, feedEmpty());
  else mount(feed, state.items.map((event) => feedItem(event, names, false)));
}

export function mountFeed(container) {
  const feed = h("div", { class: "feed", role: "log", "aria-live": "polite", "aria-label": "Live activity feed" });
  container.appendChild(feed);
  const state = createState();

  const reload = async () => {
    const gen = ++state.gen;
    Object.assign(state, { items: [], loading: true, failed: false });
    state.seen.clear();
    mount(feed, loading("Loading activity..."));
    const project = storeGet("project") || "";
    try {
      const rows = await apiGet("/api/events", { limit: FEED_LIMIT, project_id: project });
      if (state.destroyed || gen !== state.gen) return;
      merge(state, Array.isArray(rows) ? rows : []);
      state.loading = false;
      draw(feed, state);
    } catch (err) {
      if (state.destroyed || gen !== state.gen) return;
      Object.assign(state, { loading: false, failed: true });
      mount(feed, errorState(`Could not load activity: ${err && err.message ? err.message : err}`, reload));
    }
  };

  const onEvent = (event) => {
    if (state.destroyed || isNoise(event) || state.seen.has(eventId(event))) return;
    merge(state, [event]);
    if (state.loading || state.failed || !state.items.includes(event)) return;
    if (state.items[0] !== event) {
      draw(feed, state); // an older event replayed after a reconnect: keep id order
      return;
    }
    if (!feed.querySelector(".feed-item")) clear(feed);
    feed.prepend(feedItem(event, projectNames(), true));
    while (feed.childElementCount > FEED_LIMIT) feed.lastElementChild.remove();
  };

  const off = onKind("*", onEvent, { sources: ["event"], scoped: true });
  const clock = setInterval(() => refreshClock(feed), CLOCK_MS);
  const destroy = () => {
    state.destroyed = true;
    off();
    clearInterval(clock);
  };
  return { reload, destroy };
}

export default mountFeed;

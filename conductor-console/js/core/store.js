// Shared console state, change subscriptions and a small message bus.
// State keys: status, projects, agents, project, connection, lastEventId,
// plus snapshotError (message of the last failed snapshot fetch, or "").
// The project context lives only in browser storage; changing it never
// calls the API.

import { get as apiGet } from "./api.js";

export const PROJECT_KEY = "conductor.project";

// localStorage guard so the module also imports outside a browser.
function storage() {
  try {
    const s = globalThis.localStorage;
    return s && typeof s.getItem === "function" ? s : null;
  } catch {
    return null;
  }
}

function readProject() {
  try {
    const s = storage();
    return (s && s.getItem(PROJECT_KEY)) || "";
  } catch {
    return "";
  }
}

function writeProject(id) {
  try {
    const s = storage();
    if (!s) return;
    if (id) s.setItem(PROJECT_KEY, id);
    else s.removeItem(PROJECT_KEY);
  } catch {
    // Storage full or blocked; keep the in-memory value.
  }
}

const state = {
  status: null,
  projects: [],
  agents: [],
  project: readProject(),
  connection: "connecting",
  lastEventId: 0,
  snapshotError: "",
};

const subscribers = new Map(); // key or "*" -> Set of fn(value, key)
const handlers = new Map(); // pattern -> Set of fn(payload, type)

function safeCall(fn, a, b) {
  try {
    fn(a, b);
  } catch (err) {
    console.error("store listener failed", err);
  }
}

function notify(key, value) {
  for (const fn of [...(subscribers.get(key) || [])]) safeCall(fn, value, key);
  for (const fn of [...(subscribers.get("*") || [])]) safeCall(fn, value, key);
}

// Returns the current value of one key, or a shallow copy of all state.
export function get(key) {
  if (key === undefined) return { ...state };
  return state[key];
}

// Normalizes a value before it is stored. Lists accept either an array or
// an {items: [...]} wrapper so the console tolerates both API shapes.
function normalize(key, value) {
  if (key === "projects" || key === "agents") {
    if (Array.isArray(value)) return value;
    if (value && Array.isArray(value.items)) return value.items;
    return [];
  }
  if (key === "project") return value ? String(value) : "";
  if (key === "lastEventId") return Number(value) || 0;
  return value;
}

function projectExists(id) {
  return state.projects.some((p) => p && String(p.id) === id);
}

// Sets one key and notifies its subscribers when the value changed.
// Setting "project" persists it; setting "projects" drops a stale context.
export function set(key, value) {
  const next = normalize(key, value);
  if (Object.is(state[key], next)) return;
  state[key] = next;
  if (key === "project") writeProject(next);
  notify(key, next);
  if (key === "projects" && state.project && !projectExists(state.project)) {
    set("project", "");
  }
}

// Subscribes to one key ("*" for every key). Returns an unsubscribe function.
export function subscribe(key, fn) {
  if (!subscribers.has(key)) subscribers.set(key, new Set());
  subscribers.get(key).add(fn);
  return () => {
    const set_ = subscribers.get(key);
    if (!set_) return;
    set_.delete(fn);
    if (set_.size === 0) subscribers.delete(key);
  };
}

// Selects a project id, or "" for "All projects". Local only.
export function setProject(id) {
  const value = id ? String(id) : "";
  set("project", value && state.projects.length && !projectExists(value) ? "" : value);
}

export function currentProject() {
  return state.projects.find((p) => p && String(p.id) === state.project) || null;
}

// Moves lastEventId forward only; replayed or late ids never move it back.
export function advanceEventId(id) {
  const n = Number(id) || 0;
  if (n > state.lastEventId) set("lastEventId", n);
}

// Pattern rules shared by on() and onKind():
//   "*" matches everything; a pattern ending in "." or "*" is a prefix
//   ("task." matches "task.created"); anything else must match exactly.
export function matches(pattern, value) {
  const text = String(value || "");
  if (pattern === "*") return true;
  if (pattern.endsWith("*")) return text.startsWith(pattern.slice(0, -1));
  if (pattern.endsWith(".")) return text.startsWith(pattern);
  return pattern === text;
}

export function kindMatches(kind, patterns) {
  const list = Array.isArray(patterns) ? patterns : [patterns];
  return list.some((p) => matches(String(p), kind));
}

// Bus listener. type is an exact type ("event", "signal") or a pattern.
// Returns an off function.
export function on(type, fn) {
  const key = String(type);
  if (!handlers.has(key)) handlers.set(key, new Set());
  handlers.get(key).add(fn);
  return () => {
    const set_ = handlers.get(key);
    if (!set_) return;
    set_.delete(fn);
    if (set_.size === 0) handlers.delete(key);
  };
}

// Calls every listener whose pattern matches type with (payload, type).
export function emit(type, payload) {
  for (const [pattern, fns] of [...handlers]) {
    if (!matches(pattern, type)) continue;
    for (const fn of [...fns]) safeCall(fn, payload, type);
  }
}

function payloadProject(payload) {
  if (!payload || typeof payload !== "object") return null;
  if (payload.project_id) return String(payload.project_id);
  const data = payload.data;
  return data && data.project_id ? String(data.project_id) : null;
}

// Listens to socket "event" and "signal" messages whose kind matches any
// pattern. With scoped: true, items for another project than the selected
// context are skipped (items without a project always pass).
// fn receives (payload, type). Returns an off function.
export function onKind(patterns, fn, { sources = ["event", "signal"], scoped = false } = {}) {
  const handler = (payload, type) => {
    if (!payload || !kindMatches(payload.kind, patterns)) return;
    if (scoped && state.project) {
      const pid = payloadProject(payload);
      if (pid && pid !== state.project) return;
    }
    fn(payload, type);
  };
  const offs = sources.map((source) => on(source, handler));
  return () => offs.forEach((off) => off());
}

function failure(label, reason) {
  const msg = reason && reason.message ? reason.message : String(reason);
  return `${label}: ${msg}`;
}

async function fetchSnapshot() {
  const [status, projects, agents] = await Promise.allSettled([
    apiGet("/api/system/status"),
    apiGet("/api/projects"),
    apiGet("/api/agents"),
  ]);
  const errors = [];
  if (status.status === "fulfilled") set("status", status.value);
  else errors.push(failure("status", status.reason));
  if (projects.status === "fulfilled") set("projects", projects.value);
  else errors.push(failure("projects", projects.reason));
  if (agents.status === "fulfilled") set("agents", agents.value);
  else errors.push(failure("agents", agents.reason));
  set("snapshotError", errors.join("; "));
  return { ok: errors.length === 0, errors };
}

let inflight = null;

// Fetches status, projects and agents in parallel and replaces those keys.
// Keys whose fetch failed keep their previous value. Concurrent calls share
// one request. Resolves to {ok, errors}; never rejects.
export function loadSnapshot() {
  if (!inflight) {
    inflight = fetchSnapshot().finally(() => {
      inflight = null;
    });
  }
  return inflight;
}

// Namespace object for callers that prefer store.x() style access.
export const store = {
  get, set, subscribe, setProject, currentProject, advanceEventId,
  on, emit, onKind, matches, kindMatches, loadSnapshot,
  get lastEventId() {
    return state.lastEventId;
  },
  get project() {
    return state.project;
  },
};

export default store;

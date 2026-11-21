// Hash router: matches location.hash against routes.js, lazily imports the view module, calls the
// previous view's cleanup, marks the active nav link and moves focus to #main.
// The view module contract is documented at the top of js/routes.js.
import { routes as defaultRoutes, DEFAULT_PATH } from "../routes.js";
import { h, mount } from "../ui/dom.js";
import { errorState, loading } from "../ui/states.js";

const state = {
  root: null,
  nav: null,
  table: defaultRoutes,
  current: null,
  cleanup: null,
  token: 0,
  started: false,
};

function segmentsOf(path) {
  return String(path || "").split("/").filter(Boolean);
}

function queryOf(text) {
  const out = {};
  for (const [key, value] of new URLSearchParams(text || "")) out[key] = value;
  return out;
}

function matchPattern(pattern, segments) {
  const parts = segmentsOf(pattern);
  if (parts.length !== segments.length) return null;
  const params = {};
  for (let i = 0; i < parts.length; i += 1) {
    if (parts[i].startsWith(":")) {
      try {
        params[parts[i].slice(1)] = decodeURIComponent(segments[i]);
      } catch {
        return null;
      }
    } else if (parts[i] !== segments[i]) {
      return null;
    }
  }
  return params;
}

// "#/missions/42?tab=runs" gives {path: "/missions/42", query: "tab=runs"}.
export function parseHash(hash) {
  const raw = String(hash || "").replace(/^#/, "");
  const cut = raw.indexOf("?");
  const pathPart = cut >= 0 ? raw.slice(0, cut) : raw;
  return { path: "/" + segmentsOf(pathPart).join("/"), query: cut >= 0 ? raw.slice(cut + 1) : "" };
}

// Pure matcher. Returns {route, params, path} or null when no route matches.
export function matchRoute(hash, table = defaultRoutes) {
  const { path, query } = parseHash(hash);
  const segments = segmentsOf(path);
  for (const route of table) {
    const params = matchPattern(route.path, segments);
    if (params) return { route, params: { ...params, query: queryOf(query) }, path };
  }
  return null;
}

// Marks the nav link whose href is "#" + navKey of the current route. Safe to call after main.js
// rebuilds the nav (for example when the attention count changes).
export function markActiveNav() {
  if (!state.nav) return;
  const key = state.current ? "#" + (state.current.route.navKey || state.current.route.path) : "";
  for (const link of state.nav.querySelectorAll("a[href]")) {
    const active = link.getAttribute("href") === key;
    link.classList.toggle("active", active);
    if (active) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
}

async function safeCleanup(fn) {
  if (typeof fn !== "function") return;
  try {
    await fn();
  } catch (err) {
    console.error("View cleanup failed", err);
  }
}

async function runCleanup() {
  const fn = state.cleanup;
  state.cleanup = null;
  await safeCleanup(fn);
}

function focusMain() {
  if (!state.root) return;
  state.root.focus({ preventScroll: true });
  if (typeof window.scrollTo === "function") window.scrollTo(0, 0);
}

function showError(match, err, attempt) {
  console.error(`View ${match.route.module} failed`, err);
  const reason = err && err.message ? err.message : String(err);
  const message = `Could not show ${match.route.label}: ${reason}`;
  mount(state.root, errorState(message, () => show(match, attempt + 1)));
}

// Each view renders into a fresh container so a stale render that resolves after the Operator
// navigated away writes into a detached node. display: contents keeps #main's flex layout.
function viewHost() {
  return h("div", { class: "view-root", style: { display: "contents" } });
}

async function renderView(match, attempt, token) {
  const mod = await match.route.load(attempt);
  if (token !== state.token) return;
  if (!mod || typeof mod.render !== "function") {
    throw new Error(`${match.route.module} does not export render(root, params)`);
  }
  const host = viewHost();
  mount(state.root, host);
  const cleanup = await mod.render(host, match.params);
  if (token !== state.token) {
    await safeCleanup(cleanup);
    return;
  }
  state.cleanup = typeof cleanup === "function" ? cleanup : null;
}

async function show(match, attempt = 0) {
  const token = ++state.token;
  state.current = match;
  markActiveNav();
  document.title = `${match.route.label} | Conductor`;
  await runCleanup();
  if (token !== state.token) return;
  mount(state.root, loading());
  try {
    await renderView(match, attempt, token);
  } catch (err) {
    if (token !== state.token) return;
    showError(match, err, attempt);
  }
  if (token === state.token) focusMain();
}

function resolve() {
  let match = matchRoute(location.hash, state.table);
  if (!match) {
    history.replaceState(null, "", "#" + DEFAULT_PATH);
    match = matchRoute("#" + DEFAULT_PATH, state.table);
  }
  return show(match);
}

// Starts routing. Call once from main.js after the nav is built.
export function startRouter({ root, nav, routes } = {}) {
  state.root = root || document.getElementById("main");
  state.nav = nav || document.getElementById("nav");
  if (routes) state.table = routes;
  if (!state.started) {
    state.started = true;
    window.addEventListener("hashchange", resolve);
  }
  return resolve();
}

// navigate("/missions/42"). Re-renders when the hash is already the target.
export function navigate(path) {
  const target = "#" + (String(path).startsWith("/") ? path : "/" + path);
  if (location.hash === target) return refresh();
  location.hash = target;
  return undefined;
}

// Re-renders the current route (runs its cleanup first).
export function refresh() {
  return resolve();
}

// The current {route, params, path}, or null before the first render.
export function currentRoute() {
  return state.current;
}

// Console bootstrap: token gate, nav with the attention count, project selector, health pills,
// version label, Emergency_Stop control, Event_Stream client and router start.
import { get as apiGet, UNAUTHORIZED_EVENT } from "./core/api.js";
import { get as storeGet, subscribe, setProject, loadSnapshot, onKind } from "./core/store.js";
import * as ws from "./core/ws.js";
import { startRouter, refresh } from "./core/router.js";
import { requireToken } from "./shell/token.js";
import { renderPills } from "./shell/health.js";
import { buildNav, setAttentionCount, attentionCount, renderProjectOptions } from "./shell/nav.js";
import { renderEstop, wireEstop } from "./shell/estop.js";

const STATUS_REFRESH_MS = 15000;
const EVENT_DEBOUNCE_MS = 1000;

// Event kinds that can change health, attention, projects, agents or the Emergency_Stop.
const REFRESH_KINDS = [
  "system.", "settings.", "task.", "run.", "mission.", "project.", "agent.", "runner.", "attention.", "job.failed",
];

const el = {
  nav: document.getElementById("nav"),
  select: document.getElementById("project-select"),
  pills: document.getElementById("health-pills"),
  version: document.getElementById("version"),
  estop: document.getElementById("estop"),
  banner: document.getElementById("estop-banner"),
  main: document.getElementById("main"),
};

const shell = { api: "unknown", routerStarted: false, timer: null, debounce: null };

function drawPills() {
  renderPills(el.pills, storeGet("status"), shell.api, storeGet("connection"));
}

function onStatus(status) {
  if (status && status.database !== undefined) shell.api = "ok";
  setAttentionCount(el.nav, attentionCount(status));
  renderEstop(el.estop, el.banner, status);
  if (status && status.version && el.version && !el.version.dataset.fromMeta) {
    el.version.textContent = `v${status.version}`;
  }
  drawPills();
}

function onSnapshotError(message) {
  if (String(message || "").startsWith("status:") && shell.api !== "unauthorized") {
    shell.api = "down";
    drawPills();
  }
}

function wireStore() {
  subscribe("status", onStatus);
  subscribe("snapshotError", onSnapshotError);
  subscribe("connection", drawPills);
  subscribe("projects", (projects) => renderProjectOptions(el.select, projects, storeGet("project")));
  subscribe("project", (project) => {
    if (el.select && el.select.value !== project) el.select.value = project;
  });
}

function wireProjectSelect() {
  if (!el.select) return;
  renderProjectOptions(el.select, storeGet("projects"), storeGet("project"));
  el.select.addEventListener("change", () => setProject(el.select.value));
}

async function loadVersion() {
  try {
    const meta = await apiGet("/api/meta");
    if (meta && meta.version && el.version) {
      el.version.textContent = `v${meta.version}`;
      el.version.dataset.fromMeta = "1";
    }
  } catch {
    // The status payload also carries the version; onStatus fills it in.
  }
}

function scheduleRefresh() {
  clearTimeout(shell.debounce);
  shell.debounce = setTimeout(() => {
    shell.debounce = null;
    loadSnapshot();
  }, EVENT_DEBOUNCE_MS);
}

function startPolling() {
  clearInterval(shell.timer);
  shell.timer = setInterval(() => {
    if (!document.hidden) loadSnapshot();
  }, STATUS_REFRESH_MS);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) loadSnapshot();
  });
  onKind(REFRESH_KINDS, scheduleRefresh, { sources: ["event"] });
}

// Called after the token gate accepted a new token: reconnect, resync and redraw the view.
function afterNewToken() {
  shell.api = "unknown";
  ws.restart();
  loadSnapshot();
  loadVersion();
  if (shell.routerStarted) refresh();
}

async function onUnauthorized() {
  shell.api = "unauthorized";
  drawPills();
  const changed = await requireToken();
  if (changed) {
    afterNewToken();
    return;
  }
  // The stored token still works (a stale 401 or a closed socket): make sure the stream runs.
  if (shell.api === "unauthorized") shell.api = "unknown";
  if (!ws.isRunning()) ws.start();
  loadSnapshot();
}

function startRouting() {
  shell.routerStarted = true;
  return startRouter({ root: el.main, nav: el.nav });
}

async function boot() {
  buildNav(el.nav);
  wireStore();
  wireProjectSelect();
  wireEstop(el.estop, el.banner);
  renderEstop(el.estop, el.banner, storeGet("status"));
  drawPills();
  window.addEventListener(UNAUTHORIZED_EVENT, () => {
    onUnauthorized();
  });
  await requireToken();
  ws.start();
  loadSnapshot();
  loadVersion();
  startPolling();
  await startRouting();
}

boot().catch((err) => {
  console.error("Console start failed", err);
});

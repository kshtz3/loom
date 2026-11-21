// Shared live log panel for one headless run (Requirements 20.6, 47.11).
//
//   const stop = mountRunLog(container, runId, { onRun });
//
// Appends a .log block to container and fills it from GET /api/runs/{id}/logs?after=<last id>.
// A fetch happens on mount, on every run.log signal for this run, on run.* events for this run,
// and every 5 s. Lines are styled by kind: l-text, l-tool, l-error (other kinds use l-text).
// The panel follows new output unless the Operator scrolled up. Polling stops once the run
// reaches a terminal status (anything except queued, claimed, running) and the remaining lines
// were read. opts.onRun(run) is called with each run record fetched (for status badges).
// Returns a cleanup function that stops polling and removes the bus listeners.

import { get as apiGet } from "../core/api.js";
import { onKind } from "../core/store.js";
import { absTime } from "../core/format.js";
import { h } from "../ui/dom.js";

const POLL_MS = 5000;
const PAGE = 500;
const MAX_LINES = 5000;
const STICK_PX = 24;
const ACTIVE = new Set(["queued", "claimed", "running"]);
const KIND_CLASS = { text: "l-text", tool: "l-tool", error: "l-error" };

function lineClass(kind) {
  return KIND_CLASS[String(kind || "")] || "l-text";
}

function errorText(err) {
  return err && err.message ? err.message : String(err);
}

function payloadRunId(payload) {
  const data = payload && payload.data;
  if (data && data.run_id) return String(data.run_id);
  return payload && payload.run_id ? String(payload.run_id) : "";
}

// Builds the log element and the helpers that write into it.
function createPanel() {
  const el = h("div", { class: "log", role: "log", "aria-live": "polite", "aria-label": "Run output" });
  const placeholder = h("div", { class: "muted" }, "No output yet.");
  el.appendChild(placeholder);
  let stick = true;
  let notice = null;
  el.addEventListener("scroll", () => {
    stick = el.scrollHeight - el.scrollTop - el.clientHeight < STICK_PX;
  });
  const follow = () => {
    if (stick) el.scrollTop = el.scrollHeight;
  };
  const dropPlaceholder = () => {
    if (placeholder.parentNode) placeholder.remove();
  };
  return {
    el,
    lines(items) {
      if (!items.length) return;
      dropPlaceholder();
      for (const item of items) {
        el.appendChild(h("div", { class: lineClass(item.kind), title: item.ts ? absTime(item.ts) : null },
          String(item.text ?? "")));
      }
      while (el.childElementCount > MAX_LINES) el.firstElementChild.remove();
      follow();
    },
    notice(message, cls) {
      if (notice && notice.textContent === message) return;
      if (notice) notice.remove();
      notice = message ? h("div", { class: cls }, message) : null;
      if (notice) {
        el.appendChild(notice);
        follow();
      }
    },
    clearNotice() {
      if (notice) notice.remove();
      notice = null;
    },
  };
}

// Reads every log page after lastId. Returns the new lastId.
async function readLogs(runId, lastId, panel) {
  let after = lastId;
  for (;;) {
    const rows = await apiGet(`/api/runs/${encodeURIComponent(runId)}/logs`, { after, limit: PAGE });
    const items = Array.isArray(rows) ? rows : [];
    panel.lines(items);
    for (const item of items) after = Math.max(after, Number(item.id) || 0);
    if (items.length < PAGE) return after;
  }
}

function terminalNotice(run) {
  const status = String(run.status || "");
  const reason = run.error || run.finish_reason || "";
  return reason ? `Run ${status}: ${reason}` : `Run ${status}.`;
}

// Runs pass() at most once at a time; a request during a pass queues one more pass.
// pass(ctl) may call ctl.stop(). onError(err) reports a failed pass.
function createPoller(pass, onError) {
  const ctl = { stopped: false, timer: null, offs: [] };
  let busy = false;
  let again = false;
  ctl.stop = () => {
    ctl.stopped = true;
    if (ctl.timer) clearInterval(ctl.timer);
    ctl.timer = null;
    ctl.offs.forEach((off) => off());
    ctl.offs = [];
  };
  ctl.tick = async () => {
    if (ctl.stopped) return;
    if (busy) {
      again = true;
      return;
    }
    busy = true;
    try {
      await pass(ctl);
    } catch (err) {
      if (!ctl.stopped) onError(err);
    } finally {
      busy = false;
    }
    if (again && !ctl.stopped) {
      again = false;
      ctl.tick();
    }
  };
  return ctl;
}

export function mountRunLog(container, runId, opts = {}) {
  const panel = createPanel();
  container.appendChild(panel.el);
  const id = String(runId || "");
  let lastId = 0;

  // Status first, then logs: lines written before the run finished are all read in this pass.
  const pass = async (ctl) => {
    const run = await apiGet(`/api/runs/${encodeURIComponent(id)}`);
    if (ctl.stopped) return;
    if (typeof opts.onRun === "function") opts.onRun(run);
    lastId = await readLogs(id, lastId, panel);
    if (ctl.stopped) return;
    panel.clearNotice();
    if (run && run.status && !ACTIVE.has(run.status)) {
      panel.notice(terminalNotice(run), run.status === "succeeded" ? "muted" : "l-error");
      ctl.stop();
    }
  };
  const ctl = createPoller(pass, (err) => panel.notice(`Could not load run output: ${errorText(err)}`, "l-error"));

  if (!id) {
    panel.notice("No run selected.", "muted");
    return ctl.stop;
  }
  const forThisRun = (payload) => {
    if (payloadRunId(payload) === id) ctl.tick();
  };
  ctl.offs.push(onKind("run.log", forThisRun, { sources: ["signal"] }));
  ctl.offs.push(onKind("run.", forThisRun, { sources: ["event"] }));
  ctl.timer = setInterval(ctl.tick, POLL_MS);
  ctl.tick();
  return ctl.stop;
}

export default mountRunLog;

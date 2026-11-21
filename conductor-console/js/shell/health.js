// Health pills for the top bar. pillsFor() is pure: it maps the /api/system/status payload, the
// API reachability state and the Event_Stream connection state to a list of pills. renderPills()
// draws them into #health-pills. Every pill shows its state as text, never by color alone.
import { health } from "../core/format.js";
import { h, mount } from "../ui/dom.js";

const UNKNOWN = health(null);

function pill(name, state, title = "") {
  return { name, label: state.label, dot: state.dot, title };
}

function apiPill(api) {
  if (api === "ok") return pill("API", health("good", "OK"));
  if (api === "unauthorized") return pill("API", health("bad", "Unauthorized"), "The API token was rejected");
  if (api === "down") return pill("API", health("bad", "Down"), "The status request failed");
  return pill("API", UNKNOWN);
}

function databasePill(status) {
  if (!status) return pill("Database", UNKNOWN);
  return pill("Database", status.database ? health("good", "OK") : health("bad", "Down"));
}

function ollamaPill(status) {
  const ollama = status && status.ollama;
  if (!ollama) return pill("Ollama", UNKNOWN);
  if (ollama.reachable) return pill("Ollama", health("good", "OK"));
  return pill("Ollama", health("bad", "Unreachable"), ollama.error || "");
}

function modelPill(status) {
  const ollama = status && status.ollama;
  if (!ollama) return pill("Model", UNKNOWN);
  const name = ollama.model || "not set";
  if (!ollama.reachable) return pill("Model", health(null, name), "Ollama is unreachable");
  if (ollama.model_available) return pill("Model", health("good", name), "Model is installed");
  const installed = Array.isArray(ollama.models) && ollama.models.length
    ? `Installed: ${ollama.models.join(", ")}`
    : "No models installed";
  return pill("Model", health("bad", `${name} missing`), installed);
}

function schedulerPill(status) {
  const scheduler = status && status.scheduler;
  if (!scheduler) return pill("Scheduler", UNKNOWN);
  const age = scheduler.last_tick_age_seconds;
  if (age === null || age === undefined) return pill("Scheduler", health("bad", "Not ticking"));
  const title = `Last tick ${Math.round(Number(age))}s ago`;
  if (scheduler.stale) return pill("Scheduler", health("warn", "Stale"), title);
  return pill("Scheduler", health("good", "OK"), title);
}

function runnerPill(status) {
  if (!status || !Array.isArray(status.runners)) return pill("Runner", UNKNOWN);
  const runners = status.runners;
  if (!runners.length) return pill("Runner", health("warn", "None online"), "Start scripts/automation/start-runner.ps1");
  const slots = runners.reduce((sum, r) => sum + (Number(r.slots) || 0), 0);
  const busy = runners.reduce((sum, r) => sum + (Number(r.busy) || 0), 0);
  const label = `${runners.length} online, ${busy}/${slots} busy`;
  const title = runners.map((r) => r.hostname || r.id).join(", ");
  return pill("Runner", health("good", label), title);
}

const CONNECTION = Object.freeze({
  live: health("good", "Live"),
  connecting: health("warn", "Connecting"),
  reconnecting: health("warn", "Reconnecting"),
  offline: health("bad", "Offline"),
  unauthorized: health("bad", "Unauthorized"),
});

function livePill(connection) {
  return pill("Live", CONNECTION[connection] || UNKNOWN, "Event stream connection");
}

// status: /api/system/status payload or null. api: "ok", "down", "unauthorized" or "unknown".
// connection: store connection state. Returns [{name, label, dot, title}] in display order.
export function pillsFor(status, api, connection) {
  return [
    apiPill(api),
    databasePill(status),
    ollamaPill(status),
    modelPill(status),
    schedulerPill(status),
    runnerPill(status),
    livePill(connection),
  ];
}

function pillNode(item) {
  const title = item.title ? `${item.name}: ${item.label}. ${item.title}` : `${item.name}: ${item.label}`;
  return h("span", { class: ["pill", item.dot], title },
    h("span", { class: ["dot", item.dot], "aria-hidden": "true" }),
    `${item.name}: `,
    h("strong", null, item.label),
  );
}

export function renderPills(container, status, api, connection) {
  if (!container) return;
  mount(container, pillsFor(status, api, connection).map(pillNode));
}

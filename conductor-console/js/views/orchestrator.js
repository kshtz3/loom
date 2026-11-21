// Orchestrator view: model selection and health, the versioned policy, decision records,
// "Run cycle now" and the chat panel from ./orchestrator-chat.js (loaded on demand so this view
// still renders when that module is missing or fails).
import { get, post, patch } from "../core/api.js";
import { subscribe, onKind } from "../core/store.js";
import { health as healthEntry } from "../core/format.js";
import { h, mount } from "../ui/dom.js";
import { errorState, loading } from "../ui/states.js";
import { toast } from "../ui/toast.js";
import { createDecisions } from "./orchestrator-decisions.js";

const REFRESH_KINDS = ["mission.", "settings.", "orchestrator.", "attention.plan_failed"];
const EVENT_DEBOUNCE_MS = 1500;
const AFTER_CYCLE_MS = 4000;

function messageOf(err) {
  return err && err.message ? err.message : String(err);
}

function pill(name, entry) {
  return h(
    "span",
    { class: ["pill", entry.dot] },
    h("span", { class: ["dot", entry.dot], "aria-hidden": "true" }),
    h("strong", null, name),
    entry.label,
  );
}

function healthPills(hp) {
  const reach = hp.reachable ? healthEntry("good", "Reachable") : healthEntry("bad", "Unreachable");
  let model = healthEntry(null, "Unknown");
  if (hp.model_available) model = healthEntry("good", "Installed");
  else if (hp.reachable) model = healthEntry("warn", "Not installed");
  return h("div", { class: "row" }, pill("Ollama", reach), pill("Model", model));
}

function modelOptions(models, current, choice) {
  const names = models.map((m) => m.name).filter(Boolean);
  const options = models.filter((m) => m.name).map((m) => {
    const extra = [m.parameters, m.family].filter(Boolean).join(", ");
    return h("option", { value: m.name, selected: m.name === choice }, extra ? `${m.name} (${extra})` : m.name);
  });
  if (current && !names.includes(current)) {
    options.unshift(h("option", { value: current, disabled: true, selected: current === choice }, `${current} (not installed)`));
  }
  return options;
}

function modelPicker(view) {
  const { state } = view;
  if (state.modelsError) {
    return errorState(`Cannot list Ollama models: ${messageOf(state.modelsError)}`, () => view.loadModels());
  }
  if (!state.models) return loading("Loading installed models...");
  if (!state.models.length) return h("div", { class: "notice warn" }, "Ollama reports no installed models.");
  const current = state.status ? state.status.model : "";
  const choice = state.choice || current;
  const select = h("select", { id: "orc-model", disabled: state.saving }, modelOptions(state.models, current, choice));
  const save = h("button", { class: "btn primary", type: "button", disabled: state.saving || !choice || choice === current }, state.saving ? "Saving..." : "Save model");
  select.addEventListener("change", () => {
    state.choice = select.value;
    save.disabled = state.saving || select.value === current;
  });
  save.addEventListener("click", () => view.saveModel(select.value));
  return h("div", { class: "row" },
    h("label", { class: "field grow", htmlFor: "orc-model", style: { flex: "1 1 220px" } }, h("span", null, "Orchestrator model"), select),
    h("div", { class: "field" }, h("span", { "aria-hidden": "true" }, "\u00A0"), save));
}

function drawModel(view) {
  const { state, el } = view;
  if (state.statusError) {
    return mount(el.model, errorState(`Cannot load Orchestrator status: ${messageOf(state.statusError)}`, () => view.loadStatus()));
  }
  if (!state.status) return mount(el.model, loading("Loading Orchestrator status..."));
  const hp = state.status.health || {};
  return mount(
    el.model,
    h("p", { class: "small muted" }, "Selected model: ", h("strong", null, state.status.model || "none")),
    healthPills(hp),
    hp.error ? h("div", { class: "notice bad" }, h("strong", null, "Ollama error: "), hp.error) : null,
    modelPicker(view),
  );
}

function drawPolicy(view) {
  const { state, el } = view;
  if (state.statusError || !state.status) {
    delete el.policy.dataset.version;
    if (!state.statusError) return mount(el.policy, loading("Loading policy..."));
    return mount(el.policy, errorState("Policy unavailable until the status loads.", () => view.loadStatus()));
  }
  const version = state.status.policy_version || "";
  if (el.policy.dataset.version === version) return el.policy;
  el.policy.dataset.version = version;
  el.policyVersion.textContent = version ? `Version ${version}` : "Version unknown";
  return mount(
    el.policy,
    h("pre", { class: "log", "aria-label": "Policy text" }, state.status.policy || ""),
    h("details", null, h("summary", null, "Plan rules"), h("pre", { class: "log" }, state.status.plan_rules || "")),
  );
}

function card(id, title, sub, body, ...actions) {
  return h(
    "section",
    { class: "card", "aria-labelledby": id },
    h("div", { class: "card-head" }, h("div", null, h("h2", { id }, title), sub), actions.length ? h("div", { class: "row" }, actions) : null),
    body,
  );
}

function buildLayout(view) {
  const { el } = view;
  el.model = h("div", { class: "stack" });
  el.policy = h("div", { class: "stack" });
  el.policyVersion = h("span", { class: "sub" }, "");
  el.chat = h("div", { class: "stack" }, loading("Loading chat..."));
  el.cycle = h("button", { class: "btn primary", type: "button", onClick: () => view.runCycle() }, "Run cycle now");
  const refresh = h("button", { class: "btn small", type: "button", onClick: () => view.refreshModel() }, "Refresh");
  return [
    h("div", { class: "view-head" },
      h("div", null, h("h1", null, "Orchestrator"), h("p", null, "Local Ollama project manager. The model proposes; Conductor validates and executes.")),
      el.cycle),
    h("div", { class: "split" },
      el.chat,
      h("div", { class: "stack" },
        card("orc-model-title", "Model and health", null, el.model, refresh),
        card("orc-policy-title", "Policy", el.policyVersion, el.policy))),
    view.decisions.el,
  ];
}

function safeRun(fn) {
  if (typeof fn !== "function") return;
  try {
    const result = fn();
    if (result && typeof result.catch === "function") result.catch((err) => console.error("chat cleanup failed", err));
  } catch (err) {
    console.error("chat cleanup failed", err);
  }
}

async function mountChatPanel(view, attempt = 0) {
  mount(view.el.chat, loading("Loading chat..."));
  try {
    const mod = await import(attempt > 0 ? `./orchestrator-chat.js?retry=${attempt}` : "./orchestrator-chat.js");
    if (view.disposed) return;
    if (typeof mod.mountChat !== "function") throw new Error("orchestrator-chat.js does not export mountChat");
    mount(view.el.chat);
    const cleanup = await mod.mountChat(view.el.chat);
    if (view.disposed) safeRun(cleanup);
    else view.chatCleanup = cleanup;
  } catch (err) {
    if (view.disposed) return;
    console.error("chat panel failed", err);
    mount(view.el.chat, errorState(`Chat panel failed to load: ${messageOf(err)}`, () => mountChatPanel(view, attempt + 1)));
  }
}

function createView() {
  const view = {
    state: { status: null, statusError: null, models: null, modelsError: null, choice: "", saving: false },
    el: {},
    decisions: createDecisions(),
    timers: new Set(),
    offs: [],
    disposed: false,
    chatCleanup: null,
  };
  view.later = (fn, ms) => {
    const id = setTimeout(() => {
      view.timers.delete(id);
      if (!view.disposed) fn();
    }, ms);
    view.timers.add(id);
    return id;
  };
  view.redraw = () => {
    if (view.disposed) return;
    drawModel(view);
    drawPolicy(view);
  };
  return Object.assign(view, actions(view));
}

function actions(view) {
  const { state } = view;
  return {
    async loadStatus() {
      try {
        state.status = await get("/api/orchestrator/status");
        state.statusError = null;
      } catch (err) {
        state.statusError = err;
      }
      view.redraw();
    },
    async loadModels() {
      state.modelsError = null;
      try {
        const list = await get("/api/orchestrator/models");
        state.models = Array.isArray(list) ? list : [];
      } catch (err) {
        state.models = null;
        state.modelsError = err;
      }
      view.redraw();
    },
    refreshModel() {
      state.models = null;
      view.redraw();
      return Promise.all([view.loadStatus(), view.loadModels()]);
    },
    saveModel: (name) => saveModel(view, name),
    runCycle: () => runCycle(view),
  };
}

async function saveModel(view, name) {
  const { state } = view;
  if (!name || state.saving) return;
  state.saving = true;
  view.redraw();
  try {
    await patch("/api/settings", { orchestrator_model: name });
    state.choice = "";
    toast(`Orchestrator model set to ${name}. The next decision uses it.`, "good");
  } catch (err) {
    toast(`Could not save the model: ${messageOf(err)}`, "bad");
  } finally {
    state.saving = false;
  }
  await view.loadStatus();
}

async function runCycle(view) {
  const button = view.el.cycle;
  button.disabled = true;
  button.textContent = "Queuing cycle...";
  try {
    await post("/api/orchestrator/cycle");
    toast("Cycle queued: watchdog, mission planner, dispatcher and mission monitor run now.", "good");
    view.later(() => view.decisions.load(), AFTER_CYCLE_MS);
  } catch (err) {
    toast(`Could not start a cycle: ${messageOf(err)}`, "bad");
  } finally {
    button.disabled = false;
    button.textContent = "Run cycle now";
  }
}

function wireLive(view) {
  let pending = null;
  const refresh = () => {
    if (pending) return;
    pending = view.later(() => {
      pending = null;
      view.loadStatus();
      view.decisions.load();
    }, EVENT_DEBOUNCE_MS);
  };
  view.offs.push(onKind(REFRESH_KINDS, refresh, { sources: ["event"], scoped: true }));
  view.offs.push(subscribe("project", () => view.decisions.load()));
}

export async function render(root) {
  const view = createView();
  mount(root, buildLayout(view));
  view.redraw();
  wireLive(view);
  view.loadStatus();
  view.loadModels();
  view.decisions.load();
  mountChatPanel(view);
  return () => {
    view.disposed = true;
    view.offs.splice(0).forEach((off) => off());
    view.timers.forEach((id) => clearTimeout(id));
    view.timers.clear();
    const cleanup = view.chatCleanup;
    view.chatCleanup = null;
    safeRun(cleanup);
  };
}

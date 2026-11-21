// Orchestrator chat panel and mission submit form, mounted by views/orchestrator.js.
// Chat text is rendered through text nodes only; .chat-msg keeps white-space: pre-wrap.
// Requirements 27.1, 27.2, 27.10, 47.1.
import { get as apiGet, post } from "../core/api.js";
import { get as storeGet, subscribe } from "../core/store.js";
import { absTime, duration, elapsed } from "../core/format.js";
import { navigate } from "../core/router.js";
import { h, mount, append } from "../ui/dom.js";
import { emptyState, errorState, loading } from "../ui/states.js";
import { toast } from "../ui/toast.js";

const GOAL_MIN = 10;
const GOAL_MAX = 4000;
const MESSAGE_MAX = 8000;

function projectName(id) {
  if (!id) return "All projects";
  const found = (storeGet("projects") || []).find((p) => p && String(p.id) === String(id));
  return found ? found.name || found.id : id;
}

function messageNode(role, content, meta = "") {
  const who = role === "user" ? "You" : role === "error" ? "Request failed" : "Orchestrator";
  const cls = role === "user" ? "user" : role === "error" ? "error" : "assistant";
  return h(
    "div",
    { class: ["chat-msg", cls], role: role === "error" ? "alert" : null },
    h("span", { class: "who" }, meta ? `${who} - ${meta}` : who),
    String(content ?? ""),
  );
}

function scrollToEnd(log) {
  log.scrollTop = log.scrollHeight;
}

function errorText(err) {
  if (!err) return "Unknown error.";
  const msg = err.message || String(err);
  return err.status ? `${msg} (HTTP ${err.status})` : msg;
}

// ---------- chat ----------

function chatElements() {
  const log = h("div", { class: "chat-log", "aria-live": "polite", "aria-label": "Chat history" });
  const input = h("textarea", {
    id: "chat-input",
    maxlength: MESSAGE_MAX,
    placeholder: "Ask the Orchestrator about the selected project. Ctrl+Enter sends.",
    "aria-label": "Message to the Orchestrator",
  });
  const send = h("button", { class: "btn primary", type: "submit" }, "Send");
  const form = h("form", { class: "chat-form" }, input, send);
  const scope = h("span", { class: "sub" });
  return { log, input, send, form, scope };
}

function renderHistory(ui, rows) {
  if (!rows.length) {
    mount(ui.log, emptyState("No chat messages yet for this context.",
      "Type a question below. Replies come from the local Ollama model and can take several minutes."));
    return;
  }
  mount(ui.log, rows.map((r) => messageNode(r.role, r.content, absTime(r.created_at))));
  scrollToEnd(ui.log);
}

async function loadHistory(ui, ctx) {
  const project = storeGet("project") || "";
  const token = ++ctx.loadToken;
  ui.scope.textContent = `Context: ${projectName(project)}`;
  mount(ui.log, loading("Loading chat history..."));
  try {
    const rows = await apiGet("/api/orchestrator/chat", { project_id: project });
    if (ctx.disposed || token !== ctx.loadToken) return;
    renderHistory(ui, Array.isArray(rows) ? rows : []);
  } catch (err) {
    if (ctx.disposed || token !== ctx.loadToken) return;
    mount(ui.log, errorState(`Could not load chat history: ${errorText(err)}`, () => loadHistory(ui, ctx)));
  }
}

function startPending(ui) {
  const started = Date.now();
  const label = h("span", null, "Orchestrator is thinking... 0s");
  const node = h("div", { class: "chat-pending", role: "status" },
    h("span", { class: "dot pulse", "aria-hidden": "true" }), label);
  append(ui.log, node);
  scrollToEnd(ui.log);
  const timer = setInterval(() => {
    label.textContent = `Orchestrator is thinking... ${elapsed(started)} (local model, can take minutes)`;
  }, 1000);
  return () => {
    clearInterval(timer);
    node.remove();
  };
}

function setBusy(ui, busy) {
  ui.send.disabled = busy;
  ui.send.textContent = busy ? "Waiting..." : "Send";
}

function dropEmptyState(log) {
  const placeholder = log.querySelector(".empty, .loading, .error-state");
  if (placeholder) placeholder.remove();
}

// POST has no client timeout: fetch waits until the API answers (inference can take minutes).
async function sendMessage(ui, ctx) {
  const message = ui.input.value.trim();
  if (!message || ctx.sending) return;
  const project = storeGet("project") || "";
  ctx.sending = true;
  setBusy(ui, true);
  dropEmptyState(ui.log);
  append(ui.log, messageNode("user", message, "just now"));
  ui.input.value = "";
  const stop = startPending(ui);
  try {
    const res = await post("/api/orchestrator/chat", { message, project_id: project || null });
    if (ctx.disposed) return;
    if (project === (storeGet("project") || "")) {
      const meta = [res.model, res.latency_ms ? duration(res.latency_ms) : ""].filter(Boolean).join(", ");
      append(ui.log, messageNode("assistant", res.reply, meta));
    }
  } catch (err) {
    if (ctx.disposed) return;
    append(ui.log, messageNode("error", errorText(err)));
    toast(`Chat failed: ${errorText(err)}`, "error");
  } finally {
    stop();
    ctx.sending = false;
    if (!ctx.disposed) {
      setBusy(ui, false);
      if (project !== (storeGet("project") || "")) loadHistory(ui, ctx);
      else scrollToEnd(ui.log);
    }
  }
}

function chatCard(ctx) {
  const ui = chatElements();
  ui.form.addEventListener("submit", (ev) => {
    ev.preventDefault();
    sendMessage(ui, ctx);
  });
  ui.input.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" && (ev.ctrlKey || ev.metaKey)) {
      ev.preventDefault();
      sendMessage(ui, ctx);
    }
  });
  const card = h("section", { class: "card", "aria-labelledby": "chat-title" },
    h("div", { class: "card-head" }, h("h2", { id: "chat-title" }, "Chat with the Orchestrator"), ui.scope),
    h("div", { class: "chat" }, ui.log, ui.form));
  return { card, ui };
}

// ---------- mission form ----------

function missionElements() {
  const select = h("select", { id: "mission-project", required: true });
  const goal = h("textarea", {
    id: "mission-goal",
    maxlength: GOAL_MAX,
    placeholder: "Describe the goal. The Orchestrator plans it into tasks for the team leads.",
  });
  const counter = h("small", { "aria-live": "polite" });
  const autostart = h("input", { id: "mission-autostart", type: "checkbox", checked: true });
  const submit = h("button", { class: "btn primary", type: "submit" }, "Submit mission");
  const error = h("div", { role: "alert" });
  return { select, goal, counter, autostart, submit, error, busy: false };
}

function fillProjects(m) {
  const projects = storeGet("projects") || [];
  const wanted = m.select.value || storeGet("project") || "";
  const options = projects.map((p) => h("option", { value: String(p.id) }, p.name || p.id));
  mount(m.select, h("option", { value: "" }, projects.length ? "Choose a project" : "No projects registered"), options);
  if (projects.some((p) => String(p.id) === wanted)) m.select.value = wanted;
}

function validateMission(m) {
  const len = m.goal.value.trim().length;
  m.counter.textContent = `${len} / ${GOAL_MAX} characters (minimum ${GOAL_MIN})`;
  const ok = Boolean(m.select.value) && len >= GOAL_MIN && len <= GOAL_MAX;
  m.submit.disabled = m.busy || !ok;
  return ok;
}

async function submitMission(m, ctx) {
  if (m.busy || !validateMission(m)) return;
  m.busy = true;
  m.submit.textContent = "Submitting...";
  mount(m.error);
  validateMission(m);
  const body = { project_id: m.select.value, goal: m.goal.value.trim(), autostart: m.autostart.checked };
  try {
    const mission = await post("/api/missions", body);
    if (ctx.disposed) return;
    toast("Mission submitted. Planning runs in the background (about 3 to 4 minutes).", "good");
    navigate(`/missions/${encodeURIComponent(mission.id)}`);
  } catch (err) {
    if (ctx.disposed) return;
    mount(m.error, errorState(`Mission was not submitted: ${errorText(err)}`));
  } finally {
    m.busy = false;
    if (!ctx.disposed) {
      m.submit.textContent = "Submit mission";
      validateMission(m);
    }
  }
}

function missionFields(m) {
  return [
    h("label", { class: "field", htmlFor: "mission-project" }, h("span", null, "Project"), m.select),
    h("label", { class: "field", htmlFor: "mission-goal" }, h("span", null, "Goal"), m.goal, m.counter),
    h("div", { class: "field" },
      h("label", { class: "row", htmlFor: "mission-autostart" }, m.autostart, "Start automatically"),
      h("small", null, "Autostart turns Autonomous_Mode ON for the selected project, so the plan's tasks "
        + "are dispatched without manual approval.")),
    h("small", { class: "muted" }, "Planning takes about 3.5 minutes on this machine. "
      + "The mission view shows the planning status while you wait."),
    m.error,
    h("div", { class: "row end" }, m.submit),
  ];
}

function missionCard(ctx) {
  const m = missionElements();
  fillProjects(m);
  validateMission(m);
  const form = h("form", { class: "form", "aria-labelledby": "mission-title" }, missionFields(m));
  form.addEventListener("submit", (ev) => {
    ev.preventDefault();
    submitMission(m, ctx);
  });
  form.addEventListener("input", () => validateMission(m));
  form.addEventListener("change", () => validateMission(m));
  const card = h("section", { class: "card" },
    h("div", { class: "card-head" }, h("h2", { id: "mission-title" }, "Submit a mission"),
      h("span", { class: "sub" }, "The Orchestrator plans the goal into tasks")),
    form);
  return { card, m };
}

// Mounts the chat panel and mission form into container. Returns a cleanup function.
export function mountChat(container) {
  const ctx = { disposed: false, sending: false, loadToken: 0 };
  const chat = chatCard(ctx);
  const mission = missionCard(ctx);
  mount(container, h("div", { class: "grid" }, chat.card, mission.card));
  loadHistory(chat.ui, ctx);
  const offs = [
    subscribe("project", () => {
      if (!ctx.sending) loadHistory(chat.ui, ctx);
      else chat.ui.scope.textContent = `Context: ${projectName(storeGet("project"))}`;
    }),
    subscribe("projects", () => {
      fillProjects(mission.m);
      validateMission(mission.m);
      chat.ui.scope.textContent = `Context: ${projectName(storeGet("project"))}`;
    }),
  ];
  return () => {
    ctx.disposed = true;
    offs.forEach((off) => off());
  };
}

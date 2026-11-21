// Agents view dialogs: send a prompt to an agent and show its bootstrap prompt with a Copy button.
import { post } from "../core/api.js";
import { get as storeGet } from "../core/store.js";
import { h, mount } from "../ui/dom.js";
import { modal } from "../ui/modal.js";
import { toast } from "../ui/toast.js";
import { errorState, loading } from "../ui/states.js";

const MAX_PROMPT = 20000;

function agentName(agent) {
  return agent.display_name || agent.id;
}

async function submitPrompt(agent, area, button, close) {
  const body = area.value.trim();
  if (!body) {
    area.focus();
    return;
  }
  button.disabled = true;
  try {
    await post("/api/messages", {
      recipient: agent.id,
      body,
      sender: "operator",
      project_id: storeGet("project") || null,
    });
    toast(`Prompt sent to ${agentName(agent)}.`, "good");
    close(true);
  } catch (err) {
    button.disabled = false;
    toast(`Could not send the prompt: ${err.message}`, "bad");
  }
}

// Opens a dialog with a multi-line prompt. POST /api/messages with the Operator as sender.
export function openSendPrompt(agent) {
  return modal((close) => {
    const area = h("textarea", {
      name: "body",
      required: true,
      maxlength: String(MAX_PROMPT),
      rows: "8",
      "data-autofocus": true,
      placeholder: "What should this agent do?",
    });
    const send = h("button", { class: "btn primary", type: "submit" }, "Send");
    const onSubmit = (event) => {
      event.preventDefault();
      submitPrompt(agent, area, send, close);
    };
    return h("form", { class: "stack", onSubmit },
      h("h2", null, `Send prompt to ${agentName(agent)}`),
      h("label", { class: "field" },
        h("span", null, "Prompt"),
        area,
        h("small", null, "Delivered to the agent's inbox as a message from the operator."),
      ),
      h("div", { class: "row end" },
        h("button", { class: "btn ghost", type: "button", onClick: () => close(false) }, "Cancel"),
        send,
      ),
    );
  }, { label: `Send prompt to ${agentName(agent)}` });
}

// Fetches the static bootstrap prompt file. Not an API call, so no token header.
async function fetchBootstrap(agentId) {
  const path = `/bootstrap/${encodeURIComponent(agentId)}.md`;
  let response;
  try {
    response = await fetch(path, { credentials: "same-origin", cache: "no-cache" });
  } catch (err) {
    throw new Error(`Cannot load ${path}: ${err && err.message ? err.message : "network error"}`);
  }
  if (response.status === 404) throw new Error(`No bootstrap prompt file exists at ${path}.`);
  if (!response.ok) throw new Error(`Cannot load ${path} (HTTP ${response.status}).`);
  return response.text();
}

function selectAll(area) {
  area.focus();
  area.select();
  area.setSelectionRange(0, area.value.length);
}

async function copyText(area) {
  const value = area.value;
  if (navigator.clipboard && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(value);
      toast("Bootstrap prompt copied.", "good");
      return;
    } catch {
      // Fall back to selecting the text below.
    }
  }
  selectAll(area);
  let copied = false;
  try {
    copied = document.execCommand("copy");
  } catch {
    copied = false;
  }
  if (copied) toast("Bootstrap prompt copied.", "good");
  else toast("The text is selected. Press Ctrl+C to copy it.", "warn");
}

function bootstrapBody(text) {
  const area = h("textarea", {
    class: "mono",
    readonly: true,
    rows: "16",
    spellcheck: "false",
    "aria-label": "Bootstrap prompt",
    value: text,
  });
  area.addEventListener("focus", () => area.select());
  const copy = h("button", { class: "btn primary", type: "button", onClick: () => copyText(area) }, "Copy");
  return { area, copy };
}

function fillBootstrap(slot, actions, agent, retry) {
  mount(slot, loading("Loading bootstrap prompt..."));
  fetchBootstrap(agent.id).then(
    (text) => {
      if (!slot.isConnected) return;
      const { area, copy } = bootstrapBody(text);
      mount(slot, area);
      actions.prepend(copy);
      copy.focus();
    },
    (err) => {
      if (slot.isConnected) mount(slot, errorState(err, retry));
    },
  );
}

// Shows /bootstrap/<id>.md in a dialog. Paste it into the agent's IDE chat to start its loop.
export function openBootstrap(agent) {
  return modal((close) => {
    const slot = h("div", { class: "stack" });
    const actions = h("div", { class: "row end" },
      h("button", { class: "btn ghost", type: "button", onClick: () => close() }, "Close"),
    );
    const retry = () => fillBootstrap(slot, actions, agent, retry);
    queueMicrotask(retry);
    return h("div", { class: "stack" },
      h("h2", null, `Bootstrap prompt for ${agentName(agent)}`),
      h("p", { class: "muted" },
        "Paste this into a new chat in the agent's IDE panel. The agent registers, then waits for work with wait_for_work."),
      slot,
      actions,
    );
  }, { label: `Bootstrap prompt for ${agentName(agent)}` });
}

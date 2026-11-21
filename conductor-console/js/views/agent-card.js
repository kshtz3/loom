// One agent card for the Agents view: identity, runtime note, state, concurrency, times and controls.
import { patch, del } from "../core/api.js";
import { relTime, absTime, agentState } from "../core/format.js";
import { h } from "../ui/dom.js";
import { confirmAction } from "../ui/modal.js";
import { toast } from "../ui/toast.js";
import { openSendPrompt, openBootstrap } from "./agent-dialogs.js";

const MIN_CONCURRENCY = 1;
const MAX_CONCURRENCY = 16;

const RUNTIME = {
  cline_cli: {
    label: "Headless CLI",
    note: "The host runner starts headless Cline processes for this agent when tasks are dispatched, "
      + "up to its concurrency limit. No IDE session is needed.",
  },
  ide_panel: {
    label: "Loop prompt (no automatic wake-up)",
    note: "This agent gets work only while its IDE chat runs the bootstrap loop (wait_for_work). "
      + "Paste the bootstrap prompt to start it. It runs one task at a time.",
  },
};

export function runtimeInfo(runtime) {
  return RUNTIME[runtime] || { label: String(runtime || "Unknown runtime"), note: "" };
}

function nameOf(agent) {
  return agent.display_name || agent.id;
}

// Time label kept fresh by the view's tick through data-ts.
export function timeLabel(value) {
  return h("span", { dataset: { ts: value || "" }, title: absTime(value) || "never" }, relTime(value));
}

function metaRow(label, ...value) {
  return [h("dt", null, label), h("dd", null, ...value)];
}

function stateCell(agent) {
  const st = agentState(agent.state);
  return [
    h("span", { class: ["badge", st.cls] }, st.label),
    agent.state_reason ? h("span", { class: "muted small" }, ` ${agent.state_reason}`) : null,
  ];
}

function metaList(agent) {
  const info = runtimeInfo(agent.runtime);
  return h("dl", { class: "kv entity-meta" },
    metaRow("Runtime", info.label),
    metaRow("IDE", agent.ide || h("span", { class: "muted" }, "none")),
    metaRow("Model", agent.model ? h("span", { class: "mono" }, agent.model) : h("span", { class: "muted" }, "not reported")),
    metaRow("State", ...stateCell(agent)),
    metaRow("Active", `${Number(agent.active) || 0} / ${agent.max_concurrency}`),
    metaRow("Accepting work", agent.accepting_work ? "Yes" : "No"),
    metaRow("Last heartbeat", timeLabel(agent.last_heartbeat)),
    metaRow("Last activity", timeLabel(agent.last_activity)),
  );
}

function head(agent) {
  const st = agentState(agent.state);
  return h("div", { class: "entity-head" },
    h("div", null,
      h("h3", { class: "entity-name" }, nameOf(agent)),
      h("div", { class: "entity-id" }, agent.id),
    ),
    h("span", { class: ["badge", st.cls] }, st.label),
  );
}

async function patchAgent(agent, body, ctx) {
  const updated = await patch(`/api/agents/${encodeURIComponent(agent.id)}`, body);
  if (updated && updated.id) ctx.onUpdated(updated);
  return updated;
}

function acceptingSwitch(agent, ctx) {
  const input = h("input", {
    type: "checkbox",
    checked: Boolean(agent.accepting_work),
    "aria-label": `Accepting work for ${nameOf(agent)}`,
  });
  input.addEventListener("change", async () => {
    const wanted = input.checked;
    input.disabled = true;
    try {
      await patchAgent(agent, { accepting_work: wanted }, ctx);
      toast(`${nameOf(agent)} ${wanted ? "now accepts" : "no longer accepts"} new work.`, "good");
    } catch (err) {
      input.checked = !wanted;
      toast(`Could not change accepting work: ${err.message}`, "bad");
    } finally {
      input.disabled = false;
    }
  });
  return h("label", { class: "row small" }, h("span", { class: "switch" }, input, h("span")), "Accepting work");
}

function readConcurrency(input) {
  const value = Number(input.value);
  if (!Number.isInteger(value) || value < MIN_CONCURRENCY || value > MAX_CONCURRENCY) return null;
  return value;
}

function concurrencyInput(agent, ctx) {
  const input = h("input", {
    type: "number",
    min: String(MIN_CONCURRENCY),
    max: String(MAX_CONCURRENCY),
    step: "1",
    value: String(agent.max_concurrency),
    "aria-label": `Max concurrency for ${nameOf(agent)}`,
  });
  input.addEventListener("change", async () => {
    const value = readConcurrency(input);
    if (value === null) {
      toast(`Concurrency must be a whole number from ${MIN_CONCURRENCY} to ${MAX_CONCURRENCY}.`, "warn");
      input.value = String(agent.max_concurrency);
      return;
    }
    if (value === agent.max_concurrency) return;
    input.disabled = true;
    try {
      await patchAgent(agent, { max_concurrency: value }, ctx);
      toast(`${nameOf(agent)} max concurrency set to ${value}.`, "good");
    } catch (err) {
      input.value = String(agent.max_concurrency);
      toast(`Could not change concurrency: ${err.message}`, "bad");
    } finally {
      input.disabled = false;
    }
  });
  return h("label", { class: "row small" }, "Concurrency", input);
}

async function removeAgent(agent, button, ctx) {
  const ok = await confirmAction({
    title: "Remove agent",
    target: `${nameOf(agent)} (${agent.id})`,
    verb: "Remove",
    detail: "The agent record is deleted. Its leased tasks return to ready and its queued messages are dead-lettered.",
  });
  if (!ok) return;
  button.disabled = true;
  try {
    await del(`/api/agents/${encodeURIComponent(agent.id)}`);
    toast(`${nameOf(agent)} removed.`, "good");
    ctx.onRemoved(agent.id);
  } catch (err) {
    button.disabled = false;
    toast(`Could not remove ${nameOf(agent)}: ${err.message}`, "bad");
  }
}

function actions(agent, ctx) {
  const remove = h("button", { class: "btn small danger-outline", type: "button" }, "Remove");
  remove.addEventListener("click", () => removeAgent(agent, remove, ctx));
  return h("div", { class: "entity-actions" },
    acceptingSwitch(agent, ctx),
    concurrencyInput(agent, ctx),
    h("span", { class: "spacer" }),
    h("button", { class: "btn small", type: "button", onClick: () => openSendPrompt(agent) }, "Send prompt"),
    agent.runtime === "ide_panel"
      ? h("button", { class: "btn small", type: "button", onClick: () => openBootstrap(agent) }, "Bootstrap prompt")
      : null,
    remove,
  );
}

// ctx: {onUpdated(agentJson), onRemoved(agentId)}
export function agentCard(agent, ctx) {
  const info = runtimeInfo(agent.runtime);
  return h("article", { class: "card agent-card", dataset: { agentId: agent.id } },
    head(agent),
    info.note ? h("p", { class: "runtime-note" }, h("strong", null, `${info.label}. `), info.note) : null,
    metaList(agent),
    actions(agent, ctx),
  );
}

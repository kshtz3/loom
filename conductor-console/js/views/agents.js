// Agents view: worker capacity card and one card per registered agent with its controls.
// The list is always the server list (store "agents"); removed agents are dropped at once on
// agent.removed and never drawn again unless the server lists them again.
import {
  get as storeGet, set as storeSet, subscribe, onKind, currentProject, loadSnapshot,
} from "../core/store.js";
import { relTime } from "../core/format.js";
import { h, mount } from "../ui/dom.js";
import { emptyState, errorState, loading } from "../ui/states.js";
import { agentCard } from "./agent-card.js";

const TICK_MS = 30000;
const SIGNAL_DEBOUNCE_MS = 500;

function stat(label, value) {
  return h("div", { class: "stat" },
    h("span", { class: "label" }, label),
    h("span", { class: "value" }, value === undefined || value === null ? "-" : String(value)),
  );
}

function factorItem(name, value, limiting) {
  return h("div", { class: ["factor", limiting ? "limiting" : ""] },
    h("div", { class: "row" },
      h("span", { class: "muted small spacer" }, name),
      limiting ? h("span", { class: "badge b-warn" }, "Limiting") : null,
    ),
    h("strong", null, String(value)),
  );
}

function capacityBody(cap) {
  const factors = cap.factors && typeof cap.factors === "object" ? Object.entries(cap.factors) : [];
  return [
    h("div", { class: "stats" },
      stat("Headless capacity", cap.headless_capacity),
      stat("Headless in use", cap.headless_in_use),
      stat("Headless free", cap.headless_free),
      stat("IDE capacity", cap.ide_capacity),
      stat("Total capacity", cap.total_capacity),
    ),
    h("h3", { class: "group-title" }, "Headless limits"),
    factors.length
      ? h("div", { class: "factors" }, factors.map(([name, value]) => factorItem(name, value, name === cap.limiting_factor)))
      : emptyState("No capacity factors reported."),
    h("p", { class: "muted small" },
      "Headless capacity is the smallest of these limits. Limiting factor: ",
      h("strong", null, cap.limiting_factor || "unknown"),
      ". IDE capacity adds the concurrency of accepting IDE panel agents whose heartbeat is fresh."),
  ];
}

function drawCapacity(slot) {
  const status = storeGet("status");
  const cap = status && status.capacity;
  let body;
  if (cap) body = capacityBody(cap);
  else if (status) body = emptyState("The status payload has no capacity data.");
  else if (storeGet("snapshotError")) body = errorState(storeGet("snapshotError"), () => loadSnapshot());
  else body = loading("Loading capacity...");
  mount(slot,
    h("div", { class: "card-head" },
      h("h2", null, "Worker capacity"),
      cap ? h("span", { class: "sub" }, `Total ${cap.total_capacity}`) : null),
    body,
  );
}

function projectFilter(view) {
  const project = view.onlyAuthorized ? currentProject() : null;
  if (!project) return null;
  return new Set((project.agent_ids || []).map(String));
}

function visibleAgents(view) {
  const all = (storeGet("agents") || []).filter((a) => a && a.id && !view.removed.has(String(a.id)));
  const allowed = projectFilter(view);
  return { all, shown: allowed ? all.filter((a) => allowed.has(String(a.id))) : all };
}

function drawFilter(view, slot, counts) {
  const project = currentProject();
  if (!project) {
    mount(slot, h("span", { class: "muted small" }, `${counts.shown} agents`));
    return;
  }
  const box = h("input", { type: "checkbox", checked: view.onlyAuthorized });
  box.addEventListener("change", () => {
    view.onlyAuthorized = box.checked;
    view.redraw();
  });
  mount(slot,
    h("label", { class: "row small" }, box, `Only agents authorized for ${project.name || project.id}`),
    h("span", { class: "muted small" }, `Showing ${counts.shown} of ${counts.all} agents`),
  );
}

function editingInside(node) {
  const active = document.activeElement;
  return Boolean(active && node.contains(active) && active.tagName === "INPUT" && active.type === "number");
}

function cardFor(view, agent) {
  const sig = JSON.stringify(agent);
  const known = view.cards.get(agent.id);
  if (known && (known.sig === sig || editingInside(known.node))) return known.node;
  const node = agentCard(agent, view.ctx);
  view.cards.set(agent.id, { node, sig });
  return node;
}

function emptyAgents(view, all) {
  if (!all.length && storeGet("snapshotError").includes("agents:")) {
    return errorState(storeGet("snapshotError"), () => loadSnapshot());
  }
  if (!all.length) {
    return emptyState("No agents are registered.",
      "IDE agents register when their bootstrap prompt runs; headless agents come from the seed or POST /api/agents.");
  }
  return emptyState("No agents are authorized for this project.",
    "Authorize agents on the Projects view, or clear the filter above.");
}

function drawCards(view) {
  const { all, shown } = visibleAgents(view);
  drawFilter(view, view.el.filter, { all: all.length, shown: shown.length });
  const ids = new Set(shown.map((a) => a.id));
  for (const id of [...view.cards.keys()]) if (!ids.has(id)) view.cards.delete(id);
  if (!shown.length) {
    view.cards.clear();
    mount(view.el.grid, emptyAgents(view, all));
    return;
  }
  const focus = focusedControl(view.el.grid);
  const nodes = shown.map((a) => cardFor(view, a));
  for (const child of [...view.el.grid.children]) if (!nodes.includes(child)) child.remove();
  nodes.forEach((node) => view.el.grid.appendChild(node));
  restoreControl(view.el.grid, focus);
}

// Keeps keyboard focus on the same control when a card is rebuilt after an update.
function focusedControl(grid) {
  const active = document.activeElement;
  if (!active || !grid.contains(active)) return null;
  const card = active.closest("[data-agent-id]");
  const label = active.getAttribute("aria-label");
  return card && label ? { id: card.dataset.agentId, label, node: active } : null;
}

function restoreControl(grid, focus) {
  if (!focus || focus.node.isConnected) return;
  for (const card of grid.querySelectorAll("[data-agent-id]")) {
    if (card.dataset.agentId !== focus.id) continue;
    const match = [...card.querySelectorAll("[aria-label]")].find((el) => el.getAttribute("aria-label") === focus.label);
    if (match) match.focus();
  }
}

function dropAgent(view, agentId) {
  const id = String(agentId || "");
  if (!id) return;
  view.removed.add(id);
  const node = view.cards.get(id);
  if (node) node.node.remove();
  view.cards.delete(id);
  const agents = storeGet("agents") || [];
  if (agents.some((a) => a && String(a.id) === id)) {
    localSet(view, agents.filter((a) => String(a.id) !== id));
  }
  view.redraw();
}

// Store writes made by this view; they never count as a server list in onAgentsList.
function localSet(view, agents) {
  view.localWrite = true;
  try {
    storeSet("agents", agents);
  } finally {
    view.localWrite = false;
  }
}

function replaceAgent(view, updated) {
  const agents = storeGet("agents") || [];
  localSet(view, agents.map((a) => (a && a.id === updated.id ? { ...a, ...updated } : a)));
}

// Forget a removal once a server list no longer has it, so a later re-registration shows up.
// A snapshot that started before the delete may still list the agent; it stays hidden.
function onAgentsList(view, agents) {
  if (!view.localWrite) {
    const listed = new Set((agents || []).map((a) => String(a && a.id)));
    for (const id of [...view.removed]) if (!listed.has(id)) view.removed.delete(id);
  }
  view.redraw();
}

function tickTimes(root) {
  for (const el of root.querySelectorAll("[data-ts]")) el.textContent = relTime(el.dataset.ts || null);
}

function layout(view, root) {
  view.el.capacity = h("section", { class: "card", "aria-label": "Worker capacity" });
  view.el.filter = h("div", { class: "row" });
  view.el.grid = h("div", { class: "card-grid" }, loading("Loading agents..."));
  const refresh = h("button", { class: "btn small", type: "button", onClick: () => loadSnapshot() }, "Refresh");
  mount(root, h("div", { class: "stack" },
    h("div", { class: "view-head" },
      h("div", null,
        h("h1", null, "Agents"),
        h("p", null, "Team leads, how each one gets work, and how many runs can happen at once.")),
      refresh),
    view.el.capacity,
    h("section", { class: "stack", "aria-label": "Agents" }, view.el.filter, view.el.grid),
  ));
}

function wire(view, root) {
  let debounce = null;
  const refreshSoon = () => {
    clearTimeout(debounce);
    debounce = setTimeout(() => loadSnapshot(), SIGNAL_DEBOUNCE_MS);
  };
  const offs = [
    subscribe("status", () => drawCapacity(view.el.capacity)),
    subscribe("snapshotError", () => drawCapacity(view.el.capacity)),
    subscribe("agents", (agents) => onAgentsList(view, agents)),
    subscribe("project", () => view.redraw()),
    subscribe("projects", () => view.redraw()),
    onKind("agent.removed", (p) => dropAgent(view, p && p.data && p.data.agent_id), { sources: ["event"] }),
    onKind("agent.state", refreshSoon, { sources: ["signal"] }),
  ];
  const tick = setInterval(() => tickTimes(root), TICK_MS);
  return () => {
    offs.forEach((off) => off());
    clearInterval(tick);
    clearTimeout(debounce);
    view.cards.clear();
  };
}

export async function render(root) {
  const view = { removed: new Set(), cards: new Map(), onlyAuthorized: true, localWrite: false, el: {} };
  view.redraw = () => drawCards(view);
  view.ctx = {
    onUpdated: (agent) => replaceAgent(view, agent),
    onRemoved: (id) => dropAgent(view, id),
  };
  layout(view, root);
  drawCapacity(view.el.capacity);
  const cleanup = wire(view, root);
  const hasData = storeGet("status") !== null || (storeGet("agents") || []).length > 0;
  if (hasData) view.redraw();
  await loadSnapshot();
  view.redraw();
  drawCapacity(view.el.capacity);
  return cleanup;
}

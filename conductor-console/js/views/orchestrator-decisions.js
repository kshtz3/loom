// Decision records card for the Orchestrator view: GET /api/orchestrator/decisions scoped to the
// global project context, with a kind filter and the accepted items, rejected reasons and error.
import { get } from "../core/api.js";
import { get as storeGet } from "../core/store.js";
import { relTime, absTime, duration, humanize } from "../core/format.js";
import { h, mount } from "../ui/dom.js";
import { emptyState, errorState, loading } from "../ui/states.js";

const LIMIT = 50;

function itemText(value) {
  if (value === null || value === undefined) return "";
  if (typeof value === "string") return value;
  if (typeof value === "object") return value.title || value.reason || value.message || JSON.stringify(value);
  return String(value);
}

function projectName(id) {
  if (!id) return "No project";
  const found = (storeGet("projects") || []).find((p) => p && String(p.id) === String(id));
  return found ? found.name || found.id : id;
}

function scopeLabel() {
  const id = storeGet("project");
  return id ? `Project: ${projectName(id)}` : "All projects";
}

// Outcome badge: the label carries the state, color is a second signal.
function outcome(d) {
  const accepted = (d.accepted || []).length;
  const rejected = (d.rejected || []).length;
  if (d.error) return { label: "Error", cls: "b-bad" };
  if (rejected && accepted) return { label: "Partly rejected", cls: "b-warn" };
  if (rejected) return { label: "Rejected", cls: "b-bad" };
  if (accepted) return { label: "Accepted", cls: "b-good" };
  return { label: "No actions", cls: "b-muted" };
}

function listBlock(title, values, extraClass) {
  const list = (values || []).map(itemText).filter(Boolean);
  if (!list.length) return null;
  return h(
    "div",
    { class: ["round", extraClass] },
    h("div", { class: "small muted" }, `${title} (${list.length})`),
    h("ul", { class: "bullets" }, list.map((t) => h("li", null, t))),
  );
}

function metaLine(d) {
  const parts = [projectName(d.project_id)];
  if (d.model) parts.push(d.model);
  if (d.latency_ms) parts.push(`inference ${duration(d.latency_ms)}`);
  return h(
    "div",
    { class: "meta" },
    parts.join(" | "),
    " | ",
    h("time", { datetime: d.created_at || "", title: absTime(d.created_at) }, relTime(d.created_at)),
  );
}

function decisionItem(d) {
  const state = outcome(d);
  return h(
    "li",
    { class: "item" },
    h(
      "div",
      { class: "grow stack", style: { gap: "8px" } },
      h(
        "div",
        { class: "row" },
        h("span", { class: "badge b-violet" }, humanize(d.kind)),
        h("span", { class: ["badge", state.cls] }, state.label),
        h("span", { class: "title" }, d.summary || "No summary"),
      ),
      metaLine(d),
      listBlock("Accepted", d.accepted, ""),
      listBlock("Rejected", d.rejected, "rejected"),
      d.error ? h("div", { class: "notice bad" }, h("strong", null, "Error: "), d.error) : null,
    ),
  );
}

function kindOptions(items, selected) {
  const kinds = [...new Set(items.map((d) => d.kind).filter(Boolean))].sort();
  if (selected && !kinds.includes(selected)) kinds.push(selected);
  return [h("option", { value: "" }, "All kinds"), ...kinds.map((k) => h("option", { value: k, selected: k === selected }, humanize(k)))];
}

function drawBody(ui, state, retry) {
  ui.sub.textContent = scopeLabel();
  if (state.error) return mount(ui.body, errorState(state.error, retry));
  if (!state.items) return mount(ui.body, loading("Loading decisions..."));
  mount(ui.kindSelect, kindOptions(state.items, state.kind));
  const shown = state.items.filter((d) => !state.kind || d.kind === state.kind);
  if (!shown.length) {
    return mount(ui.body, emptyState("No decision records for this filter.",
      "Submit a mission or run a cycle; plans and replans are recorded here."));
  }
  const listStyle = { margin: "0", padding: "0", listStyle: "none" };
  return mount(ui.body, h("ul", { class: "list", style: listStyle }, shown.map(decisionItem)));
}

function buildCard() {
  const ui = {
    sub: h("span", { class: "sub" }, scopeLabel()),
    kindSelect: h("select", { "aria-label": "Filter decisions by kind" }),
    body: h("div", null, loading("Loading decisions...")),
  };
  ui.el = h(
    "section",
    { class: "card", "aria-labelledby": "orc-decisions-title" },
    h("div", { class: "card-head" },
      h("div", null, h("h2", { id: "orc-decisions-title" }, "Decision records"), ui.sub),
      h("label", { class: "field" }, h("span", null, "Kind"), ui.kindSelect)),
    ui.body,
  );
  return ui;
}

// Returns {el, load}. load() refetches for the current project context; stale responses are dropped.
export function createDecisions() {
  const state = { items: null, error: null, kind: "", seq: 0 };
  const ui = buildCard();
  const draw = () => drawBody(ui, state, load);
  ui.kindSelect.addEventListener("change", () => {
    state.kind = ui.kindSelect.value;
    draw();
  });

  async function load() {
    const seq = ++state.seq;
    const project = storeGet("project");
    if (!state.items) draw();
    try {
      const items = await get("/api/orchestrator/decisions", { project_id: project, limit: LIMIT });
      if (seq !== state.seq) return;
      state.items = Array.isArray(items) ? items : [];
      state.error = null;
    } catch (err) {
      if (seq !== state.seq) return;
      state.error = err;
    }
    draw();
  }

  return { el: ui.el, load };
}

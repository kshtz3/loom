// Activity view: audited event log with server-side filters and CSV export.
// GET /api/events (with q, kind, project_id, after, limit) and GET /api/events/export.
import { get as apiGet } from "../core/api.js";
import { get as storeGet } from "../core/store.js";
import { humanize, relTime, absTime } from "../core/format.js";
import { h, mount } from "../ui/dom.js";
import { errorState, loading, emptyState } from "../ui/states.js";
import { cardHead, navLink } from "./command-panels.js";
import { toast } from "../ui/toast.js";
import {
  PAGE_SIZE, MAX_ROWS, TIME_RANGES, ACTOR_TYPES, emptyFilters, serverParams,
  matchesClient, actorType, toCsv, downloadCsv, exportName,
} from "./activity-data.js";

const LIST_CAP = 500;

export async function render(root, params) {
  const query = params && params.query ? params.query : {};
  const filters = emptyFilters(query);
  let all = [];           // newest-first fetched rows
  let lastId = 0;         // highest id seen, for paging older
  let hasMore = true;

  mount(root, loading("Loading activity..."));

  async function fetchPage(after, limit) {
    const rows = await apiGet("/api/events", {
      ...serverParams(filters, query.project_id || undefined),
      after: String(after || 0),
      limit: String(limit),
    });
    return Array.isArray(rows) ? rows : [];
  }

  async function loadFirst() {
    all = await fetchPage(0, PAGE_SIZE);
    lastId = all.length ? Math.max(...all.map((e) => Number(e.id) || 0)) : 0;
    hasMore = all.length >= PAGE_SIZE && all.length < MAX_ROWS;
    draw();
  }

  async function loadOlder() {
    if (!hasMore) return;
    const older = await fetchPage(0, PAGE_SIZE);
    // older rows are those with id <= smallest current id, fetched newest-first too
    const cutoff = all.length ? Math.min(...all.map((e) => Number(e.id) || 0)) : 0;
    const added = older.filter((e) => Number(e.id || 0) < cutoff);
    all = [...added, ...all];
    lastId = all.length ? Math.max(...all.map((e) => Number(e.id) || 0)) : 0;
    hasMore = added.length > 0 && all.length < MAX_ROWS;
    draw();
  }

  function draw() {
    const agentIds = new Set((storeGet("agents") || []).map((a) => a && String(a.id)).filter(Boolean));
    const shown = all.filter((e) => matchesClient(e, filters, agentIds));
    mount(root,
      h("div", { class: "stack" },
        h("div", { class: "view-head" },
          h("div", null,
            h("h1", null, "Activity"),
            h("p", null, "Audited events: task, run, mission, job, scheduler and system changes.")),
          navLink("#/command", "Command Center")),
        h("div", { class: "filters" },
          h("div", { class: "field grow" },
            h("label", null, "Search"),
            h("input", {
              type: "text", value: filters.q,
              placeholder: "summary contains",
              onChange: (ev) => { filters.q = ev.target.value; loadFirst(); } })),
          h("div", { class: "field" },
            h("label", null, "Kind"),
            h("input", {
              type: "text", value: filters.kind,
              placeholder: "kind prefix (e.g. task.)",
              onChange: (ev) => { filters.kind = ev.target.value; loadFirst(); } })),
          h("div", { class: "field" },
            h("label", null, "Actor"),
            h("select", { value: filters.actorType,
              onChange: (ev) => { filters.actorType = ev.target.value; draw(); } },
              ACTOR_TYPES.map((a) => h("option", { value: a.value }, a.label)))),
          h("div", { class: "field" },
            h("label", null, "Range"),
            h("select", { value: filters.range,
              onChange: (ev) => { filters.range = ev.target.value; draw(); } },
              TIME_RANGES.map((r) => h("option", { value: r.value }, r.label)))),
          h("div", { class: "field" },
            h("label", null, "Agent id"),
            h("input", { type: "text", value: filters.agent,
              placeholder: "agent id",
              onChange: (ev) => { filters.agent = ev.target.value; draw(); } }))),
        h("div", { class: "card" },
          shown.length
            ? h("div", { class: "list" },
              shown.map((event) => h("div", { class: "item" },
                h("div", { class: "grow" },
                  h("div", { class: "title" }, event.summary || humanize(event.kind || "")),
                  h("div", { class: "meta" },
                    h("span", { class: "badge b-muted" }, event.kind),
                    event.actor ? h("span", null, ` · by ${event.actor}`) : null,
                    event.project_id ? h("span", null, ` · ${event.project_id}`) : null,
                    h("span", { class: "muted small" }, ` · ${relTime(event.ts)}`))),
                h("div", { class: "entity-id" }, String(event.id || "")))))
            : emptyState("No events match.", "Broadening the kind, actor or range filters may surface events."))),
        h("div", { class: "row", style: { gap: "8px", marginTop: "8px" } },
          hasMore
            ? h("button", { class: "btn small", type: "button", onClick: loadOlder }, "Load older")
            : null,
          h("button", { class: "btn small", type: "button", onClick: exportCsv }, "Export CSV"),
          navLink("#/command", "Command Center"))));
  }

  async function exportCsv() {
    try {
      const rows = await apiGet("/api/events/export", {
        ...serverParams(filters, query.project_id || undefined),
        limit: "2000",
      });
      const list = Array.isArray(rows) ? rows : [];
      const name = downloadCsv(list);
      toast(`Exported ${list.length} events to ${name}.`, "good");
    } catch (err) {
      toast(`Export failed: ${err.message || err}`, "bad");
    }
  }

  await loadFirst();
  return () => {};
}
// Command Center lists: projects with autonomy, pause and Emergency_Stop state, agents grouped
// by lifecycle state, and the needs-attention items with links to their targets.
import { agentState, humanize, relTime } from "../core/format.js";
import { h } from "../ui/dom.js";
import { emptyState } from "../ui/states.js";
import { badge, cardHead, navLink } from "./command-panels.js";

const tag = (label, cls) => ({ label, cls });

// Busy states first, then problems, then available and offline agents.
const STATE_ORDER = [
  "working", "reviewing", "awaiting_review", "acknowledged", "notified",
  "blocked", "stalled", "recovering", "error", "idle", "connected", "offline",
];

const ATTENTION_KIND = Object.freeze({
  task_failed: tag("Task failed", "b-bad"),
  task_blocked: tag("Task blocked", "b-warn"),
  mission_failed: tag("Mission failed", "b-bad"),
  job_failing: tag("Job failing", "b-bad"),
  runner_offline: tag("Runner offline", "b-warn"),
  agent_offline: tag("Agent offline", "b-warn"),
});

function clip(value, max) {
  const text = String(value || "").trim();
  return text.length > max ? `${text.slice(0, max - 3)}...` : text;
}

function autonomyTag(project) {
  return project.autonomous ? tag("Autonomous ON", "b-good") : tag("Autonomous OFF", "b-muted");
}

function pauseTag(project) {
  const status = String(project.status || "active");
  if (status === "paused") return tag("Paused", "b-warn");
  if (status === "active") return tag("Active", "b-good");
  return tag(humanize(status), "b-muted");
}

function estopTag(estop) {
  if (estop === null) return tag("Emergency stop unknown", "b-muted");
  return estop ? tag("Emergency stop ACTIVE", "b-bad") : tag("Emergency stop off", "b-muted");
}

function projectItem(project, estop) {
  return h("div", { class: "item" },
    h("div", { class: "grow" },
      h("div", { class: "title" }, project.name || project.id),
      h("div", { class: "entity-id" }, project.id),
      h("div", { class: "chips", style: { marginTop: "6px" } },
        badge(autonomyTag(project)), badge(pauseTag(project)), badge(estopTag(estop))),
    ),
  );
}

export function projectsCard(m) {
  const head = cardHead("Projects", "Autonomy, pause and Emergency_Stop state", navLink("#/projects", "Manage"));
  const body = m.projects.length
    ? h("div", { class: "list" }, m.projects.map((p) => projectItem(p, m.estop)))
    : emptyState("No projects yet. This card shows each project's autonomy, pause and emergency stop state.",
      "Create a project in the Projects view to start planning missions.");
  return h("section", { class: "card", "aria-label": "Projects" }, head, body);
}

function rank(state) {
  const at = STATE_ORDER.indexOf(state);
  return at < 0 ? STATE_ORDER.length : at;
}

// [[state, agents[]], ...] ordered by STATE_ORDER, agents by display name.
export function groupAgents(agents) {
  const groups = new Map();
  for (const agent of agents) {
    const state = String((agent && agent.state) || "offline");
    if (!groups.has(state)) groups.set(state, []);
    groups.get(state).push(agent);
  }
  const byName = (a, b) => String(a.display_name || a.id).localeCompare(String(b.display_name || b.id));
  return [...groups.entries()]
    .sort((a, b) => rank(a[0]) - rank(b[0]) || a[0].localeCompare(b[0]))
    .map(([state, list]) => [state, list.sort(byName)]);
}

function runtimeLabel(runtime) {
  if (runtime === "cline_cli") return "Headless CLI";
  if (runtime === "ide_panel") return "IDE panel";
  return humanize(runtime);
}

function agentItem(agent) {
  const parts = [
    runtimeLabel(agent.runtime),
    `${Number(agent.active) || 0}/${Number(agent.max_concurrency) || 0} active`,
    `heartbeat ${relTime(agent.last_heartbeat)}`,
  ];
  if (agent.accepting_work === false) parts.push("not accepting work");
  return h("div", { class: "item" },
    h("div", { class: "grow" },
      h("div", { class: "title" }, agent.display_name || agent.id),
      h("div", { class: "meta" }, parts.join(", ")),
      agent.state_reason ? h("div", { class: "meta" }, clip(agent.state_reason, 160)) : null,
    ),
    badge(agentState(agent.state)),
  );
}

function agentGroup([state, list]) {
  const label = agentState(state).label;
  return h("div", { class: "stack", style: { gap: "8px" } },
    h("h3", { class: "group-title" }, `${label} (${list.length})`),
    h("div", { class: "list" }, list.map(agentItem)),
  );
}

export function agentsCard(m) {
  const busy = m.agents.filter((a) => a && a.state === "working").length;
  const sub = m.agents.length ? `${m.agents.length} agents, ${busy} working` : "Grouped by lifecycle state";
  const head = cardHead("Agents", sub, navLink("#/agents", "Manage"));
  const body = m.agents.length
    ? h("div", { class: "stack" }, groupAgents(m.agents).map(agentGroup))
    : emptyState(
      m.project ? "No agents are authorized for this project." : "No agents registered yet.",
      "Team leads appear after they call register from their IDE. Copy a bootstrap prompt from the Agents view.",
    );
  return h("section", { class: "card", "aria-label": "Agents" }, head, body);
}

function taskHref(task) {
  const query = new URLSearchParams();
  if (task.status) query.set("status", task.status);
  query.set("task", task.id);
  return `#/tasks?${query.toString()}`;
}

function missionHref(id) {
  return `#/missions/${encodeURIComponent(id)}`;
}

// Primary link target for an attention item: its task, its mission, the Scheduler or Agents.
export function attentionTarget(item) {
  const task = item && item.task;
  if (task && task.id) return { href: taskHref(task), label: "Open in Tasks" };
  if (item && item.mission_id) return { href: missionHref(item.mission_id), label: "Open mission" };
  if (item && item.kind === "job_failing") return { href: "#/scheduler", label: "Open Scheduler" };
  if (item && (item.kind === "runner_offline" || item.kind === "agent_offline")) {
    return { href: "#/agents", label: "Open Agents" };
  }
  return { href: "#/activity", label: "Open Activity" };
}

function attentionItem(item, names) {
  const target = attentionTarget(item);
  const kind = ATTENTION_KIND[item.kind] || tag(humanize(item.kind), "b-warn");
  const task = item.task || null;
  const project = item.project_id ? names[item.project_id] || item.project_id : "";
  const actions = [navLink(target.href, target.label)];
  if (task && task.mission_id) actions.push(navLink(missionHref(task.mission_id), "Open mission"));
  return h("div", { class: "item" },
    badge(kind),
    h("div", { class: "grow" },
      h("a", { href: target.href }, h("span", { class: "title" }, item.title || kind.label)),
      item.detail ? h("div", { class: "meta" }, clip(item.detail, 240)) : null,
      project ? h("div", { class: "meta" }, `Project: ${project}`) : null,
      h("div", { class: "row", style: { marginTop: "6px", gap: "6px" } }, actions),
    ),
  );
}

export function attentionCard(m) {
  const count = m.attention.length;
  const counter = badge(count ? tag(`${count} open`, "b-warn") : tag("None open", "b-good"));
  const head = cardHead("Needs attention", "Problems that need an operator decision", counter);
  const body = count
    ? h("div", { class: "list attention" }, m.attention.map((item) => attentionItem(item, m.projectNames)))
    : emptyState("Nothing needs attention right now.",
      "Failed or blocked tasks, failed missions, failing jobs and offline runners or agents with work appear here.");
  return h("section", { class: "card", "aria-label": "Needs attention" }, head, body);
}

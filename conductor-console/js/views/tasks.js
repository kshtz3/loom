// Tasks view: list of tasks with status, project and agent scoping plus the
// claim / complete / cancel actions used by operators. GET /api/tasks,
// POST /api/tasks/{id}/claim|complete|cancel|retry.
import { get, post } from "../core/api.js";
import { humanize, relTime, taskStatus } from "../core/format.js";
import { h, mount } from "../ui/dom.js";
import { errorState, loading, emptyState } from "../ui/states.js";
import { cardHead, navLink } from "./command-panels.js";
import { toast } from "../ui/toast.js";

const LIST_CAP = 500;
const ACTIVE = new Set(["queued", "claimed", "running"]);

function statusCell(task) {
  const st = taskStatus(task.status);
  const active = ACTIVE.has(String(task.status || ""));
  return h("span", { class: ["badge", st.cls, active ? "active" : ""] }, st.label);
}

function taskRow(task) {
  const claim = String(task.status || "") === "ready" ? "Claim" : "";
  const complete = ACTIVE.has(String(task.status || "")) ? "Complete" : "";
  const canCancel = ACTIVE.has(String(task.status || ""));
  const actions = [];
  if (claim) {
    const b = h("button", { class: "btn small", type: "button" }, claim);
    b.addEventListener("click", async () => {
      b.disabled = true;
      try {
        await post(`/api/tasks/${encodeURIComponent(String(task.id))}/claim`, { agent_id: "" });
        load();
        toast(`Task ${String(task.id)} claimed.`, "good");
      } catch (err) {
        b.disabled = false;
        toast(`Could not claim task: ${err.message || err}`, "bad");
      }
    });
    actions.push(b);
  }
  if (complete) {
    const b = h("button", { class: "btn small", type: "button" }, complete);
    b.addEventListener("click", async () => {
      b.disabled = true;
      try {
        await post(`/api/tasks/${encodeURIComponent(String(task.id))}/complete`, {
          agent_id: "", result: "", success: true,
        });
        load();
        toast(`Task ${String(task.id)} completed.`, "good");
      } catch (err) {
        b.disabled = false;
        toast(`Could not complete task: ${err.message || err}`, "bad");
      }
    });
    actions.push(b);
  }
  if (canCancel) {
    const b = h("button", { class: "btn small danger-outline", type: "button" }, "Cancel");
    b.addEventListener("click", async () => {
      b.disabled = true;
      try {
        await post(`/api/tasks/${encodeURIComponent(String(task.id))}/cancel`);
        load();
        toast(`Task ${String(task.id)} cancelled.`, "good");
      } catch (err) {
        b.disabled = false;
        toast(`Could not cancel task: ${err.message || err}`, "bad");
      }
    });
    actions.push(b);
  }
  return h("div", { class: "item" },
    h("div", { class: "grow" },
      h("div", { class: "title" }, task.title || task.id),
      h("div", { class: "meta" },
        statusCell(task),
        task.project_id ? h("span", null, ` · Project: ${task.project_id}`) : null,
        task.agent_id ? h("span", null, ` · Agent: ${task.agent_id}`) : null,
        h("span", { class: "muted small" }, ` · ${relTime(task.created_at)}`))),
    h("div", { class: "entity-id" }, String(task.id)),
    h("div", { class: "entity-actions" }, ...actions));
}

export async function render(root, params) {
  const query = params && params.query ? params.query : {};
  mount(root, loading("Loading tasks..."));

  async function load() {
    try {
      const list = await get("/api/tasks", {
        status: query.status || undefined,
        project_id: query.project_id || undefined,
        agent_id: query.agent_id || undefined,
        mission_id: query.mission_id || undefined,
        limit: LIST_CAP,
      });
      const tasks = Array.isArray(list) ? list : [];
      const filters = h("div", { class: "filters" },
        h("div", { class: "field" },
          h("label", null, "Status"),
          h("select", {
            value: query.status || "",
            onChange: (ev) => navigate(`#/tasks?status=${encodeURIComponent(ev.target.value)}`),
          },
            h("option", { value: "" }, "All"),
            h("option", { value: "ready" }, "Ready"),
            h("option", { value: "claimed" }, "Claimed"),
            h("option", { value: "running" }, "Running"),
            h("option", { value: "succeeded" }, "Succeeded"),
            h("option", { value: "failed" }, "Failed"),
            h("option", { value: "cancelled" }, "Cancelled"))),
        h("div", { class: "field" },
          h("label", null, "Project"),
          h("input", {
            type: "text", value: query.project_id || "",
            onChange: (ev) => navigate(`#/tasks?project_id=${encodeURIComponent(ev.target.value)}`),
            placeholder: "project id" })));
      mount(root,
        h("div", { class: "stack" },
          h("div", { class: "view-head" },
            h("div", null,
              h("h1", null, "Tasks"),
              h("p", null, "Work items created from missions. Claim, complete or cancel a task from its row.")),
            navLink("#/command", "Command Center")),
          filters,
          h("div", { class: "card" },
            tasks.length
              ? h("div", { class: "list" }, tasks.map(taskRow))
              : emptyState("No tasks match.", "Create a mission in Orchestrator to generate tasks."))));
    } catch (err) {
      mount(root, errorState(`Could not load tasks: ${err.message || err}`));
    }
  }

  await load();
  return () => {};
}

function navigate(target) {
  if (typeof location !== "undefined") location.hash = target;
}
// Projects view: list projects with autonomy, pause and Emergency_Stop state,
// plus create / update / delete. GET|POST|PATCH|DELETE /api/projects.
import { get, post, patch, del } from "../core/api.js";
import { humanize, relTime } from "../core/format.js";
import { h, mount } from "../ui/dom.js";
import { errorState, loading, emptyState } from "../ui/states.js";
import { cardHead, navLink } from "./command-panels.js";
import { toast } from "../ui/toast.js";

function autonomyTag(project) {
  return project.autonomous ? "Autonomous ON" : "Autonomous OFF";
}

function pauseTag(project) {
  const status = String(project.status || "active");
  if (status === "paused") return "Paused";
  if (status === "active") return "Active";
  return humanize(status);
}
function projectRow(project) {
  const active = String(project.status || "") !== "paused";
  const toggle = h("button", {
    class: "btn small", type: "button",
    onClick: async () => {
      toggle.disabled = true;
      try {
        const updated = await patch(`/api/projects/${encodeURIComponent(String(project.id))}`, {
          status: active ? "paused" : "active",
        });
        load();
        toast(`Project ${String(project.id)} ${updated.status || "updated"}.`, "good");
      } catch (err) {
        toggle.disabled = false;
        toast(`Could not update project: ${err.message || err}`, "bad");
      }
    } }, active ? "Pause" : "Activate");
  const remove = h("button", {
    class: "btn small danger-outline", type: "button",
    onClick: async () => {
      if (!confirm(`Remove project ${String(project.id)}?`)) return;
      remove.disabled = true;
      try {
        await del(`/api/projects/${encodeURIComponent(String(project.id))}`);
        load();
        toast(`Project ${String(project.id)} removed.`, "good");
      } catch (err) {
        remove.disabled = false;
        toast(`Could not remove project: ${err.message || err}`, "bad");
      }
    } }, "Remove");
  return h("div", { class: "item" },
    h("div", { class: "grow" },
      h("div", { class: "title" },
        h("a", { href: `#/projects/${encodeURIComponent(String(project.id))}` },
          project.name || project.id)),
      h("div", { class: "meta" },
        h("span", { class: "badge b-muted" }, autonomyTag(project)),
        h("span", { class: "badge b-muted" }, pauseTag(project)),
        h("span", { class: "muted small" }, ` · ${relTime(project.created_at)}`))),
    h("div", { class: "entity-actions" }, toggle, remove));
}

export async function render(root, params) {
  const id = params && params.id ? String(params.id) : null;
  mount(root, loading("Loading projects..."));

  async function load() {
    try {
      const list = await get("/api/projects");
      const projects = Array.isArray(list) ? list : [];
      mount(root,
        h("div", { class: "stack" },
          h("div", { class: "view-head" },
            h("div", null,
              h("h1", null, "Projects"),
              h("p", null, "Workspaces for missions and tasks. Pause or activate a project, or remove it."))),
          h("div", { class: "card" },
            projects.length
              ? h("div", { class: "list" }, projects.map(projectRow))
              : emptyState("No projects yet.", "Create one below to start planning missions."))));
    } catch (err) {
      mount(root, errorState(`Could not load projects: ${err.message || err}`));
    }
  }

  if (id) {
    mount(root, loading(`Loading project ${id}...`));
    try {
      const project = await get(`/api/projects/${encodeURIComponent(id)}`);
      mount(root,
        h("div", { class: "stack" },
          h("div", { class: "view-head" },
            h("div", null,
              h("h1", null, project.name || project.id),
              h("div", { class: "entity-id" }, String(project.id)))),
          h("div", { class: "stats" },
            h("div", { class: "stat" },
              h("span", { class: "label" }, "Autonomous"),
              h("span", { class: "value" }, String(Boolean(project.autonomous))) ),
            h("div", { class: "stat" },
              h("span", { class: "label" }, "Status"),
              h("span", { class: "value" }, pauseTag(project)) ),
            h("div", { class: "stat" },
              h("span", { class: "label" }, "Created"),
              h("span", { class: "value" }, relTime(project.created_at)) ),
            h("div", { class: "stat" },
              h("span", { class: "label" }, "Updated"),
              h("span", { class: "value" }, relTime(project.updated_at)) )),
          navLink("#/projects", "Back to projects")));
      return;
    } catch (err) {
      mount(root, errorState(`Could not load project ${id}: ${err.message || err}`));
      return;
    }
  }

  await load();

  const createForm = h("div", { class: "card" },
    cardHead("Create project", "Id, display name and a local root path (mounted read-only).", null),
    h("div", { class: "stack", style: { gap: "10px" } },
      h("div", { class: "field" },
        h("label", null, "Id"),
        h("input", { id: "new-project-id", type: "text", placeholder: "my-project", maxLength: 64 })),
      h("div", { class: "field" },
        h("label", null, "Name"),
        h("input", { id: "new-project-name", type: "text", placeholder: "My Project" })),
      h("div", { class: "field" },
        h("label", null, "Root path"),
        h("input", { id: "new-project-root", type: "text", placeholder: "C:/MyProjects/ConductorWorkspace" })),
      h("div", { class: "row", style: { gap: "8px" } },
        h("button", { class: "btn small", type: "button", onClick: async () => {
          const idInput = document.getElementById("new-project-id");
          const nameInput = document.getElementById("new-project-name");
          const rootInput = document.getElementById("new-project-root");
          const id = (idInput && idInput.value) ? String(idInput.value).trim() : "";
          const name = (nameInput && nameInput.value) ? String(nameInput.value).trim() : "";
          const root = (rootInput && rootInput.value) ? String(rootInput.value).trim() : "";
          if (!id || !name || !root) { toast("Fill in id, name and root path.", "warn"); return; }
          try {
            await post("/api/projects", { id, name, root_path: root });
            idInput.value = ""; nameInput.value = ""; rootInput.value = "";
            load();
            toast(`Project "${name}" created.`, "good");
          } catch (err) {
            toast(`Could not create project: ${err.message || err}`, "bad");
          }
        } }, "Create"),
        navLink("#/command", "Command Center"))));
  mount(root, createForm);
  return () => {};
}

function navigate(target) {
  if (typeof location !== "undefined") location.hash = target;
}

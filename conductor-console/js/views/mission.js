// Missions view: list of orchestrator-planned goals plus the detail view for
// one mission. GET /api/missions, GET /api/missions/:id,
// POST /api/missions/{id}/cancel.
import { get, post } from "../core/api.js";
import { humanize, missionStatus, relTime } from "../core/format.js";
import { h, mount } from "../ui/dom.js";
import { errorState, loading, emptyState } from "../ui/states.js";
import { cardHead, navLink } from "./command-panels.js";
import { toast } from "../ui/toast.js";

const LIST_CAP = 200;

function missionItem(mission) {
  const st = missionStatus(mission.status);
  return h("div", { class: "item" },
    h("div", { class: "grow" },
      h("div", { class: "title" },
        h("a", { href: `#/missions/${encodeURIComponent(String(mission.id))}` },
          mission.name || mission.id)),
      h("div", { class: "meta" },
        h("span", { class: ["badge", st.cls] }, st.label),
        mission.project_id ? h("span", null, ` · Project: ${mission.project_id}`) : null,
        h("span", { class: "muted small" }, ` · ${relTime(mission.created_at)}`))),
    h("div", { class: "entity-id" }, String(mission.id || "")));
}

export async function render(root, params) {
  const id = params && params.id ? String(params.id) : null;
  mount(root, loading("Loading missions..."));

  async function loadList() {
    try {
      const list = await get("/api/missions", { limit: LIST_CAP });
      const missions = Array.isArray(list) ? list : [];
      mount(root,
        h("div", { class: "stack" },
          h("div", { class: "view-head" },
            h("div", null,
              h("h1", null, "Missions"),
              h("p", null, "Orchestrator-planned goals for a project. Open a mission to see its plan and cancel it."))),
          h("div", { class: "card" },
            missions.length
              ? h("div", { class: "list" }, missions.map(missionItem))
              : emptyState("No missions yet.", "Submit a mission from the Orchestrator view."))));
    } catch (err) {
      mount(root, errorState(`Could not load missions: ${err.message || err}`));
    }
  }

  if (id) {
    async function loadDetail() {
      mount(root, loading(`Loading mission ${id}...`));
      try {
        const mission = await get(`/api/missions/${encodeURIComponent(id)}`);
        const st = missionStatus(mission.status);
        mount(root,
          h("div", { class: "stack" },
            h("div", { class: "view-head" },
              h("div", null,
                h("h1", null, mission.name || mission.id),
                h("div", { class: "entity-id" }, String(mission.id)))),
            cardHead("Mission", st.label,
              h("div", null,
                mission.status !== "cancelled" && mission.status !== "failed"
                  ? h("button", {
                      class: "btn small danger-outline", type: "button",
                      onClick: async () => {
                        try {
                          await post(`/api/missions/${encodeURIComponent(id)}/cancel`);
                          toast(`Mission ${id} cancelled.`, "good");
                          loadDetail();
                        } catch (err) {
                          toast(`Could not cancel mission: ${err.message || err}`, "bad");
                        }
                      } }, "Cancel mission")
                  : null,
                navLink("#/missions", "Back to missions"))),
            h("div", { class: "stats" },
              h("div", { class: "stat" },
                h("span", { class: "label" }, "Project"),
                h("span", { class: "value" }, mission.project_id || "—")),
              h("div", { class: "stat" },
                h("span", { class: "label" }, "Created"),
                h("span", { class: "value" }, relTime(mission.created_at))),
              h("div", { class: "stat" },
                h("span", { class: "label" }, "Updated"),
                h("span", { class: "value" }, relTime(mission.updated_at)))),
            h("div", { class: "stack" },
              h("h3", { class: "group-title" }, "Plan"),
              h("pre", { class: "mono" },
                mission.plan ? JSON.stringify(mission.plan, null, 2) : "No plan recorded."))));
      } catch (err) {
        mount(root, errorState(`Could not load mission ${id}: ${err.message || err}`));
      }
    }
    await loadDetail();
    return () => {};
  }

  await loadList();
  return () => {};
}

// Sidebar nav and the project selector.
import { navRoutes, DEFAULT_PATH } from "../routes.js";
import { h, mount } from "../ui/dom.js";

// Builds the nav links once. The Command Center link carries a .count badge that
// setAttentionCount() updates in place, so the router's active marking survives.
export function buildNav(nav) {
  const links = navRoutes().map((route) => {
    const count = route.path === DEFAULT_PATH ? h("span", { class: "count", hidden: true }) : null;
    return h("a", { href: "#" + route.path, dataset: { path: route.path } },
      h("span", { class: "ico", "aria-hidden": "true" }, route.icon),
      h("span", { class: "label" }, route.label),
      count,
    );
  });
  mount(nav, links);
}

export function attentionCount(status) {
  return status && Array.isArray(status.attention) ? status.attention.length : 0;
}

export function setAttentionCount(nav, count) {
  const badge = nav && nav.querySelector(".count");
  if (!badge) return;
  const n = Math.max(0, Number(count) || 0);
  badge.textContent = String(n);
  badge.hidden = n === 0;
  const label = n === 1 ? "1 item needs attention" : `${n} items need attention`;
  if (n) badge.setAttribute("aria-label", label);
  else badge.removeAttribute("aria-label");
  badge.title = n ? label : "";
}

function projectLabel(project) {
  const name = project.name || project.id;
  return project.status === "paused" ? `${name} (paused)` : name;
}

// Rebuilds the options: "All projects" (value "") first, then each project. Keeps the selection.
export function renderProjectOptions(select, projects, selected) {
  if (!select) return;
  const list = Array.isArray(projects) ? projects.filter((p) => p && p.id) : [];
  const options = [h("option", { value: "" }, "All projects")];
  for (const project of list) options.push(h("option", { value: String(project.id) }, projectLabel(project)));
  mount(select, options);
  select.value = list.some((p) => String(p.id) === selected) ? selected : "";
}

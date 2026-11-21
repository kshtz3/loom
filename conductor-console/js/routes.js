// The single route table. core/router.js matches hashes against it and main.js builds the nav from it.
//
// View module contract (every file under js/views/ that a route points to):
//
//   export async function render(root, params) { ...; return cleanup; }
//
//   root    A fresh empty container inside #main (div.view-root, display: contents, so children
//           lay out as direct flex items of #main). The view owns its children. A render that
//           resolves after the Operator navigated away writes into a detached node.
//   params  Plain object. Named path segments (":id" in the pattern) as decoded strings, plus
//           params.query: a plain object of the hash query string ("#/tasks?status=ready" gives
//           {status: "ready"}). Example: "#/missions/42" gives {id: "42", query: {}}.
//   return  Optional cleanup function (sync or async). The router calls it before mounting the next
//           view, and also right away if the Operator navigated elsewhere while render was pending.
//           Views unsubscribe from the store and bus, clear timers and close their drawers there.
//
// render may be sync or async. If the import fails, the module has no render export, or render
// throws or rejects, the router shows errorState with a Retry button that runs the route again.
//
// Route fields:
//   path    Hash pattern without "#", for example "/missions/:id". Segments starting with ":" are params.
//   label   Nav and document title text.
//   icon    Short glyph for the nav (decorative, aria-hidden).
//   nav     true when main.js should show it in the sidebar nav. The nav link href is "#" + path.
//   navKey  Path of the nav link marked active for this route (defaults to path).
//   module  View module path relative to this file.
//   load    Lazy loader, (attempt) => import(module). Retries (attempt > 0) add "?retry=N" because a
//           browser may cache a failed module fetch.

export const DEFAULT_PATH = "/command";

function route(path, label, icon, module, extra = {}) {
  return {
    path,
    label,
    icon,
    nav: true,
    navKey: path,
    module,
    load: (attempt = 0) => import(attempt > 0 ? `${module}?retry=${attempt}` : module),
    ...extra,
  };
}

export const routes = Object.freeze([
  route("/command", "Command Center", "\u25CE", "./views/command.js"),
  route("/orchestrator", "Orchestrator", "\u2726", "./views/orchestrator.js"),
  route("/missions", "Missions", "\u25C6", "./views/mission.js"),
  route("/missions/:id", "Mission", "\u25C6", "./views/mission.js", { nav: false, navKey: "/missions" }),
  route("/agents", "Agents", "\u2B21", "./views/agents.js"),
  route("/tasks", "Tasks", "\u25A6", "./views/tasks.js"),
  route("/projects", "Projects", "\u25A3", "./views/projects.js"),
  route("/scheduler", "Scheduler", "\u25F7", "./views/scheduler.js"),
  route("/messages", "Messages", "\u2709", "./views/messages.js"),
  route("/activity", "Activity", "\u2261", "./views/activity.js"),
  route("/settings", "Settings", "\u2699", "./views/settings.js"),
]);

// Routes shown in the sidebar, in table order.
export function navRoutes() {
  return routes.filter((r) => r.nav);
}

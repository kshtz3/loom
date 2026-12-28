export type NavGroup = "control" | "ide" | "platform";

export interface RouteDef {
  path: string;
  label: string;
  group: NavGroup;
  nav: boolean;
  keywords: string;
}

export const NAV_GROUPS: { id: NavGroup; label: string }[] = [
  { id: "control", label: "Supervisor Control" },
  { id: "ide", label: "Inspection" },
  { id: "platform", label: "Governance" },
];

export const ROUTES: RouteDef[] = [
  { path: "/command", label: "Command Center", group: "control", nav: true, keywords: "home dashboard overview brief portfolio" },
  { path: "/projects", label: "Project Autopilot", group: "control", nav: true, keywords: "projects workspaces autopilot missions orchestrator" },
  { path: "/approvals", label: "Approvals & Evidence", group: "control", nav: true, keywords: "approvals risk diff review evidence audit signoff" },
  { path: "/governance", label: "Governance & Cells", group: "platform", nav: true, keywords: "credentials cells skills rulebooks roles scheduler settings" },

  { path: "/orchestrator", label: "AIDE Orchestrator", group: "control", nav: false, keywords: "pm chat plan mission trajectory supervisor" },
  { path: "/missions", label: "Missions", group: "control", nav: false, keywords: "goals roadmap milestones" },
  { path: "/agents", label: "Agents", group: "control", nav: false, keywords: "swarm workers roles pause stop" },
  { path: "/tasks", label: "Tasks & Board", group: "control", nav: false, keywords: "kanban columns tickets" },
  { path: "/messages", label: "Messages", group: "control", nav: true, keywords: "handoff blocker trail social feed group discussion" },
  { path: "/activity", label: "Activity", group: "control", nav: false, keywords: "events logs feed audit" },

  { path: "/ide", label: "Artifact Inspector", group: "ide", nav: false, keywords: "files tree diff conflicts" },
  { path: "/git", label: "Git & Diffs", group: "ide", nav: false, keywords: "branches commits merge rollback" },
  { path: "/terminal", label: "Terminal", group: "ide", nav: false, keywords: "shell sandbox logs" },
  { path: "/browser", label: "Browser Preview", group: "ide", nav: false, keywords: "browser preview localhost chrome cdp web" },
  { path: "/extensions", label: "Extensions & Skills", group: "ide", nav: false, keywords: "extensions vsix openvsx plugins gemini antigravity mcp" },
  { path: "/screenshots", label: "Screenshots", group: "ide", nav: false, keywords: "visual qa preview compare" },

  { path: "/credentials", label: "Credentials & Cost", group: "platform", nav: false, keywords: "api keys pools usage budget" },
  { path: "/skills", label: "Skills & Presets", group: "platform", nav: false, keywords: "skills presets activations" },
  { path: "/scheduler", label: "Scheduler", group: "platform", nav: false, keywords: "cron jobs intervals" },
  { path: "/settings", label: "Settings", group: "platform", nav: false, keywords: "config defaults theme" },
];

const PARAM_ROUTES = new Set(["missions", "projects", "messages", "ide", "approvals", "governance"]);

export function getRouteMeta(path: string): RouteDef {
  return ROUTES.find((r) => r.path === path) || ROUTES[0];
}

export function defaultRoutePath(): string {
  if (
    typeof window !== "undefined" &&
    Boolean((window as unknown as { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__)
  ) {
    return "/ide";
  }
  return "/command";
}

export function parseHash(hash: string): { path: string; param?: string; query: URLSearchParams } {
  const fallback = defaultRoutePath();
  const clean = (hash || `#${fallback}`).replace(/^#/, "") || fallback;
  const [rawPath, qs = ""] = clean.split("?");
  const query = new URLSearchParams(qs);
  const parts = rawPath.split("/").filter(Boolean);
  if (parts.length >= 2 && PARAM_ROUTES.has(parts[0])) {
    return { path: `/${parts[0]}`, param: decodeURIComponent(parts[1]), query };
  }
  return { path: `/${parts[0] || fallback.slice(1)}`, query };
}

export function navigate(path: string): void {
  window.location.hash = `#${path}`;
}

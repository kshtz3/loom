export type NavGroup = "control" | "ide" | "platform";

export interface RouteDef {
  path: string;
  label: string;
  group: NavGroup;
  nav: boolean;
  keywords: string;
}

export const NAV_GROUPS: { id: NavGroup; label: string }[] = [
  { id: "control", label: "Control Plane" },
  { id: "ide", label: "IDE Workbench" },
  { id: "platform", label: "Platform" },
];

export const ROUTES: RouteDef[] = [
  { path: "/command", label: "Command Center", group: "control", nav: true, keywords: "home dashboard overview brief" },
  { path: "/orchestrator", label: "Orchestrator", group: "control", nav: true, keywords: "pm chat plan mission" },
  { path: "/missions", label: "Missions", group: "control", nav: true, keywords: "goals roadmap milestones" },
  { path: "/agents", label: "Agents", group: "control", nav: true, keywords: "swarm workers roles pause stop" },
  { path: "/tasks", label: "Tasks & Board", group: "control", nav: false, keywords: "kanban columns tickets" },
  { path: "/messages", label: "Messages", group: "control", nav: false, keywords: "handoff blocker trail" },
  { path: "/activity", label: "Activity", group: "control", nav: true, keywords: "events logs feed audit" },

  { path: "/ide", label: "IDE Workbench", group: "ide", nav: true, keywords: "editor code files tree diff terminal" },
  { path: "/git", label: "Git & Diffs", group: "ide", nav: false, keywords: "branches commits merge rollback" },
  { path: "/terminal", label: "Terminal", group: "ide", nav: false, keywords: "shell sandbox logs" },
  { path: "/screenshots", label: "Screenshots", group: "ide", nav: false, keywords: "visual qa preview compare" },

  { path: "/projects", label: "Projects", group: "platform", nav: true, keywords: "workspaces repos" },
  { path: "/credentials", label: "Credentials & Cost", group: "platform", nav: false, keywords: "api keys pools usage budget" },
  { path: "/skills", label: "Skills & Presets", group: "platform", nav: false, keywords: "skills presets activations" },
  { path: "/scheduler", label: "Scheduler", group: "platform", nav: false, keywords: "cron jobs intervals" },
  { path: "/settings", label: "Settings", group: "platform", nav: true, keywords: "config defaults theme" },
];

export function parseHash(hash: string): { path: string; param?: string; query: URLSearchParams } {
  const clean = (hash || "#/command").replace(/^#/, "") || "/command";
  const [rawPath, qs = ""] = clean.split("?");
  const query = new URLSearchParams(qs);
  const parts = rawPath.split("/").filter(Boolean);
  if (parts.length >= 2 && ["missions", "projects", "messages", "ide"].includes(parts[0])) {
    return { path: `/${parts[0]}`, param: decodeURIComponent(parts[1]), query };
  }
  return { path: `/${parts[0] || "command"}`, query };
}

export function navigate(path: string): void {
  window.location.hash = `#${path}`;
}

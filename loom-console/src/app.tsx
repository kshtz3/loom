import { useEffect, useState } from "react";
import { api, setUnauthorizedHandler } from "./core/api-client.ts";
import { parseHash } from "./routes.ts";
import { setProjectId, setState, setToken, startEventStream, stopEventStream, useConsoleStore, type ProjectSummary } from "./core/store.ts";
import { AppShell } from "./shell/app-shell.tsx";
import { ApprovalsView } from "./views/approvals-view.tsx";
import { CommandCenterView } from "./views/command-center.tsx";
import { GitWorkbenchView } from "./views/git-workbench.tsx";
import { GovernanceView } from "./views/governance-view.tsx";
import { IdeWorkbenchView } from "./views/ide-workbench.tsx";
import { TasksBoardView } from "./views/tasks-board.tsx";
import { ProjectsView } from "./views/projects-view.tsx";
import { AgentsView } from "./views/agents-view.tsx";
import { OrchestratorView } from "./views/orchestrator-view.tsx";
import { MissionsView } from "./views/missions-view.tsx";
import {
  ActivityView,
  CredentialsView,
  MessagesView,
  SchedulerView,
  ScreenshotsView,
  SkillsView,
  TerminalView,
} from "./views/platform-views.tsx";
import { SettingsView } from "./views/settings-view.tsx";

function renderRoute(path: string, param?: string) {
  switch (path) {
    case "/projects":
      return <ProjectsView projectId={param} />;
    case "/approvals":
      return <ApprovalsView />;
    case "/governance":
      return <GovernanceView />;
    case "/orchestrator":
      return <OrchestratorView fixedProjectId={param} />;
    case "/missions":
      return <MissionsView />;
    case "/agents":
      return <AgentsView />;
    case "/tasks":
      return <TasksBoardView />;
    case "/ide":
      return <IdeWorkbenchView />;
    case "/git":
      return <GitWorkbenchView />;
    case "/terminal":
      return <TerminalView />;
    case "/screenshots":
      return <ScreenshotsView />;
    case "/credentials":
      return <CredentialsView />;
    case "/skills":
      return <SkillsView />;
    case "/scheduler":
      return <SchedulerView />;
    case "/messages":
      return <MessagesView />;
    case "/activity":
      return <ActivityView />;
    case "/settings":
      return <SettingsView />;
    case "/command":
    default:
      return <CommandCenterView />;
  }
}

export function App() {
  const { token, projectId } = useConsoleStore();
  const [route, setRoute] = useState(() => parseHash(window.location.hash));

  useEffect(() => {
    const onHash = () => setRoute(parseHash(window.location.hash));
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    if (route.path === "/projects" && route.param && route.param !== projectId) {
      setProjectId(route.param);
    }
  }, [route.path, route.param, projectId]);

  useEffect(() => {
    setUnauthorizedHandler(() => setToken(""));
    return () => setUnauthorizedHandler(null);
  }, []);

  useEffect(() => {
    if (!token) {
      stopEventStream();
      return;
    }
    startEventStream(projectId || undefined);
    return () => {
      stopEventStream();
    };
  }, [token, projectId]);

  useEffect(() => {
    if (!token) return;
    let active = true;
    const poll = async () => {
      try {
        const [health, projects] = await Promise.all([
          api.get<Record<string, unknown>>("/health").catch(() => null),
          api.get<ProjectSummary[]>("/api/projects").catch(() => []),
        ]);
        if (!active) return;
        setState({
          health,
          projects: Array.isArray(projects) ? projects : [],
        });
      } catch {
        // handled by api-client
      }
    };
    void poll();
    const id = setInterval(poll, 10000);
    return () => {
      active = false;
      clearInterval(id);
    };
  }, [token]);

  return <AppShell activePath={route.path}>{renderRoute(route.path, route.param)}</AppShell>;
}

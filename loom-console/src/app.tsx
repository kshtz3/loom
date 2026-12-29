import { useCallback, useEffect, useState } from "react";
import { api, setUnauthorizedHandler } from "./core/api-client.ts";
import { getRouteMeta, parseHash } from "./routes.ts";
import {
  isAuthenticated,
  restoreDesktopSession,
  setProjectId,
  setState,
  setToken,
  startEventStream,
  stopEventStream,
  useConsoleStore,
  type ProjectSummary,
} from "./core/store.ts";
import { isDesktopApp } from "./core/desktop-bridge.ts";
import { openRouteTab, updateStatusMeta } from "./core/workbench-store.ts";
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
import { SettingsModal } from "./views/settings-modal.tsx";
import { ExtensionsDrawer } from "./views/extensions-drawer.tsx";
import { BrowserPreviewPane } from "./workbench/browser-preview-pane.tsx";

export function renderRouteView(path: string, param?: string) {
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
    case "/browser":
      return <BrowserPreviewPane />;
    case "/extensions":
      return <ExtensionsDrawer selectedExtensionId={param} />;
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
  const store = useConsoleStore();
  const authed = isAuthenticated(store);
  const [route, setRoute] = useState(() => parseHash(window.location.hash));

  useEffect(() => {
    const onHash = () => setRoute(parseHash(window.location.hash));
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    if (route.path === "/settings") {
      window.dispatchEvent(new CustomEvent("loom:open-settings", { detail: { category: "editor" } }));
      return;
    }
    const meta = getRouteMeta(route.path);
    openRouteTab(route.path, meta.label, route.param);
  }, [route.path, route.param]);

  useEffect(() => {
    if (route.path === "/projects" && route.param && route.param !== store.projectId) {
      setProjectId(route.param);
    }
  }, [route.path, route.param, store.projectId]);

  useEffect(() => {
    setUnauthorizedHandler(() => setToken(""));
    if (isDesktopApp()) {
      void restoreDesktopSession();
    }
    return () => setUnauthorizedHandler(null);
  }, []);

  useEffect(() => {
    if (!authed) {
      stopEventStream();
      return;
    }
    startEventStream(store.projectId || undefined);
    return () => {
      stopEventStream();
    };
  }, [authed, store.projectId]);

  useEffect(() => {
    if (!authed) return;
    let active = true;
    const poll = async () => {
      try {
        const [health, projects, orchStatus] = await Promise.all([
          api
            .get<Record<string, unknown>>("/api/system/status")
            .catch(() => api.get<Record<string, unknown>>("/health").catch(() => null)),
          api.get<ProjectSummary[]>("/api/projects").catch(() => []),
          api.get<{
            model?: string;
            capacity?: {
              sandbox_in_use?: number;
              sandbox_free?: number;
              sandbox_capacity?: number;
            };
          }>("/api/orchestrator/status").catch(() => null),
        ]);
        if (!active) return;
        setState({
          health,
          projects: Array.isArray(projects) ? projects : [],
        });
        if (orchStatus) {
          const cap = orchStatus.capacity;
          updateStatusMeta({
            activeModel: orchStatus.model || "-",
            sandboxInUse: Number(cap?.sandbox_in_use ?? 0),
            sandboxFree: Number(cap?.sandbox_free ?? 0),
            sandboxCapacity: Number(cap?.sandbox_capacity ?? 0),
          });
        }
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
  }, [authed]);

  const routeRenderer = useCallback(
    (path: string, param?: string) => renderRouteView(path, param),
    [],
  );

  return (
    <>
      <AppShell activePath={route.path} renderRoute={routeRenderer}>
        {renderRouteView(route.path, route.param)}
      </AppShell>
      <SettingsModal />
    </>
  );
}

import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  Minus,
  PanelBottom,
  PanelLeft,
  PanelRight,
  Search,
  Settings,
  ShieldAlert,
  Square,
  X,
} from "lucide-react";
import { api } from "../core/api-client.ts";
import {
  desktopLoginSession,
  isDesktopApp,
  windowClose,
  windowIsMaximized,
  windowMinimize,
  windowStartDragging,
  windowToggleMaximize,
} from "../core/desktop-bridge.ts";
import {
  isAuthenticated,
  pushToast,
  setDesktopAuthenticated,
  setProjectId,
  setState,
  setToken,
  useConsoleStore,
} from "../core/store.ts";
import {
  addPtyTab,
  closeWorkbenchTab,
  createWorkbenchKeyHandler,
  openFileAndNavigateBack,
  openFileAndNavigateForward,
  selectActivitySection,
  setBottomTab,
  setRightTab,
  toggleBottomPanel,
  toggleFileTabReadOnly,
  toggleLeftPanel,
  toggleRightPanel,
  useWorkbenchStore,
} from "../core/workbench-store.ts";
import { navigate } from "../routes.ts";
import { SearchableSelect } from "../ui/searchable-select.tsx";
import { Modal, ToastStack, focusOnMount } from "../ui/shared.tsx";
import { ActivityBar } from "../workbench/activity-bar.tsx";
import { BottomDrawer } from "../workbench/bottom-drawer.tsx";
import { CenterWorkbench } from "../workbench/center-workbench.tsx";
import { LeftSidebar } from "../workbench/left-sidebar.tsx";
import { RightDock } from "../workbench/right-dock.tsx";
import { StatusBar } from "../workbench/status-bar.tsx";
import { CommandPalette } from "./command-palette.tsx";

interface MenuEntry {
  id: string;
  label: string;
  shortcut?: string;
  action: () => void;
}

interface MenuSpec {
  id: string;
  label: string;
  items: MenuEntry[];
}

function AideBrandMark() {
  return (
    <svg className="wb-brand-logo" viewBox="0 0 32 32" aria-hidden="true">
      <defs>
        <linearGradient id="aide-tb-grad" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#1E293B" />
          <stop offset="0.55" stopColor="#4F46E5" />
          <stop offset="1" stopColor="#6E7BF2" />
        </linearGradient>
      </defs>
      <rect width="32" height="32" rx="8" fill="url(#aide-tb-grad)" stroke="#9AA5FA" strokeOpacity="0.45" strokeWidth="1" />
      <path d="M9.5 22.5L16 8.5l6.5 14" stroke="#F8FAFC" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" fill="none" />
      <path d="M12.2 17.5h7.6" stroke="#C7D2FE" strokeWidth="2" strokeLinecap="round" fill="none" />
      <circle cx="16" cy="12.5" r="1.8" fill="#A5B4FC" />
    </svg>
  );
}

function AutonomyModeToggle({ projectId, enabled }: { projectId?: string; enabled: boolean }) {
  const [mode, setMode] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!projectId || !enabled) {
      setMode(null);
      return;
    }
    (async () => {
      try {
        const res = await api.get<{ autonomy_mode?: string }>(
          `/api/projects/${encodeURIComponent(projectId)}`,
        );
        if (res?.autonomy_mode) setMode(res.autonomy_mode);
      } catch {
        // Mode displays empty until fetched.
      }
    })();
  }, [projectId, enabled]);

  const MODES: { value: string; label: string }[] = [
    { value: "manual", label: "Manual" },
    { value: "assisted", label: "Assisted" },
    { value: "supervised_autonomous", label: "Supervised Autonomous" },
    { value: "autonomous_within_policy", label: "Autonomous Within Policy" },
  ];

  const setModeAction = async (next: string) => {
    if (!projectId) return;
    setBusy(true);
    try {
      await api.patch(`/api/projects/${encodeURIComponent(projectId)}/autonomy-mode`, {
        autonomy_mode: next,
      });
      setMode(next);
      pushToast(`Autonomy mode set to ${next.replace(/_/g, " ")}`, "good");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to set autonomy mode", "bad");
    } finally {
      setBusy(false);
    }
  };

  if (!projectId) return null;

  return (
    <div className="autonomy-toggle wb-tb-autonomy">
      <span
        className={`autonomy-dot ${mode === "autonomous_within_policy" ? "good" : mode === "supervised_autonomous" ? "warn" : "muted"}`}
      />
      <select
        className="autonomy-select wb-tb-autonomy-select"
        aria-label="Autonomy mode"
        value={mode || ""}
        disabled={busy}
        onChange={(e) => void setModeAction(e.target.value)}
      >
        {MODES.map((m) => (
          <option key={m.value} value={m.value}>{m.label}</option>
        ))}
      </select>
    </div>
  );
}

function SystemStatusPill({ health }: { health: Record<string, unknown> | null }) {
  const [open, setOpen] = useState(false);
  if (!health) {
    return (
      <div className="pills wb-tb-pills" aria-live="polite">
        <span className="pill wb-tb-pill">
          <span className="dot" />
          Connecting...
        </span>
      </div>
    );
  }

  const apiOk = health.status === "ok" || health.ok === true;
  const dbOk = health.db !== false;
  const ollamaOk = health.ollama === true || health.ollama === "ok";
  const runnerCount = Number(health.runners_online ?? 0);
  const healthy = apiOk && dbOk;
  const tone = !healthy ? "bad" : ollamaOk && runnerCount > 0 ? "good" : "warn";
  const summary = !healthy ? "Degraded" : "Healthy";
  const breakdown = `API: ${apiOk ? "OK" : "Down"} | DB: ${dbOk ? "OK" : "Err"} | Ollama: ${ollamaOk ? "OK" : "Offline"} | Runners: ${runnerCount}`;

  return (
    <div className="pills wb-tb-pills status-wrap" aria-live="polite">
      <button
        type="button"
        className={`pill wb-tb-pill ${tone}`}
        title={breakdown}
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        <span className={`dot ${tone}`} />
        <span>System:</span>
        <strong>{summary}</strong>
      </button>
      {open ? (
        <div className="status-popover" role="status">
          <div className="status-row"><span>API</span><strong>{apiOk ? "OK" : "Down"}</strong></div>
          <div className="status-row"><span>Database</span><strong>{dbOk ? "OK" : "Err"}</strong></div>
          <div className="status-row"><span>Ollama</span><strong>{ollamaOk ? "OK" : "Offline"}</strong></div>
          <div className="status-row"><span>Runners</span><strong>{runnerCount}</strong></div>
        </div>
      ) : null}
    </div>
  );
}

export interface AppShellProps {
  activePath: string;
  children: ReactNode;
  renderRoute?: (path: string, param?: string) => ReactNode;
}

export function AppShell({ activePath, children, renderRoute }: AppShellProps) {
  const store = useConsoleStore();
  const {
    leftOpen,
    bottomOpen,
    rightOpen,
    tabs,
    activeTabId,
    localWorkspaceName,
  } = useWorkbenchStore();
  const [serverInput, setServerInput] = useState(store.serverUrl || "http://127.0.0.1:7060");
  const [loginInput, setLoginInput] = useState("");
  const [loginBusy, setLoginBusy] = useState(false);
  const [estopModal, setEstopModal] = useState(false);
  const [estopBusy, setEstopBusy] = useState(false);
  const [openMenu, setOpenMenu] = useState<string | null>(null);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  const [maximized, setMaximized] = useState(false);
  const menuRef = useRef<HTMLDivElement | null>(null);

  const authed = isAuthenticated(store);
  const desktop = isDesktopApp();
  const activeProject = store.projects.find((p) => p.id === store.projectId);
  const activeTab = tabs.find((t) => t.id === activeTabId) || tabs[0];
  const workspaceTitle = localWorkspaceName || activeProject?.name || "All workspaces";

  useEffect(() => {
    const keyHandler = createWorkbenchKeyHandler(() => {
      window.dispatchEvent(new CustomEvent("aide:save-active-tab"));
    });
    window.addEventListener("keydown", keyHandler);
    return () => window.removeEventListener("keydown", keyHandler);
  }, []);

  useEffect(() => {
    if (!desktop) return;
    void windowIsMaximized().then(setMaximized);
  }, [desktop]);

  useEffect(() => {
    if (!openMenu) return;
    const onDocClick = (ev: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(ev.target as Node)) {
        setOpenMenu(null);
      }
    };
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") setOpenMenu(null);
    };
    document.addEventListener("mousedown", onDocClick);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDocClick);
      window.removeEventListener("keydown", onKey);
    };
  }, [openMenu]);

  const dispatchSave = () => {
    window.dispatchEvent(new CustomEvent("aide:save-active-tab"));
  };

  const menus: MenuSpec[] = [
    {
      id: "file",
      label: "File",
      items: [
        {
          id: "open-folder",
          label: "Open Folder...",
          action: () => {
            selectActivitySection("explorer");
            setTimeout(() => window.dispatchEvent(new CustomEvent("aide:open-folder")), 0);
          },
        },
        {
          id: "new-file",
          label: "New File",
          action: () => {
            selectActivitySection("explorer");
            setTimeout(() => window.dispatchEvent(new CustomEvent("aide:explorer-new-file")), 0);
          },
        },
        { id: "save", label: "Save", shortcut: "Ctrl+S", action: dispatchSave },
        {
          id: "close-tab",
          label: "Close Active Tab",
          action: () => closeWorkbenchTab(activeTabId),
        },
      ],
    },
    {
      id: "edit",
      label: "Edit",
      items: [
        {
          id: "toggle-readonly",
          label: activeTab?.readOnly ? "Enable Editing" : "Lock Read-only",
          action: () => {
            if (activeTab?.kind === "file") toggleFileTabReadOnly(activeTab.id);
          },
        },
        {
          id: "copy-path",
          label: "Copy Active Path",
          action: () => {
            if (activeTab?.path && navigator.clipboard?.writeText) {
              void navigator.clipboard.writeText(activeTab.path);
              pushToast(`Copied ${activeTab.path}`, "good");
            }
          },
        },
        {
          id: "palette-edit",
          label: "Command Palette...",
          shortcut: "Ctrl+K",
          action: () => setState({ paletteOpen: true }),
        },
      ],
    },
    {
      id: "view",
      label: "View",
      items: [
        { id: "cmd-palette", label: "Command Palette...", shortcut: "Ctrl+K", action: () => setState({ paletteOpen: true }) },
        { id: "toggle-left", label: "Toggle Left Sidebar", shortcut: "Ctrl+B", action: toggleLeftPanel },
        { id: "toggle-bottom", label: "Toggle Bottom Panel", shortcut: "Ctrl+J", action: toggleBottomPanel },
        { id: "toggle-right", label: "Toggle AI Chat", shortcut: "Ctrl+Alt+B", action: toggleRightPanel },
        { id: "open-explorer", label: "Explorer", action: () => selectActivitySection("explorer") },
        { id: "open-topology", label: "Swarm Topology", action: () => setRightTab("topology", true) },
      ],
    },
    {
      id: "go",
      label: "Go",
      items: [
        { id: "go-back", label: "Back", action: openFileAndNavigateBack },
        { id: "go-fwd", label: "Forward", action: openFileAndNavigateForward },
        { id: "go-command", label: "Command Center", action: () => navigate("/command") },
        { id: "go-projects", label: "Project Autopilot", action: () => navigate("/projects") },
        { id: "go-approvals", label: "Approvals & Evidence", action: () => navigate("/approvals") },
        { id: "go-governance", label: "Governance & Cells", action: () => navigate("/governance") },
      ],
    },
    {
      id: "run",
      label: "Run",
      items: [
        { id: "run-ledger", label: "Proof Ledger", action: () => setBottomTab("ledger", true) },
        { id: "run-problems", label: "Problems", action: () => setBottomTab("problems", true) },
        { id: "run-logs", label: "Sandbox Logs", action: () => setBottomTab("sandbox", true) },
        { id: "run-trajectory", label: "Agent Trajectory", action: () => setRightTab("trajectory", true) },
      ],
    },
    {
      id: "terminal",
      label: "Terminal",
      items: [
        {
          id: "term-new",
          label: "New Terminal",
          action: () => {
            addPtyTab();
            setBottomTab("pty", true);
          },
        },
        { id: "term-open", label: "Toggle Terminal", shortcut: "Ctrl+J", action: () => setBottomTab("pty", true) },
        { id: "term-admin", label: "Elevated Terminal...", action: () => setBottomTab("pty", true) },
      ],
    },
    {
      id: "help",
      label: "Help",
      items: [
        { id: "help-shortcuts", label: "Keyboard Shortcuts", action: () => setShortcutsOpen(true) },
        { id: "help-theme", label: "Theme & Appearance...", action: () => navigate("/governance") },
        { id: "help-palette", label: "Search Commands...", shortcut: "Ctrl+K", action: () => setState({ paletteOpen: true }) },
      ],
    },
  ];

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    const raw = loginInput.trim();
    if (!raw) return;
    setLoginBusy(true);
    try {
      if (desktop) {
        const info = await desktopLoginSession(serverInput.trim() || "http://127.0.0.1:7060", raw);
        setDesktopAuthenticated(info.authenticated, info.server_url);
        await api.get("/api/projects");
        pushToast("Signed in to AIDE", "good");
        setLoginInput("");
        return;
      }
      let tokenToUse = raw;
      try {
        const res = await api.post<{ access_token?: string }>("/api/auth/login", { password: raw });
        if (res?.access_token) tokenToUse = res.access_token;
      } catch (loginErr) {
        if (!raw.startsWith("eyJ")) throw loginErr;
      }
      setToken(tokenToUse);
      await api.get("/api/projects");
      pushToast("Signed in to AIDE", "good");
      setLoginInput("");
    } catch (err) {
      setToken("");
      pushToast(err instanceof Error ? err.message : "Invalid token or password", "bad");
    } finally {
      setLoginBusy(false);
    }
  };

  const toggleEstop = async () => {
    setEstopBusy(true);
    try {
      if (store.estopActive) {
        await api.post("/api/kill-switches/release", { scope: "platform" });
        setState({ estopActive: false });
        pushToast("Emergency stop released", "good");
      } else {
        await api.post("/api/kill-switches", {
          scope: "platform",
          mode: "stop",
          reason: "Operator emergency stop",
        });
        setState({ estopActive: true });
        pushToast("Emergency stop activated", "bad");
      }
      setEstopModal(false);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Kill switch failed", "bad");
    } finally {
      setEstopBusy(false);
    }
  };

  const onDragMouseDown = (ev: React.MouseEvent<HTMLElement>) => {
    if (!desktop || ev.button !== 0) return;
    const target = ev.target as HTMLElement;
    if (target.dataset.tauriDragRegion === "true") {
      void windowStartDragging();
    }
  };

  const onToggleMaximize = async () => {
    await windowToggleMaximize();
    setMaximized(await windowIsMaximized());
  };

  const gridClass = [
    "wb-ide-shell",
    leftOpen ? "wb-left-open" : "wb-left-closed",
    rightOpen ? "wb-right-open" : "wb-right-closed",
    bottomOpen ? "wb-bottom-open" : "wb-bottom-closed",
  ].join(" ");

  return (
    <div className={gridClass}>
      {store.navOpen ? (
        <div
          className="sidebar-backdrop"
          aria-hidden="true"
          onClick={() => setState({ navOpen: false })}
        />
      ) : null}

      <header
        className="topbar wb-topbar wb-titlebar glass"
        data-tauri-drag-region="true"
        onMouseDown={onDragMouseDown}
      >
        <div className="wb-titlebar-left">
          <div className="wb-tb-brand" title={`AIDE IDE ${store.version}`}>
            <AideBrandMark />
            <span className="wb-brand-name">AIDE IDE</span>
          </div>

          <div className="wb-menubar" role="menubar" aria-label="IDE Menu Bar" ref={menuRef}>
            {menus.map((menu) => {
              const isOpen = openMenu === menu.id;
              return (
                <div key={menu.id} className="wb-menu-wrap">
                  <button
                    type="button"
                    role="menuitem"
                    aria-haspopup="menu"
                    aria-expanded={isOpen}
                    className={`wb-menu-trigger ${isOpen ? "open" : ""}`}
                    onClick={() => setOpenMenu(isOpen ? null : menu.id)}
                    onMouseEnter={() => {
                      if (openMenu && openMenu !== menu.id) setOpenMenu(menu.id);
                    }}
                  >
                    {menu.label}
                  </button>
                  {isOpen ? (
                    <div className="wb-menu-dropdown" role="menu" aria-label={`${menu.label} menu`}>
                      {menu.items.map((item) => (
                        <button
                          key={item.id}
                          type="button"
                          role="menuitem"
                          className="wb-menu-item"
                          onClick={() => {
                            setOpenMenu(null);
                            item.action();
                          }}
                        >
                          <span>{item.label}</span>
                          {item.shortcut ? <span className="wb-menu-kbd">{item.shortcut}</span> : null}
                        </button>
                      ))}
                    </div>
                  ) : null}
                </div>
              );
            })}
          </div>
        </div>

        <div className="wb-titlebar-center" data-tauri-drag-region="true">
          <div className="project-switch wb-tb-project">
            <SearchableSelect
              ariaLabel="Project context"
              value={store.projectId}
              onChange={(val) => setProjectId(val)}
              options={[
                { value: "", label: "All workspaces", subtitle: "Combined control plane" },
                ...store.projects.map((p) => ({
                  value: p.id,
                  label: p.name,
                  subtitle: p.root_path,
                })),
              ]}
            />
          </div>
          <button
            className="cmd-trigger wb-cmd-trigger"
            type="button"
            onClick={() => setState({ paletteOpen: true })}
            title={`${workspaceTitle} (Workspace) - ${activeTab?.title || "Command Center"}`}
          >
            <Search size={12} aria-hidden="true" />
            <span className="wb-cmd-label">
              {`Search or jump... (${workspaceTitle})`}
            </span>
            <span className="kbd wb-tb-kbd">Ctrl+K</span>
          </button>
        </div>

        <div className="wb-titlebar-right">
          <AutonomyModeToggle projectId={store.projectId || undefined} enabled={authed} />
          <SystemStatusPill health={store.health} />
          <span
            className={`pill wb-tb-pill wb-tb-sse ${store.sseConnected ? "good" : ""}`}
            title={store.sseConnected ? "Authenticated SSE event stream active" : "Polling fallback active"}
          >
            <span className={`dot ${store.sseConnected ? "good pulse" : "warn"}`} />
            <span>{store.sseConnected ? "SSE: Live" : "SSE: Polling"}</span>
          </span>

          <div className="wb-tb-toggles">
            <button
              className={`wb-tb-icon-btn ${leftOpen ? "active" : ""}`}
              type="button"
              aria-label={leftOpen ? "Collapse navigation" : "Expand navigation"}
              aria-expanded={leftOpen}
              title="Toggle Left Sidebar (Ctrl+B)"
              onClick={() => {
                if (typeof window !== "undefined" && window.innerWidth < 900) {
                  setState({ navOpen: !store.navOpen });
                } else {
                  toggleLeftPanel();
                }
              }}
            >
              <PanelLeft size={14} />
            </button>
            <button
              type="button"
              className={`wb-tb-icon-btn ${bottomOpen ? "active" : ""}`}
              aria-label="Toggle terminal and ledger drawer"
              aria-pressed={bottomOpen}
              title="Toggle Bottom Panel (Ctrl+J)"
              onClick={toggleBottomPanel}
            >
              <PanelBottom size={14} />
            </button>
            <button
              type="button"
              className={`wb-tb-icon-btn ${rightOpen ? "active" : ""}`}
              aria-label="Toggle AIDE Orchestrator dock"
              aria-pressed={rightOpen}
              title="Toggle AI Chat (Ctrl+Alt+B)"
              onClick={toggleRightPanel}
            >
              <PanelRight size={14} />
            </button>
            <button
              type="button"
              className="wb-tb-icon-btn"
              aria-label="Open governance settings"
              title="Governance & Settings"
              onClick={() => navigate("/governance")}
            >
              <Settings size={14} />
            </button>
          </div>

          <button
            className={store.estopActive ? "btn danger-outline on wb-tb-estop" : "btn ghost small wb-tb-estop"}
            type="button"
            onClick={() => setEstopModal(true)}
          >
            <ShieldAlert size={13} />
            <span>{store.estopActive ? "Release stop" : "Emergency stop"}</span>
          </button>

          {desktop ? (
            <div className="wb-win-controls" aria-label="Window controls">
              <button
                type="button"
                className="wb-win-btn"
                aria-label="Minimize window"
                title="Minimize"
                onClick={() => void windowMinimize()}
              >
                <Minus size={13} />
              </button>
              <button
                type="button"
                className="wb-win-btn"
                aria-label={maximized ? "Restore window" : "Maximize window"}
                title={maximized ? "Restore" : "Maximize"}
                onClick={() => void onToggleMaximize()}
              >
                <Square size={11} />
              </button>
              <button
                type="button"
                className="wb-win-btn wb-win-close"
                aria-label="Close window"
                title="Close"
                onClick={() => void windowClose()}
              >
                <X size={13} />
              </button>
            </div>
          ) : null}
        </div>
      </header>

      {store.estopActive ? (
        <div className="banner danger wb-banner">
          Emergency stop is active. Dispatch, claims, spawns and model calls are refused.
        </div>
      ) : null}

      <div className="wb-body">
        <ActivityBar />
        <LeftSidebar activePath={activePath} />
        <div className="wb-center-col">
          <CenterWorkbench activePath={activePath} renderRoute={renderRoute}>
            {children}
          </CenterWorkbench>
          <BottomDrawer />
        </div>
        <RightDock />
      </div>

      <StatusBar />

      {store.needsLogin ? (
        <Modal title="Sign in to AIDE" onClose={() => {}}>
          <form className="form" onSubmit={handleLogin}>
            {desktop ? (
              <label className="field">
                <span>AIDE Server URL</span>
                <input
                  type="url"
                  value={serverInput}
                  onChange={(e) => setServerInput(e.target.value)}
                  placeholder="http://127.0.0.1:7060"
                />
              </label>
            ) : null}
            <label className="field">
              <span>{desktop ? "Operator Password or API Token" : "API / Operator Token"}</span>
              <input
                type="password"
                value={loginInput}
                onChange={(e) => setLoginInput(e.target.value)}
                placeholder="Paste LOOM_API_TOKEN"
                ref={focusOnMount}
              />
            </label>
            <div className="row end">
              <button className="btn primary" type="submit" disabled={loginBusy}>
                {loginBusy ? "Verifying..." : "Connect"}
              </button>
            </div>
          </form>
        </Modal>
      ) : null}

      {estopModal ? (
        <Modal
          title={store.estopActive ? "Release Emergency Stop" : "Activate Emergency Stop"}
          onClose={() => setEstopModal(false)}
        >
          <div className="form">
            <p className="muted">
              {store.estopActive
                ? "Resumes dispatch, agent claims, sub-agent spawns, and model calls across the platform."
                : "Immediately halts all agent dispatch, claims, spawns, and model calls across all workspaces."}
            </p>
            <div className="row end">
              <button className="btn ghost" type="button" onClick={() => setEstopModal(false)}>
                Cancel
              </button>
              <button className="btn danger" type="button" disabled={estopBusy} onClick={toggleEstop}>
                {estopBusy ? "Applying..." : store.estopActive ? "Release" : "Stop All"}
              </button>
            </div>
          </div>
        </Modal>
      ) : null}

      {shortcutsOpen ? (
        <Modal title="Keyboard Shortcuts" onClose={() => setShortcutsOpen(false)}>
          <div className="wb-shortcuts-grid">
            <div className="wb-shortcut-row"><span>Command Palette</span><span className="kbd">Ctrl+K</span></div>
            <div className="wb-shortcut-row"><span>Toggle Left Sidebar</span><span className="kbd">Ctrl+B</span></div>
            <div className="wb-shortcut-row"><span>Toggle Bottom Panel</span><span className="kbd">Ctrl+J</span></div>
            <div className="wb-shortcut-row"><span>Toggle AI Chat Dock</span><span className="kbd">Ctrl+Alt+B</span></div>
            <div className="wb-shortcut-row"><span>Save Active File</span><span className="kbd">Ctrl+S</span></div>
          </div>
        </Modal>
      ) : null}

      <CommandPalette />
      <ToastStack toasts={store.toasts} />
    </div>
  );
}

export function useHashRoute(): { path: string; param?: string; query: URLSearchParams } {
  return { path: "/command", query: new URLSearchParams() };
}

export { navigate };

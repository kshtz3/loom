import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  Menu,
  Minus,
  Search,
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
  pushToast,
  setDesktopAuthenticated,
  setProjectId,
  setState,
  setToken,
  useConsoleStore,
} from "../core/store.ts";
import {
  DEFAULT_BOTTOM_HEIGHT,
  DEFAULT_LEFT_WIDTH,
  DEFAULT_RIGHT_WIDTH,
  MAX_BOTTOM_HEIGHT,
  MAX_LEFT_WIDTH,
  MAX_RIGHT_WIDTH,
  MIN_BOTTOM_HEIGHT,
  MIN_LEFT_WIDTH,
  MIN_RIGHT_WIDTH,
  addPtyTab,
  closeWorkbenchTab,
  createWorkbenchKeyHandler,
  openFileAndNavigateBack,
  openFileAndNavigateForward,
  resetWorkbenchLayout,
  selectActivitySection,
  setBottomHeight,
  setBottomTab,
  setLeftWidth,
  setRightTab,
  setRightWidth,
  toggleFileTabReadOnly,
  useWorkbenchStore,
} from "../core/workbench-store.ts";
import { navigate } from "../routes.ts";
import { SearchableSelect } from "../ui/searchable-select.tsx";
import { Modal, ToastStack, focusOnMount } from "../ui/shared.tsx";
import { ActivityBar } from "../workbench/activity-bar.tsx";
import { BottomDrawer } from "../workbench/bottom-drawer.tsx";
import { CenterWorkbench } from "../workbench/center-workbench.tsx";
import { LeftSidebar } from "../workbench/left-sidebar.tsx";
import { ResizeHandle } from "../workbench/resize-handle.tsx";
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
  return <img className="wb-brand-logo" src="/favicon.png" alt="Loom" />;
}

function SystemStatusPill({ health }: { health: Record<string, unknown> | null }) {
  const [open, setOpen] = useState(false);
  if (!health) {
    return (
      <div className="pills wb-tb-pills status-wrap" aria-live="polite">
        <span
          className="wb-status-dot-btn connecting"
          role="status"
          aria-label="Connecting..."
          title="Connecting to system health..."
        >
          <span className="wb-status-dot connecting" aria-hidden="true" />
          <span className="wb-sr-only">Connecting...</span>
        </span>
      </div>
    );
  }

  const apiOk = health.status === "ok" || health.ok === true || health.database === true;
  const dbOk = health.db !== false && health.database !== false;
  const ollamaRaw = health.ollama as { reachable?: boolean } | boolean | string | undefined;
  const ollamaOk =
    ollamaRaw === true ||
    ollamaRaw === "ok" ||
    (typeof ollamaRaw === "object" && ollamaRaw !== null && ollamaRaw.reachable === true);
  const runnerCount = Number(
    health.runners_online ?? (Array.isArray(health.runners) ? health.runners.length : 0),
  );
  const healthy = apiOk && dbOk;
  const tone = !healthy ? "bad" : ollamaOk ? "good" : "warn";
  const summary = !healthy ? "Degraded" : "Healthy";
  const breakdown = `System: ${summary}. API: ${apiOk ? "OK" : "Down"} | DB: ${dbOk ? "OK" : "Err"} | Ollama: ${ollamaOk ? "OK" : "Offline"} | Runners: ${runnerCount}`;

  return (
    <div className="pills wb-tb-pills status-wrap" aria-live="polite">
      <button
        type="button"
        className={`wb-status-dot-btn ${tone}`}
        aria-label={breakdown}
        title={breakdown}
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        <span className={`wb-status-dot ${tone}`} aria-hidden="true" />
      </button>
      {open ? (
        <div className="status-popover" role="status">
          <div className="status-row"><span>System</span><strong>{summary}</strong></div>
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
    leftWidth,
    rightWidth,
    bottomHeight,
    tabs,
    activeTabId,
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

  const desktop = isDesktopApp();
  const activeTab = tabs.find((t) => t.id === activeTabId) || tabs[0];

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
    const css = `:root { --wb-left-w: ${leftWidth}px; --wb-right-w: ${rightWidth}px; --wb-bottom-h: ${bottomHeight}px; }`;
    if (typeof document === "undefined") return;
    const sheetId = "aide-wb-layout-vars";
    let tag = document.getElementById(sheetId) as HTMLStyleElement | null;
    if (!tag) {
      tag = document.createElement("style");
      tag.id = sheetId;
      document.head.appendChild(tag);
    }
    tag.textContent = css;
  }, [leftWidth, rightWidth, bottomHeight]);

  useEffect(() => {
    const onReset = () => resetWorkbenchLayout();
    const onShortcuts = () => setShortcutsOpen(true);
    window.addEventListener("aide:reset-layout", onReset);
    window.addEventListener("aide:open-shortcuts", onShortcuts);
    return () => {
      window.removeEventListener("aide:reset-layout", onReset);
      window.removeEventListener("aide:open-shortcuts", onShortcuts);
    };
  }, []);

  useEffect(() => {
    const onGlobalCtx = (ev: MouseEvent) => {
      if (ev.defaultPrevented) return;
      const target = ev.target as HTMLElement | null;
      if (target && (target.closest("input, textarea, [contenteditable='true']"))) return;
      ev.preventDefault();
    };
    document.addEventListener("contextmenu", onGlobalCtx);
    return () => document.removeEventListener("contextmenu", onGlobalCtx);
  }, []);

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
          shortcut: "Ctrl+Shift+P",
          action: () => setState({ paletteOpen: true }),
        },
      ],
    },
    {
      id: "view",
      label: "View",
      items: [
        { id: "cmd-palette", label: "Command Palette...", shortcut: "Ctrl+Shift+P", action: () => setState({ paletteOpen: true }) },
        { id: "open-explorer", label: "Explorer", action: () => selectActivitySection("explorer") },
        { id: "open-topology", label: "Swarm Topology", action: () => setRightTab("topology", true) },
        {
          id: "open-settings",
          label: "Settings...",
          shortcut: "Ctrl+,",
          action: () => window.dispatchEvent(new CustomEvent("loom:open-settings")),
        },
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
          label: "New Integrated Terminal",
          action: () => {
            addPtyTab();
            setBottomTab("pty", true);
          },
        },
        { id: "term-open", label: "Toggle Integrated Terminal", shortcut: "Ctrl+J", action: () => setBottomTab("pty", true) },
        { id: "term-admin", label: "Elevated Terminal...", action: () => setBottomTab("pty", true) },
      ],
    },
    {
      id: "help",
      label: "Help",
      items: [
        { id: "help-shortcuts", label: "Keyboard Shortcuts", action: () => setShortcutsOpen(true) },
        {
          id: "help-theme",
          label: "Theme & Terminal Preferences...",
          action: () => window.dispatchEvent(new CustomEvent("loom:open-settings", { detail: { category: "terminal" } })),
        },
        {
          id: "help-settings",
          label: "Settings...",
          shortcut: "Ctrl+,",
          action: () => window.dispatchEvent(new CustomEvent("loom:open-settings")),
        },
        { id: "help-palette", label: "Search Commands...", shortcut: "Ctrl+Shift+P", action: () => setState({ paletteOpen: true }) },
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
        pushToast("Signed in to Loom", "good");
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
      pushToast("Signed in to Loom", "good");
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
        await api.post("/api/system/kill-switch/release", { scope: "platform" });
        setState({ estopActive: false });
        pushToast("Emergency stop released", "good");
      } else {
        await api.post("/api/system/kill-switch/activate", {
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
          <div className="wb-tb-brand" title={`Loom ${store.version}`}>
            <AideBrandMark />
            <span className="wb-brand-name">{desktop ? "Loom" : "Loom Command"}</span>
          </div>

          {desktop ? (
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
          ) : null}

          <div className="project-switch wb-tb-project wb-tb-workspace">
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
        </div>

        <div className="wb-titlebar-center" data-tauri-drag-region="true">
          <button
            className="wb-tb-icon-btn wb-tb-search-icon"
            type="button"
            aria-label="Search or run command (Ctrl+Shift+P)"
            title="Search or Command Palette (Ctrl+Shift+P)"
            onClick={() => setState({ paletteOpen: true })}
          >
            <Search size={14} aria-hidden="true" />
          </button>
        </div>

        <div className="wb-titlebar-right">
          {!desktop ? <SystemStatusPill health={store.health} /> : null}

          <button
            className="wb-tb-icon-btn wb-mobile-nav-btn"
            type="button"
            aria-label={store.navOpen ? "Close navigation" : "Open navigation"}
            aria-expanded={store.navOpen}
            title="Toggle navigation"
            onClick={() => setState({ navOpen: !store.navOpen })}
          >
            <Menu size={14} aria-hidden="true" />
          </button>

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
        {leftOpen ? (
          <ResizeHandle
            orientation="vertical"
            ariaLabel="Resize left sidebar"
            value={leftWidth}
            min={MIN_LEFT_WIDTH}
            max={MAX_LEFT_WIDTH}
            onChange={setLeftWidth}
            onReset={() => setLeftWidth(DEFAULT_LEFT_WIDTH)}
          />
        ) : null}
        <div className="wb-center-col">
          <CenterWorkbench activePath={activePath} renderRoute={renderRoute}>
            {children}
          </CenterWorkbench>
          {bottomOpen ? (
            <ResizeHandle
              orientation="horizontal"
              ariaLabel="Resize bottom drawer"
              value={bottomHeight}
              min={MIN_BOTTOM_HEIGHT}
              max={MAX_BOTTOM_HEIGHT}
              inverted
              onChange={setBottomHeight}
              onReset={() => setBottomHeight(DEFAULT_BOTTOM_HEIGHT)}
            />
          ) : null}
          <BottomDrawer />
        </div>
        {rightOpen ? (
          <ResizeHandle
            orientation="vertical"
            ariaLabel="Resize right AI dock"
            value={rightWidth}
            min={MIN_RIGHT_WIDTH}
            max={MAX_RIGHT_WIDTH}
            inverted
            onChange={setRightWidth}
            onReset={() => setRightWidth(DEFAULT_RIGHT_WIDTH)}
          />
        ) : null}
        <RightDock />
      </div>

      <StatusBar />

      {store.needsLogin ? (
        <Modal title="Sign in to Loom" onClose={() => {}}>
          <form className="form" onSubmit={handleLogin}>
            {desktop ? (
              <label className="field">
                <span>Loom Server URL</span>
                <input
                  type="url"
                  value={serverInput}
                  onChange={(e) => setServerInput(e.target.value)}
                  placeholder="http://127.0.0.1:7060"
                />
              </label>
            ) : null}
            <label className="field" htmlFor="loom-login-token">
              <span>{desktop ? "Operator Password or API Token" : "API / Operator Token"}</span>
              <input
                id="loom-login-token"
                name="token"
                type="password"
                autoComplete="off"
                value={loginInput}
                onChange={(e) => setLoginInput(e.target.value)}
                placeholder="Paste LOOM_API_TOKEN"
                ref={focusOnMount}
              />
            </label>
            <div className="row end">
              {desktop ? (
                <button
                  className="btn ghost"
                  type="button"
                  onClick={() => {
                    setState({ needsLogin: false });
                    pushToast("Opened in Local Offline IDE mode", "info");
                  }}
                >
                  Continue Offline
                </button>
              ) : null}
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
            <div className="wb-shortcut-row"><span>Command Palette</span><span className="kbd">Ctrl+Shift+P</span></div>
            <div className="wb-shortcut-row"><span>Quick Open</span><span className="kbd">Ctrl+K</span></div>
            <div className="wb-shortcut-row"><span>Open Settings</span><span className="kbd">Ctrl+,</span></div>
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

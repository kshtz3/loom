import { useEffect, useState, type ReactNode } from "react";
import { Menu, PanelBottom, PanelRight, Search, ShieldAlert } from "lucide-react";
import { api } from "../core/api-client.ts";
import { desktopLoginSession, isDesktopApp } from "../core/desktop-bridge.ts";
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
  toggleBottomPanel,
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
    <div className="autonomy-toggle">
      <span className="autonomy-label">Autonomy:</span>
      <select
        className="autonomy-select"
        aria-label="Autonomy mode"
        value={mode || ""}
        disabled={busy}
        onChange={(e) => void setModeAction(e.target.value)}
      >
        {MODES.map((m) => (
          <option key={m.value} value={m.value}>{m.label}</option>
        ))}
      </select>
      <span
        className={`autonomy-dot ${mode === "autonomous_within_policy" ? "good" : mode === "supervised_autonomous" ? "warn" : "muted"}`}
      />
    </div>
  );
}

function SystemStatusPill({ health }: { health: Record<string, unknown> | null }) {
  const [open, setOpen] = useState(false);
  if (!health) {
    return (
      <div className="pills" aria-live="polite">
        <span className="pill">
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
    <div className="pills status-wrap" aria-live="polite">
      <button
        type="button"
        className={`pill ${tone}`}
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
  const { leftOpen, bottomOpen, rightOpen } = useWorkbenchStore();
  const [serverInput, setServerInput] = useState(store.serverUrl || "http://127.0.0.1:7060");
  const [loginInput, setLoginInput] = useState("");
  const [loginBusy, setLoginBusy] = useState(false);
  const [estopModal, setEstopModal] = useState(false);
  const [estopBusy, setEstopBusy] = useState(false);
  const authed = isAuthenticated(store);
  const desktop = isDesktopApp();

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

      <header className="topbar wb-topbar glass">
        <button
          className="btn ghost small"
          type="button"
          aria-label={leftOpen ? "Collapse navigation" : "Expand navigation"}
          aria-expanded={leftOpen}
          onClick={() => {
            if (typeof window !== "undefined" && window.innerWidth < 900) {
              setState({ navOpen: !store.navOpen });
            } else {
              toggleLeftPanel();
            }
          }}
        >
          <Menu size={16} />
        </button>
        <div className="project-switch">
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
          className="cmd-trigger"
          type="button"
          onClick={() => setState({ paletteOpen: true })}
        >
          <Search size={14} aria-hidden="true" />
          <span>Search or jump...</span>
          <span className="kbd">Ctrl+K</span>
        </button>
        <AutonomyModeToggle projectId={store.projectId || undefined} enabled={authed} />
        <SystemStatusPill health={store.health} />
        <span
          className={`pill ${store.sseConnected ? "good" : ""}`}
          title={store.sseConnected ? "Authenticated SSE event stream active" : "Polling fallback active"}
        >
          <span className={`dot ${store.sseConnected ? "good pulse" : "warn"}`} />
          <span>{store.sseConnected ? "SSE: Live" : "SSE: Polling"}</span>
        </span>
        <button
          type="button"
          className={`btn ghost small ${bottomOpen ? "active-toggle" : ""}`}
          aria-label="Toggle terminal and ledger drawer"
          aria-pressed={bottomOpen}
          onClick={toggleBottomPanel}
        >
          <PanelBottom size={15} />
        </button>
        <button
          type="button"
          className={`btn ghost small ${rightOpen ? "active-toggle" : ""}`}
          aria-label="Toggle AIDE Orchestrator dock"
          aria-pressed={rightOpen}
          onClick={toggleRightPanel}
        >
          <PanelRight size={15} />
        </button>
        <button
          className={store.estopActive ? "btn danger-outline on" : "btn ghost small"}
          type="button"
          onClick={() => setEstopModal(true)}
        >
          <ShieldAlert size={15} />
          <span>{store.estopActive ? "Release stop" : "Emergency stop"}</span>
        </button>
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

      <CommandPalette />
      <ToastStack toasts={store.toasts} />
    </div>
  );
}

export function useHashRoute(): { path: string; param?: string; query: URLSearchParams } {
  return { path: "/command", query: new URLSearchParams() };
}

export { navigate };

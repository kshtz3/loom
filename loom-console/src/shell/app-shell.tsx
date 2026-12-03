import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import {
  Activity, Bot, CheckSquare, Code2, Cpu, FolderGit2, FolderKanban,
  GitBranch, Image as ImageIcon, KeyRound, LayoutDashboard, Menu,
  MessageSquare, Search, Settings, ShieldAlert, ShieldCheck, SlidersHorizontal,
  Sparkles, Terminal, Timer,
} from "lucide-react";
import { NAV_GROUPS, ROUTES, navigate } from "../routes.ts";
import { api } from "../core/api-client.ts";
import {
  pushToast, setProjectId, setState, setToken, toggleSidebar, useConsoleStore,
} from "../core/store.ts";
import { SearchableSelect } from "../ui/searchable-select.tsx";
import { Modal, ToastStack, focusOnMount } from "../ui/shared.tsx";
import { CommandPalette } from "./command-palette.tsx";

const ICONS: Record<string, ReactNode> = {
  "/command": <LayoutDashboard size={16} />,
  "/projects": <FolderKanban size={16} />,
  "/approvals": <ShieldCheck size={16} />,
  "/governance": <SlidersHorizontal size={16} />,
  "/orchestrator": <Sparkles size={16} />,
  "/missions": <Cpu size={16} />,
  "/agents": <Bot size={16} />,
  "/tasks": <CheckSquare size={16} />,
  "/messages": <MessageSquare size={16} />,
  "/activity": <Activity size={16} />,
  "/ide": <Code2 size={16} />,
  "/git": <GitBranch size={16} />,
  "/terminal": <Terminal size={16} />,
  "/screenshots": <ImageIcon size={16} />,
  "/credentials": <KeyRound size={16} />,
  "/skills": <FolderGit2 size={16} />,
  "/scheduler": <Timer size={16} />,
  "/settings": <Settings size={16} />,
};

function AutonomyModeToggle({ projectId }: { projectId?: string }) {
  const [mode, setMode] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!projectId) {
      setMode(null);
      return;
    }
    (async () => {
      try {
        const res = await api.get<{ autonomy_mode?: string }>(`/api/projects/${encodeURIComponent(projectId)}`);
        if (res?.autonomy_mode) setMode(res.autonomy_mode);
      } catch {
        // ignore, mode will show as unknown
      }
    })();
  }, [projectId]);

  const MODES: { value: string; label: string; desc: string }[] = [
    { value: "manual", label: "Manual", desc: "No phase starts without explicit operator action" },
    { value: "assisted", label: "Assisted", desc: "Pauses on Medium and High risk" },
    { value: "supervised_autonomous", label: "Supervised Autonomous", desc: "Pauses for approval on Medium/High risk" },
    { value: "autonomous_within_policy", label: "Autonomous Within Policy", desc: "Pauses only on High risk or out-of-policy" },
  ];

  const setModeAction = async (next: string) => {
    setBusy(true);
    try {
      await api.patch(`/api/projects/${encodeURIComponent(projectId!)}/autonomy-mode`, {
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
        value={mode || ""}
        disabled={busy}
        onChange={(e) => void setModeAction(e.target.value)}
      >
        {MODES.map((m) => (
          <option key={m.value} value={m.value}>
            {m.label}
          </option>
        ))}
      </select>
      <span className={`autonomy-dot ${mode === "autonomous_within_policy" ? "good" : mode === "supervised_autonomous" ? "warn" : "muted"}`} />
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
          <div className="status-row">
            <span>API</span>
            <strong>{apiOk ? "OK" : "Down"}</strong>
          </div>
          <div className="status-row">
            <span>Database</span>
            <strong>{dbOk ? "OK" : "Err"}</strong>
          </div>
          <div className="status-row">
            <span>Ollama</span>
            <strong>{ollamaOk ? "OK" : "Offline"}</strong>
          </div>
          <div className="status-row">
            <span>Runners</span>
            <strong>{runnerCount}</strong>
          </div>
        </div>
      ) : null}
    </div>
  );
}

export function AppShell({
  activePath,
  children,
}: {
  activePath: string;
  children: ReactNode;
}) {
  const store = useConsoleStore();
  const [loginInput, setLoginInput] = useState("");
  const [loginBusy, setLoginBusy] = useState(false);
  const [estopModal, setEstopModal] = useState(false);
  const [estopBusy, setEstopBusy] = useState(false);

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    const raw = loginInput.trim();
    if (!raw) return;
    setLoginBusy(true);
    try {
      let tokenToUse = raw;
      try {
        const res = await api.post<{ access_token?: string }>("/api/auth/login", { password: raw });
        if (res?.access_token) {
          tokenToUse = res.access_token;
        }
      } catch (loginErr) {
        if (!raw.startsWith("eyJ")) {
          throw loginErr;
        }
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
        await api.post("/api/kill-switches/release", { scope: "platform" });
        setState({ estopActive: false });
        pushToast("Emergency stop released", "good");
      } else {
        await api.post("/api/kill-switches", { scope: "platform", mode: "stop", reason: "Operator emergency stop" });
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

  return (
    <div className={`app ${store.sidebarCollapsed ? "sidebar-collapsed" : ""}`}>
      {store.navOpen ? (
        <div
          className="sidebar-backdrop"
          aria-hidden="true"
          onClick={() => setState({ navOpen: false })}
        />
      ) : null}
      <aside className={`sidebar glass ${store.navOpen ? "open" : ""}`} aria-label="Primary">
        <div className="brand">
          <svg className="brand-logo" viewBox="0 0 32 32" aria-hidden="true">
            <defs>
              <linearGradient id="loom-logo-grad" x1="0" y1="0" x2="1" y2="1">
                <stop offset="0" stopColor="#24103D" />
                <stop offset="0.55" stopColor="#4B1E7A" />
                <stop offset="1" stopColor="#7038A5" />
              </linearGradient>
            </defs>
            <rect width="32" height="32" rx="8" fill="url(#loom-logo-grad)" stroke="#A56DE2" strokeOpacity="0.55" strokeWidth="1" />
            <path d="M9.5 8.5v14.5h14" stroke="#F3E8FF" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" fill="none" />
            <path d="M15 8.5c0 6.2 3.8 10 10 10" stroke="#D6B6F5" strokeWidth="2.1" strokeLinecap="round" fill="none" />
            <circle cx="17" cy="15" r="2.4" fill="#A56DE2" stroke="#F3E8FF" strokeWidth="0.9" />
          </svg>
          <div>
            <strong>Loom</strong>
            <small>{store.version}</small>
          </div>
        </div>
        <nav className="nav">
          {NAV_GROUPS.map((group) => {
            const groupRoutes = ROUTES.filter((r) => r.nav && r.group === group.id);
            if (groupRoutes.length === 0) return null;
            return (
              <div key={group.id} className="nav-group">
                <div className="nav-group-label">{group.label}</div>
                {groupRoutes.map((r) => (
                  <a
                    key={r.path}
                    href={`#${r.path}`}
                    title={r.label}
                    className={activePath === r.path ? "active" : ""}
                    onClick={() => setState({ navOpen: false })}
                  >
                    {ICONS[r.path] || null}
                    <span>{r.label}</span>
                  </a>
                ))}
              </div>
            );
          })}
        </nav>
      </aside>

      <div className="shell">
        <header className="topbar glass">
          <button
            className="btn ghost small"
            type="button"
            aria-label={store.sidebarCollapsed ? "Expand navigation" : "Collapse navigation"}
            aria-expanded={!store.sidebarCollapsed}
            onClick={() => {
              if (typeof window !== "undefined" && window.innerWidth < 900) {
                setState({ navOpen: !store.navOpen });
              } else {
                toggleSidebar();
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
          <AutonomyModeToggle projectId={store.projectId || undefined} />
          <SystemStatusPill health={store.health} />
          <span
            className={`pill ${store.sseConnected ? "good" : ""}`}
            title={store.sseConnected ? "Authenticated SSE event stream active" : "Polling fallback active"}
          >
            <span className={`dot ${store.sseConnected ? "good pulse" : "warn"}`} />
            <span>{store.sseConnected ? "SSE: Live" : "SSE: Polling"}</span>
          </span>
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
          <div className="banner danger">
            Emergency stop is active. Dispatch, claims, spawns and model calls are refused.
          </div>
        ) : null}

        <main id="main" tabIndex={-1}>
          {children}
        </main>
      </div>

      {store.needsLogin ? (
        <Modal title="Sign in to Loom" onClose={() => {}}>
          <form className="form" onSubmit={handleLogin}>
            <label className="field">
              <span>API / Operator Token</span>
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

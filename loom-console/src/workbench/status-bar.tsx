import { useEffect, useState } from "react";
import {
  Cpu,
  GitBranch,
  Palette,
  Radio,
  Settings,
  Shield,
  ShieldAlert,
} from "lucide-react";
import { api } from "../core/api-client.ts";
import { isDesktopApp } from "../core/desktop-bridge.ts";
import {
  THEME_OPTIONS,
  isAuthenticated,
  pushToast,
  setTheme,
  useConsoleStore,
} from "../core/store.ts";
import {
  setAiSettingsOpen,
  setBottomTab,
  setRightTab,
  useWorkbenchStore,
} from "../core/workbench-store.ts";
import { detectLanguage } from "../ui/monaco-code-pane.tsx";

const AUTONOMY_MODES: { value: string; label: string }[] = [
  { value: "manual", label: "Manual" },
  { value: "assisted", label: "Assisted" },
  { value: "supervised_autonomous", label: "Supervised" },
  { value: "autonomous_within_policy", label: "Autonomous" },
];

function AutonomyModeSelect({ projectId, enabled }: { projectId?: string; enabled: boolean }) {
  const [mode, setMode] = useState<string>("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!projectId || !enabled) {
      setMode("");
      return;
    }
    let cancelled = false;
    (async () => {
      try {
        const res = await api.get<{ autonomy_mode?: string }>(
          `/api/projects/${encodeURIComponent(projectId)}`,
        );
        if (!cancelled && res && typeof res === "object" && typeof res.autonomy_mode === "string") {
          setMode(res.autonomy_mode);
        }
      } catch {
        // Mode stays unset until fetched.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [projectId, enabled]);

  if (!projectId || !enabled) return null;

  const handleChange = async (next: string) => {
    if (!next) return;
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

  return (
    <div className="autonomy-toggle wb-tb-autonomy">
      <span
        className={`autonomy-dot ${mode === "autonomous_within_policy" ? "good" : mode === "supervised_autonomous" ? "warn" : "muted"}`}
        aria-hidden="true"
      />
      <select
        className="autonomy-select wb-tb-autonomy-select"
        aria-label="Autonomy mode"
        title="Project autonomy mode"
        value={mode}
        disabled={busy}
        onChange={(e) => void handleChange(e.target.value)}
      >
        {!mode ? <option value="">Autonomy...</option> : null}
        {AUTONOMY_MODES.map((m) => (
          <option key={m.value} value={m.value}>{m.label}</option>
        ))}
      </select>
    </div>
  );
}

export function StatusBar() {
  const store = useConsoleStore();
  const { projectId, projects, sseConnected, theme } = store;
  const {
    statusMeta,
    tabs,
    activeTabId,
    editorCursor,
    localWorkspaceRoot,
    localWorkspaceName,
    selectedAiProvider,
    selectedAiModel,
    aiSettingsOpen,
  } = useWorkbenchStore();
  const [themeOpen, setThemeOpen] = useState(false);
  const desktop = isDesktopApp();
  const authed = isAuthenticated(store);
  const activeProject = projects.find((p) => p.id === projectId);
  const activeTab = tabs.find((t) => t.id === activeTabId);
  const isFileTab = activeTab?.kind === "file";
  const activeLanguage = isFileTab ? activeTab.language || detectLanguage(activeTab.path) : "";
  const workspaceLabel = localWorkspaceName || (activeProject ? activeProject.name : "All workspaces");
  const modelLabel = selectedAiModel || statusMeta.activeModel || "-";
  const providerPrefix = selectedAiProvider ? `${selectedAiProvider}: ` : "";

  return (
    <footer className="wb-status-bar" aria-label="IDE Status Bar">
      <div className="wb-status-group">
        <span className="wb-status-item" title={localWorkspaceRoot || activeProject?.root_path || "Combined control plane"}>
          <strong>{workspaceLabel}</strong>
        </span>
        <span className="wb-status-item mono">
          <GitBranch size={11} aria-hidden="true" />
          <span>{statusMeta.branch}</span>
        </span>
        <span
          className={`wb-status-item ${sseConnected ? "wb-status-good" : "wb-status-muted"}`}
          title={sseConnected ? "Single multiplexed /api/v1/events SSE connected" : "SSE polling fallback"}
        >
          <Radio size={11} aria-hidden="true" />
          <span>{sseConnected ? "Stream Live" : "Polling"}</span>
        </span>
        <span
          className="wb-status-item"
          title={store.health ? (store.health.database === true || store.health.status === "ok" ? "System: Healthy" : "System: Degraded") : "System: Connecting..."}
          aria-label={store.health ? (store.health.database === true || store.health.status === "ok" ? "System: Healthy" : "System: Degraded") : "System: Connecting..."}
        >
          <span
            className={`wb-status-dot ${store.health ? (store.health.database === true || store.health.status === "ok" ? "good" : "bad") : "connecting"}`}
            aria-hidden="true"
          />
        </span>
        <AutonomyModeSelect projectId={projectId || undefined} enabled={authed} />
      </div>

      <div className="wb-status-group">
        {isFileTab ? (
          <>
            <span className="wb-status-item mono" aria-label="Cursor position">
              Ln {editorCursor.line}, Col {editorCursor.col}
            </span>
            <span className="wb-status-item">UTF-8</span>
            <span className="wb-status-item">LF</span>
            <span className="wb-status-item">{activeLanguage}</span>
          </>
        ) : null}
        <span className="wb-status-item mono" title="Sandbox slots in use / free">
          <span>Sandboxes {statusMeta.sandboxInUse}/{statusMeta.sandboxFree}</span>
        </span>
        <button
          type="button"
          className="wb-status-btn wb-status-model"
          title="Configure active AI provider and model"
          aria-label="Active AI model"
          onClick={() => {
            setRightTab("chat", true);
            setAiSettingsOpen(!aiSettingsOpen);
          }}
        >
          <Cpu size={11} aria-hidden="true" />
          <span>{`${providerPrefix}${modelLabel}`}</span>
        </button>
        <div className="wb-status-theme-wrap">
          <button
            type="button"
            className="wb-status-btn"
            aria-expanded={themeOpen}
            aria-label="Switch theme"
            onClick={() => setThemeOpen((v) => !v)}
          >
            <Palette size={11} aria-hidden="true" />
            <span>{THEME_OPTIONS.find((t) => t.id === theme)?.label || theme}</span>
          </button>
          {themeOpen ? (
            <div className="wb-theme-popover" role="menu" aria-label="Theme options">
              {THEME_OPTIONS.map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  role="menuitem"
                  className={`wb-theme-option ${opt.id === theme ? "active" : ""}`}
                  onClick={() => {
                    setTheme(opt.id);
                    setThemeOpen(false);
                  }}
                >
                  <strong>{opt.label}</strong>
                  <span className="muted small">{opt.subtitle}</span>
                </button>
              ))}
            </div>
          ) : null}
        </div>
        <button
          type="button"
          className={`wb-status-btn ${desktop ? "wb-status-shield" : ""}`}
          title={
            desktop
              ? "Elevation Shield active: admin terminal requires human confirmation"
              : "Web companion mode: native OS elevation unavailable"
          }
          onClick={() => setBottomTab("pty", true)}
        >
          {desktop ? <Shield size={11} aria-hidden="true" /> : <ShieldAlert size={11} aria-hidden="true" />}
          <span>{desktop ? "Elevation Guard" : "Web Mode"}</span>
        </button>
        <button
          type="button"
          className="wb-status-btn wb-status-settings"
          aria-label="Settings"
          title="Open Settings"
          onClick={() =>
            window.dispatchEvent(
              new CustomEvent("loom:open-settings", { detail: { category: "editor" } }),
            )
          }
        >
          <Settings size={13} aria-hidden="true" />
        </button>
      </div>
    </footer>
  );
}

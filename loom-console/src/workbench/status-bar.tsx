import { useState } from "react";
import {
  Cpu,
  GitBranch,
  Palette,
  Radio,
  Shield,
  ShieldAlert,
} from "lucide-react";
import { isDesktopApp } from "../core/desktop-bridge.ts";
import { THEME_OPTIONS, setTheme, useConsoleStore } from "../core/store.ts";
import { setBottomTab, useWorkbenchStore } from "../core/workbench-store.ts";

export function StatusBar() {
  const { projectId, projects, sseConnected, theme } = useConsoleStore();
  const { statusMeta } = useWorkbenchStore();
  const [themeOpen, setThemeOpen] = useState(false);
  const desktop = isDesktopApp();
  const activeProject = projects.find((p) => p.id === projectId);

  return (
    <footer className="wb-status-bar" aria-label="IDE Status Bar">
      <div className="wb-status-group">
        <span className="wb-status-item" title={activeProject?.root_path || "Combined control plane"}>
          <strong>{activeProject ? activeProject.name : "All workspaces"}</strong>
        </span>
        <span className="wb-status-item mono">
          <GitBranch size={12} aria-hidden="true" />
          <span>{statusMeta.branch}</span>
        </span>
        <span
          className={`wb-status-item ${sseConnected ? "wb-status-good" : "wb-status-muted"}`}
          title={sseConnected ? "Single multiplexed /api/v1/events SSE connected" : "SSE polling fallback"}
        >
          <Radio size={12} aria-hidden="true" />
          <span>{sseConnected ? "Stream Live" : "Polling"}</span>
        </span>
      </div>

      <div className="wb-status-group">
        <span className="wb-status-item mono" title="Sandbox slots in use / free">
          <span>Sandboxes {statusMeta.sandboxInUse}/{statusMeta.sandboxFree}</span>
        </span>
        <span className="wb-status-item" title="Active AIDE Orchestrator model">
          <Cpu size={12} aria-hidden="true" />
          <span>{statusMeta.activeModel}</span>
        </span>
        <div className="wb-status-theme-wrap">
          <button
            type="button"
            className="wb-status-btn"
            aria-expanded={themeOpen}
            aria-label="Switch theme"
            onClick={() => setThemeOpen((v) => !v)}
          >
            <Palette size={12} aria-hidden="true" />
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
          {desktop ? <Shield size={12} aria-hidden="true" /> : <ShieldAlert size={12} aria-hidden="true" />}
          <span>{desktop ? "Elevation Guard" : "Web Mode"}</span>
        </button>
      </div>
    </footer>
  );
}

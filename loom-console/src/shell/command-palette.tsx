import { useEffect, useMemo, useState } from "react";
import { Command, FileCode2 } from "lucide-react";
import { ROUTES, navigate } from "../routes.ts";
import { api } from "../core/api-client.ts";
import { isDesktopApp, workspaceListDir, workspacePickFolder, workspaceReadFile } from "../core/desktop-bridge.ts";
import { THEME_OPTIONS, pushToast, setProjectId, setState, setTheme, useConsoleStore } from "../core/store.ts";
import {
  openFileTab,
  selectActivitySection,
  setAiSettingsOpen,
  setBottomTab,
  setLocalWorkspace,
  setRightTab,
  toggleBottomPanel,
  toggleLeftPanel,
  toggleRightPanel,
  useWorkbenchStore,
} from "../core/workbench-store.ts";
import { Modal, focusOnMount } from "../ui/shared.tsx";

interface PaletteEntry {
  id: string;
  label: string;
  meta: string;
  keywords: string;
  run: () => void;
}

export function CommandPalette() {
  const { paletteOpen, projects, projectId, theme } = useConsoleStore();
  const { tabs, localWorkspaceRoot } = useWorkbenchStore();
  const [query, setQuery] = useState("");
  const [activeIdx, setActiveIdx] = useState(0);
  const [fileCandidates, setFileCandidates] = useState<string[]>([]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const key = e.key.toLowerCase();
      if ((e.ctrlKey || e.metaKey) && (key === "k" || key === "p")) {
        e.preventDefault();
        setState({ paletteOpen: !paletteOpen });
      } else if (e.key === "Escape" && paletteOpen) {
        setState({ paletteOpen: false });
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [paletteOpen]);

  useEffect(() => {
    if (!paletteOpen) return;
    setQuery("");
    setActiveIdx(0);
    if (localWorkspaceRoot && isDesktopApp()) {
      void workspaceListDir(localWorkspaceRoot)
        .then((rows) => setFileCandidates(rows.filter((r) => !r.is_dir).map((r) => r.path)))
        .catch(() => setFileCandidates([]));
      return;
    }
    const pid = projectId || projects[0]?.id;
    if (pid) {
      void api
        .get<{ files?: { path: string }[] }>(`/api/projects/${encodeURIComponent(pid)}/files/map`)
        .then((res) => setFileCandidates((res?.files || []).slice(0, 120).map((f) => f.path)))
        .catch(() => setFileCandidates([]));
    }
  }, [paletteOpen, localWorkspaceRoot, projectId, projects]);

  const entries = useMemo<PaletteEntry[]>(() => {
    const tabFileItems: PaletteEntry[] = tabs
      .filter((t) => t.kind === "file")
      .map((t) => ({
        id: `tab:${t.path}`,
        label: t.title,
        meta: `Open editor · ${t.path}`,
        keywords: `file ${t.title} ${t.path}`,
        run: () => openFileTab(t.path, t.title, t.content ?? "", Boolean(t.readOnly), t.source || "local"),
      }));
    const openPaths = new Set(tabs.filter((t) => t.kind === "file").map((t) => t.path));
    const quickFileItems: PaletteEntry[] = fileCandidates
      .filter((p) => !openPaths.has(p))
      .map((relPath) => {
        const title = relPath.split(/[\\/]/).pop() || relPath;
        return {
          id: `file:${relPath}`,
          label: title,
          meta: `Go to file · ${relPath}`,
          keywords: `file ${title} ${relPath}`,
          run: () => {
            if (localWorkspaceRoot && isDesktopApp()) {
              void workspaceReadFile(localWorkspaceRoot, relPath)
                .then((res) => openFileTab(relPath, title, res.content, false, "local"))
                .catch((err) => pushToast(err instanceof Error ? err.message : "Failed to open file", "bad"));
            } else {
              const pid = projectId || projects[0]?.id;
              if (!pid) return;
              void api
                .get<{ content?: string }>(`/api/projects/${encodeURIComponent(pid)}/files/content?path=${encodeURIComponent(relPath)}`)
                .then((res) => openFileTab(relPath, title, res?.content ?? "", false, "api"))
                .catch((err) => pushToast(err instanceof Error ? err.message : "Failed to open file", "bad"));
            }
          },
        };
      });
    const routeItems: PaletteEntry[] = ROUTES.map((r) => ({
      id: `route:${r.path}`,
      label: r.label,
      meta: `Go to ${r.path}`,
      keywords: `${r.label} ${r.path} ${r.keywords}`,
      run: () => navigate(r.path),
    }));
    const projectItems: PaletteEntry[] = projects.map((p) => ({
      id: `proj:${p.id}`,
      label: `Switch workspace: ${p.name}`,
      meta: p.root_path,
      keywords: `${p.id} ${p.name} ${p.root_path} workspace project`,
      run: () => {
        setProjectId(p.id);
        navigate(`/projects/${encodeURIComponent(p.id)}`);
      },
    }));
    const themeItems: PaletteEntry[] = THEME_OPTIONS.map((t) => ({
      id: `theme:${t.id}`,
      label: `Theme: ${t.label}`,
      meta: t.id === theme ? "Current" : t.subtitle,
      keywords: `theme color ${t.id} ${t.label}`,
      run: () => setTheme(t.id),
    }));
    const workbenchItems: PaletteEntry[] = [
      {
        id: "wb:open-folder",
        label: "Open Local Workspace Folder...",
        meta: "Explorer & Disk FS",
        keywords: "open folder local workspace browse directory",
        run: () => {
          void workspacePickFolder()
            .then((picked) => {
              if (!picked) return;
              setLocalWorkspace(picked);
              selectActivitySection("explorer");
            })
            .catch((err) => pushToast(err instanceof Error ? err.message : "Open folder failed", "bad"));
        },
      },
      { id: "wb:save", label: "Save Active Editor File (Ctrl+S)", meta: "Editor", keywords: "save file write ctrl+s", run: () => window.dispatchEvent(new CustomEvent("aide:save-active-tab")) },
      { id: "wb:left", label: "Toggle Primary Sidebar (Ctrl+B)", meta: "Layout", keywords: "toggle left sidebar explorer", run: () => toggleLeftPanel() },
      { id: "wb:explorer", label: "Open Atlas Explorer", meta: "Left sidebar", keywords: "atlas files explorer tree", run: () => selectActivitySection("explorer") },
      { id: "wb:ai-settings", label: "AI Provider & Model Switcher", meta: "Gemini / Kiro / Copilot / Nemotron", keywords: "ai provider model gemini kiro copilot nemotron settings", run: () => { setRightTab("chat", true); setAiSettingsOpen(true); } },
      { id: "wb:topology", label: "Open Animated Topology", meta: "Right AI dock", keywords: "topology graph flow xyflow", run: () => setRightTab("topology", true) },
      { id: "wb:threads", label: "Open Agent Group Threads", meta: "Right AI dock", keywords: "threads social feed discussion", run: () => setRightTab("threads", true) },
      { id: "wb:ledger", label: "Open Proof Ledger Drawer", meta: "Bottom drawer", keywords: "ledger verify proofs tsv", run: () => setBottomTab("ledger", true) },
      { id: "wb:bottom", label: "Toggle Bottom Drawer (Ctrl+J)", meta: "PTY & Logs", keywords: "toggle bottom drawer pty terminal", run: () => toggleBottomPanel() },
      { id: "wb:right", label: "Toggle Right AI Dock (Ctrl+Alt+B)", meta: "AIDE Orchestrator", keywords: "toggle right dock chat voice", run: () => toggleRightPanel() },
    ];
    return [...tabFileItems, ...quickFileItems, ...workbenchItems, ...routeItems, ...projectItems, ...themeItems];
  }, [projects, projectId, theme, tabs, fileCandidates, localWorkspaceRoot]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return entries.slice(0, 12);
    return entries.filter((item) => item.keywords.toLowerCase().includes(q)).slice(0, 12);
  }, [entries, query]);

  if (!paletteOpen) return null;

  const runEntry = (entry: PaletteEntry | undefined) => {
    if (!entry) return;
    setState({ paletteOpen: false });
    entry.run();
  };

  return (
    <Modal title="AIDE Command Palette" onClose={() => setState({ paletteOpen: false })}>
      <div className="cmd-palette">
        <div className="field">
          <input
            ref={focusOnMount}
            type="search"
            placeholder="Jump to view, workspace, or action..."
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setActiveIdx(0);
            }}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") {
                e.preventDefault();
                setActiveIdx((i) => Math.min(filtered.length - 1, i + 1));
              } else if (e.key === "ArrowUp") {
                e.preventDefault();
                setActiveIdx((i) => Math.max(0, i - 1));
              } else if (e.key === "Enter") {
                e.preventDefault();
                runEntry(filtered[activeIdx]);
              }
            }}
          />
        </div>
        <div className="cmd-results" role="listbox">
          {filtered.map((item, idx) => (
            <button
              key={item.id}
              type="button"
              role="option"
              aria-selected={idx === activeIdx}
              className={`cmd-item ${idx === activeIdx ? "active" : ""}`}
              onClick={() => runEntry(item)}
            >
              <span className="row gap-sm">
                {item.id.startsWith("file:") || item.id.startsWith("tab:") ? (
                  <FileCode2 size={14} aria-hidden="true" />
                ) : (
                  <Command size={14} aria-hidden="true" />
                )}
                <strong>{item.label}</strong>
              </span>
              <span className="muted small">{item.meta}</span>
            </button>
          ))}
          {filtered.length === 0 ? <div className="empty">No matching commands</div> : null}
        </div>
      </div>
    </Modal>
  );
}

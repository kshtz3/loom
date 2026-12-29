import { useEffect, useMemo, useRef, useState } from "react";
import { Command, FileCode2, Hash, Search } from "lucide-react";
import { ROUTES, navigate } from "../routes.ts";
import { api } from "../core/api-client.ts";
import { isDesktopApp, workspaceListDir, workspacePickFolder, workspaceReadFile } from "../core/desktop-bridge.ts";
import { THEME_OPTIONS, pushToast, setProjectId, setState, setTheme, useConsoleStore } from "../core/store.ts";
import {
  type WorkbenchTab,
  addPtyTab,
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

function buildFileEntries(
  tabs: WorkbenchTab[],
  fileCandidates: string[],
  localWorkspaceRoot: string,
  projectId: string,
  firstProjectId?: string,
): PaletteEntry[] {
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
            const pid = projectId || firstProjectId;
            if (!pid) return;
            void api
              .get<{ content?: string }>(`/api/projects/${encodeURIComponent(pid)}/files/content?path=${encodeURIComponent(relPath)}`)
              .then((res) => openFileTab(relPath, title, res?.content ?? "", false, "api"))
              .catch((err) => pushToast(err instanceof Error ? err.message : "Failed to open file", "bad"));
          }
        },
      };
    });
  return [...tabFileItems, ...quickFileItems];
}

function buildWorkbenchEntries(): PaletteEntry[] {
  return [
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
    { id: "wb:explorer-refresh", label: "Explorer: Refresh Atlas Tree", meta: "Explorer", keywords: "explorer refresh atlas tree reload files", run: () => { selectActivitySection("explorer"); window.dispatchEvent(new CustomEvent("aide:atlas-refresh")); } },
    { id: "wb:browser-preview", label: "Browser: Open Integrated Preview", meta: "IDE", keywords: "browser open integrated preview localhost web", run: () => navigate("/browser") },
    { id: "wb:extensions", label: "Extensions: Browse Marketplace", meta: "Extensions", keywords: "extensions marketplace skills plugins", run: () => window.dispatchEvent(new CustomEvent("loom:open-extensions-sidebar")) },
    { id: "wb:ai-roundtable", label: "AI: Run Multi-Agent Team Roundtable", meta: "Right AI dock", keywords: "ai run multi-agent team roundtable threads discussion", run: () => setRightTab("threads", true) },
    { id: "wb:ai-switch-model", label: "AI: Switch Provider & Model", meta: "Gemini / Kiro / Copilot / Nemotron", keywords: "ai switch provider model gemini kiro copilot nemotron settings", run: () => { setRightTab("chat", true); setAiSettingsOpen(true); } },
    { id: "wb:terminal-new", label: "Terminal: New Integrated Terminal", meta: "Bottom drawer", keywords: "terminal new integrated shell console create", run: () => { addPtyTab(); setBottomTab("pty", true); } },
    { id: "wb:terminal-toggle", label: "Terminal: Toggle Integrated Terminal", meta: "Bottom drawer", keywords: "terminal toggle panel shell console", run: () => setBottomTab("pty", true) },
    { id: "wb:open-settings", label: "Preferences: Open Settings (Ctrl+,)", meta: "Settings", keywords: "settings preferences editor terminal themes ai shortcuts workspace", run: () => window.dispatchEvent(new CustomEvent("loom:open-settings")) },
    { id: "wb:governance-settings", label: "Governance: Open Governance & Cells", meta: "Platform", keywords: "governance cells credentials policies", run: () => navigate("/governance") },
    { id: "wb:reset-layout", label: "View: Reset Panel Layout Sizes", meta: "Layout", keywords: "view reset panel layout sizes restore default", run: () => window.dispatchEvent(new CustomEvent("aide:reset-layout")) },
    { id: "wb:keyboard-shortcuts", label: "Help: Keyboard Shortcuts", meta: "Help", keywords: "help keyboard shortcuts keybindings hotkeys", run: () => window.dispatchEvent(new CustomEvent("aide:open-shortcuts")) },
    { id: "wb:topology", label: "Open Animated Topology", meta: "Right AI dock", keywords: "topology graph flow xyflow", run: () => setRightTab("topology", true) },
    { id: "wb:threads", label: "Open Agent Group Threads", meta: "Right AI dock", keywords: "threads social feed discussion", run: () => setRightTab("threads", true) },
    { id: "wb:ledger", label: "Open Proof Ledger Drawer", meta: "Bottom drawer", keywords: "ledger verify proofs tsv", run: () => setBottomTab("ledger", true) },
    { id: "wb:bottom", label: "Toggle Bottom Drawer (Ctrl+J)", meta: "Terminal & Logs", keywords: "toggle bottom drawer terminal logs", run: () => toggleBottomPanel() },
    { id: "wb:right", label: "Toggle Right AI Dock (Ctrl+Alt+B)", meta: "AI Orchestrator", keywords: "toggle right dock chat voice", run: () => toggleRightPanel() },
  ];
}

function buildNavigationEntries(
  projects: { id: string; name: string; root_path: string }[],
  theme: string,
): PaletteEntry[] {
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
  return [...routeItems, ...projectItems, ...themeItems];
}

type PaletteMode = "commands" | "goto-line" | "search";

interface ParsedQuery {
  mode: PaletteMode;
  isCommandPrefix: boolean;
  arg: string;
}

const MODE_LABELS: Record<PaletteMode, string> = {
  commands: "Commands",
  "goto-line": "Go to Line",
  search: "Search",
};

function parsePaletteQuery(query: string): ParsedQuery {
  const raw = query.trim();
  if (raw.startsWith(":")) {
    return { mode: "goto-line", isCommandPrefix: false, arg: raw.slice(1).trim() };
  }
  if (raw.startsWith("?")) {
    return { mode: "search", isCommandPrefix: false, arg: raw.slice(1).trim() };
  }
  const isCommandPrefix = raw.startsWith(">");
  return {
    mode: "commands",
    isCommandPrefix,
    arg: isCommandPrefix ? raw.slice(1).trim() : raw,
  };
}

function buildSpecialEntries(parsed: ParsedQuery): PaletteEntry[] {
  if (parsed.mode === "goto-line") {
    if (!/^\d+$/.test(parsed.arg)) return [];
    const line = Number.parseInt(parsed.arg, 10);
    if (!Number.isFinite(line) || line < 1) return [];
    return [
      {
        id: "mode:goto-line",
        label: `Go to line ${line}`,
        meta: "Jump to line in active editor",
        keywords: `line ${line}`,
        run: () => window.dispatchEvent(new CustomEvent("loom:goto-line", { detail: { line } })),
      },
    ];
  }
  if (parsed.mode === "search") {
    if (!parsed.arg) return [];
    const searchQuery = parsed.arg;
    return [
      {
        id: "mode:search-workspace",
        label: `Search workspace for "${searchQuery}"`,
        meta: "Workspace text search",
        keywords: `search ${searchQuery}`,
        run: () =>
          window.dispatchEvent(
            new CustomEvent("loom:search-workspace", { detail: { query: searchQuery } }),
          ),
      },
    ];
  }
  return [];
}

function filterPaletteEntries(entries: PaletteEntry[], parsed: ParsedQuery): PaletteEntry[] {
  if (parsed.mode !== "commands") {
    return buildSpecialEntries(parsed);
  }
  const q = parsed.arg.toLowerCase();
  const pool = parsed.isCommandPrefix
    ? entries.filter((item) => !item.id.startsWith("file:") && !item.id.startsWith("tab:"))
    : entries;
  if (!q) return pool.slice(0, 12);
  return pool
    .filter((item) => item.label.toLowerCase().includes(q) || item.keywords.toLowerCase().includes(q))
    .slice(0, 12);
}

function getEmptyMessage(parsed: ParsedQuery): string {
  if (parsed.mode === "goto-line") {
    return parsed.arg
      ? "Enter a positive line number (e.g. :42)"
      : "Type a line number (e.g. :42)";
  }
  if (parsed.mode === "search") {
    return "Type text to search across the workspace (e.g. ?TODO)";
  }
  return "No matching commands";
}

function renderEntryIcon(id: string) {
  if (id === "mode:goto-line") return <Hash size={14} aria-hidden="true" />;
  if (id === "mode:search-workspace") return <Search size={14} aria-hidden="true" />;
  if (id.startsWith("file:") || id.startsWith("tab:")) {
    return <FileCode2 size={14} aria-hidden="true" />;
  }
  return <Command size={14} aria-hidden="true" />;
}

export function CommandPalette() {
  const { paletteOpen, projects, projectId, theme } = useConsoleStore();
  const { tabs, localWorkspaceRoot } = useWorkbenchStore();
  const [query, setQuery] = useState("");
  const [activeIdx, setActiveIdx] = useState(0);
  const [fileCandidates, setFileCandidates] = useState<string[]>([]);
  const pendingQueryRef = useRef<string | null>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const key = e.key.toLowerCase();
      const mod = e.ctrlKey || e.metaKey;
      if ((mod && e.shiftKey && !e.altKey && key === "p") || (e.key === "F1" && !mod && !e.altKey && !e.shiftKey)) {
        e.preventDefault();
        if (paletteOpen) {
          setQuery(">");
          setActiveIdx(0);
        } else {
          pendingQueryRef.current = ">";
          setState({ paletteOpen: true });
        }
      } else if (mod && !e.shiftKey && !e.altKey && key === "p") {
        e.preventDefault();
        if (paletteOpen) {
          setQuery("");
          setActiveIdx(0);
        } else {
          pendingQueryRef.current = "";
          setState({ paletteOpen: true });
        }
      } else if (mod && !e.shiftKey && !e.altKey && key === "k") {
        e.preventDefault();
        if (paletteOpen) {
          setState({ paletteOpen: false });
        } else {
          pendingQueryRef.current = "";
          setState({ paletteOpen: true });
        }
      } else if (e.key === "Escape" && paletteOpen) {
        setState({ paletteOpen: false });
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [paletteOpen]);

  useEffect(() => {
    if (!paletteOpen) return;
    const pending = pendingQueryRef.current;
    pendingQueryRef.current = null;
    setQuery(pending ?? "");
    setActiveIdx(0);
  }, [paletteOpen]);

  useEffect(() => {
    if (!paletteOpen) return;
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
    const fileEntries = buildFileEntries(tabs, fileCandidates, localWorkspaceRoot, projectId, projects[0]?.id);
    const workbenchEntries = buildWorkbenchEntries();
    const navigationEntries = buildNavigationEntries(projects, theme);
    return [...fileEntries, ...workbenchEntries, ...navigationEntries];
  }, [projects, projectId, theme, tabs, fileCandidates, localWorkspaceRoot]);

  const parsedQuery = useMemo(() => parsePaletteQuery(query), [query]);
  const filtered = useMemo(() => filterPaletteEntries(entries, parsedQuery), [entries, parsedQuery]);

  if (!paletteOpen) return null;

  const runEntry = (entry: PaletteEntry | undefined) => {
    if (!entry) return;
    setState({ paletteOpen: false });
    entry.run();
  };

  return (
    <Modal title="Loom Command Palette" onClose={() => setState({ paletteOpen: false })}>
      <div className="cmd-palette">
        <div className="row between gap-sm">
          <span className="badge plain" data-testid="palette-mode-pill">
            {MODE_LABELS[parsedQuery.mode]}
          </span>
          <span className="muted small">{"> commands · : line · ? search"}</span>
        </div>
        <div className="field">
          <input
            ref={focusOnMount}
            type="search"
            placeholder="Jump to view, workspace, or action... (> commands, : line, ? search)"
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
                {renderEntryIcon(item.id)}
                <strong>{item.label}</strong>
              </span>
              <span className="muted small">{item.meta}</span>
            </button>
          ))}
          {filtered.length === 0 ? <div className="empty">{getEmptyMessage(parsedQuery)}</div> : null}
        </div>
      </div>
    </Modal>
  );
}

import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowUp, FileCode2, FilePlus, FolderOpen, FolderPlus, GitBranch, Keyboard, Pencil, RefreshCw, Save, Settings, Terminal, Trash2, X } from "lucide-react";

import {
  localStateLoad, localStateSave, localWorkspaceAddRecent,
  workspaceCreateEntry, workspaceDeleteEntry, workspaceListDir,
  workspacePickFolder, workspaceReadFile, workspaceRenameEntry,
  workspaceWriteFile, type WorkspaceDirEntry,
} from "../core/desktop-bridge.ts";
import { workspaceGitDiff, workspaceGitStatus, type LocalGitStatus } from "../core/desktop-git.ts";
import { workspaceSearchText, type SearchHit } from "../core/desktop-search.ts";
import { pushToast, setState } from "../core/store.ts";
import { MonacoCodePane } from "../ui/monaco-code-pane.tsx";
import { Badge, EmptyState } from "../ui/shared.tsx";
import { LocalBreadcrumbs, LocalSearchResults } from "./local-breadcrumbs.tsx";
import { LocalTerminalDrawer } from "./local-terminal-drawer.tsx";
import { EDITOR_PREFS_STORAGE_KEY, type EditorPrefs } from "./settings-modal.tsx";
import {
  DEFAULT_LOCAL_IDE_SETTINGS, LocalContextMenu, LocalSettingsPanel,
  LocalShortcutsModal, LocalTabContextMenu,
  type ContextMenuState, type LocalIdeSettings,
} from "./local-ide-overlays.tsx";

interface OpenLocalTab {
  path: string;
  content: string;
  dirty: boolean;
}

function loadStickyScrollPref(): boolean {
  try {
    const raw = window.localStorage.getItem(EDITOR_PREFS_STORAGE_KEY);
    if (!raw) return true;
    const parsed = JSON.parse(raw) as Partial<EditorPrefs>;
    return typeof parsed.stickyScroll === "boolean" ? parsed.stickyScroll : true;
  } catch {
    return true;
  }
}

export function LocalWorkspacePanel({ onRegisterProject }: { onRegisterProject: () => void }) {
  const [rootPath, setRootPath] = useState("");
  const [currentDir, setCurrentDir] = useState(".");
  const [entries, setEntries] = useState<WorkspaceDirEntry[]>([]);
  const [recent, setRecent] = useState<string[]>([]);
  const [openTabs, setOpenTabs] = useState<OpenLocalTab[]>([]);
  const [selectedFile, setSelectedFile] = useState("");
  const [busy, setBusy] = useState(false);
  const [newEntryName, setNewEntryName] = useState("");
  const [filterText, setFilterText] = useState("");
  const [gitStatus, setGitStatus] = useState<LocalGitStatus | null>(null);
  const [diffText, setDiffText] = useState<string | null>(null);
  const [showShell, setShowShell] = useState(false);
  const [showSettings, setShowSettings] = useState(false);
  const [showShortcuts, setShowShortcuts] = useState(false);
  const [ctxMenu, setCtxMenu] = useState<ContextMenuState | null>(null);
  const [tabMenu, setTabMenu] = useState<{ x: number; y: number; path: string } | null>(null);
  const [ideSettings, setIdeSettings] = useState<LocalIdeSettings>(DEFAULT_LOCAL_IDE_SETTINGS);
  const [stickyScroll, setStickyScroll] = useState<boolean>(() => loadStickyScrollPref());
  const [revealTarget, setRevealTarget] = useState<{ line: number; nonce: number } | null>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<SearchHit[]>([]);
  const [searchBusy, setSearchBusy] = useState(false);
  const filterRef = useRef<HTMLInputElement>(null);
  const openTabsRef = useRef<OpenLocalTab[]>(openTabs);
  openTabsRef.current = openTabs;

  const activeTab = openTabs.find((tab) => tab.path === selectedFile) || null;
  const content = activeTab?.content ?? "";
  const dirty = Boolean(activeTab?.dirty);

  const loadDir = useCallback(async (root: string, relPath = ".") => {
    setBusy(true);
    try {
      const [list, git] = await Promise.all([
        workspaceListDir(root, relPath === "." ? undefined : relPath),
        workspaceGitStatus(root),
      ]);
      setEntries(Array.isArray(list) ? list : []);
      setGitStatus(git.is_repo ? git : null);
      setCurrentDir(relPath);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to list local folder", "bad");
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    void localStateLoad()
      .then((st) => {
        setRecent(Array.isArray(st.recent_workspaces) ? st.recent_workspaces : []);
        const saved = st.preferences?.ide_settings as Partial<LocalIdeSettings> | undefined;
        if (saved && typeof saved === "object") setIdeSettings({ ...DEFAULT_LOCAL_IDE_SETTINGS, ...saved });
      })
      .catch(() => setRecent([]));
  }, []);

  useEffect(() => {
    const onPrefs = (e: Event) => {
      const detail = (e as CustomEvent<Partial<EditorPrefs>>).detail;
      if (typeof detail?.stickyScroll === "boolean") setStickyScroll(detail.stickyScroll);
    };
    window.addEventListener("loom:editor-prefs-change", onPrefs);
    return () => window.removeEventListener("loom:editor-prefs-change", onPrefs);
  }, []);

  const updateIdeSettings = (next: LocalIdeSettings) => {
    setIdeSettings(next);
    void localStateLoad()
      .then((st) => localStateSave({ ...st, preferences: { ...(st.preferences || {}), ide_settings: next } }))
      .catch(() => {});
  };

  const persistOpenTabs = useCallback((root: string, tabs: OpenLocalTab[]) => {
    if (!root) return;
    const paths = tabs.map((tab) => tab.path);
    void localStateLoad()
      .then((st) => localStateSave({ ...st, open_tabs: { ...(st.open_tabs || {}), [root]: paths } }))
      .catch(() => {});
  }, []);

  const openFileAt = useCallback(async (relPath: string, line?: number) => {
    if (!rootPath || !relPath) return;
    const jump = () => {
      if (typeof line === "number" && Number.isFinite(line) && line >= 1) {
        setRevealTarget({ line: Math.floor(line), nonce: Date.now() });
      }
    };
    if (openTabsRef.current.some((tab) => tab.path === relPath)) {
      setSelectedFile(relPath);
      jump();
      return;
    }
    try {
      const file = await workspaceReadFile(rootPath, relPath);
      setOpenTabs((prev) => {
        if (prev.some((tab) => tab.path === relPath)) return prev;
        const next = [...prev, { path: relPath, content: file.content, dirty: false }];
        persistOpenTabs(rootPath, next);
        return next;
      });
      setSelectedFile(relPath);
      jump();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to read file", "bad");
    }
  }, [persistOpenTabs, rootPath]);

  const runSearch = useCallback(async (rawQuery: string) => {
    const trimmed = rawQuery.trim();
    if (!trimmed) { setSearchQuery(""); setSearchResults([]); return; }
    setSearchQuery(trimmed);
    if (!rootPath) { setSearchResults([]); return; }
    setSearchBusy(true);
    try {
      setSearchResults(await workspaceSearchText(rootPath, trimmed));
    } finally {
      setSearchBusy(false);
    }
  }, [rootPath]);

  useEffect(() => {
    if (!rootPath) return;
    const onGoto = (e: Event) => {
      const line = Number((e as CustomEvent<{ line?: number }>).detail?.line);
      if (Number.isFinite(line) && line >= 1) setRevealTarget({ line: Math.floor(line), nonce: Date.now() });
    };
    const onSearch = (e: Event) => {
      const q = (e as CustomEvent<{ query?: string }>).detail?.query;
      if (typeof q === "string") void runSearch(q);
    };
    const onOpenLocal = (e: Event) => {
      const d = (e as CustomEvent<{ path?: string; line?: number }>).detail;
      if (typeof d?.path === "string" && d.path.trim()) void openFileAt(d.path.trim(), d.line);
    };
    window.addEventListener("loom:goto-line", onGoto);
    window.addEventListener("loom:search-workspace", onSearch);
    window.addEventListener("loom:open-local-file", onOpenLocal);
    return () => { window.removeEventListener("loom:goto-line", onGoto); window.removeEventListener("loom:search-workspace", onSearch); window.removeEventListener("loom:open-local-file", onOpenLocal); };
  }, [openFileAt, rootPath, runSearch]);

  const openRoot = async (folder: string) => {
    setRootPath(folder); setOpenTabs([]); setSelectedFile(""); setSearchQuery(""); setSearchResults([]);
    const [updated, st] = await Promise.all([localWorkspaceAddRecent(folder).catch(() => recent), localStateLoad().catch(() => null)]);
    setRecent(updated);
    await loadDir(folder, ".");
    const savedPaths = st?.open_tabs?.[folder] || [];
    if (savedPaths.length > 0) {
      const restored: OpenLocalTab[] = [];
      for (const relPath of savedPaths.slice(0, 12)) {
        try { const file = await workspaceReadFile(folder, relPath); restored.push({ path: relPath, content: file.content, dirty: false }); } catch { /* skip missing */ }
      }
      if (restored.length > 0) { setOpenTabs(restored); setSelectedFile(restored[0].path); }
    }
  };

  const pickFolder = async () => {
    try {
      const picked = await workspacePickFolder();
      if (picked) await openRoot(picked);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Could not open folder picker", "bad");
    }
  };

  const openEntry = async (entry: WorkspaceDirEntry) => {
    if (!rootPath) return;
    if (entry.is_dir) { await loadDir(rootPath, entry.path); return; }
    await openFileAt(entry.path);
  };

  const closeTab = useCallback((path: string) => {
    setOpenTabs((prev) => {
      const next = prev.filter((tab) => tab.path !== path);
      if (selectedFile === path) setSelectedFile(next[next.length - 1]?.path || "");
      persistOpenTabs(rootPath, next);
      return next;
    });
  }, [persistOpenTabs, rootPath, selectedFile]);

  const saveFile = useCallback(async () => {
    if (!rootPath || !selectedFile) return;
    const target = openTabs.find((tab) => tab.path === selectedFile);
    if (!target) return;
    setBusy(true);
    try {
      await workspaceWriteFile(rootPath, selectedFile, target.content);
      setOpenTabs((prev) => prev.map((tab) => (tab.path === selectedFile ? { ...tab, dirty: false } : tab)));
      pushToast(`Saved ${selectedFile}`, "good");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to save file", "bad");
    } finally {
      setBusy(false);
    }
  }, [openTabs, rootPath, selectedFile]);

  useEffect(() => {
    if (!ideSettings.autoSave || !rootPath || !selectedFile || !dirty) return;
    const timer = window.setTimeout(() => { void saveFile(); }, 800);
    return () => window.clearTimeout(timer);
  }, [content, dirty, ideSettings.autoSave, rootPath, saveFile, selectedFile]);

  const toggleDiff = useCallback(async () => {
    if (diffText !== null) { setDiffText(null); return; }
    const text = await workspaceGitDiff(rootPath);
    setDiffText(text.trim() ? text : "Working tree clean (no uncommitted diff).");
  }, [diffText, rootPath]);

  useEffect(() => {
    if (!rootPath) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey)) return;
      const key = e.key.toLowerCase();
      if ((e.shiftKey && key === "p") || key === "k" || key === ",") return;
      if (key === "s" && selectedFile) { e.preventDefault(); void saveFile(); }
      else if (key === "w" && selectedFile) { e.preventDefault(); closeTab(selectedFile); }
      else if (key === "p" && !e.shiftKey) { e.preventDefault(); filterRef.current?.focus(); }
      else if (key === "`") { e.preventDefault(); setShowShell((v) => !v); }
      else if (key === "g" && e.shiftKey) { e.preventDefault(); void toggleDiff(); }
      else if (key === "/") { e.preventDefault(); setShowShortcuts((v) => !v); }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [closeTab, rootPath, saveFile, selectedFile, toggleDiff]);

  const createEntry = async (isDir: boolean) => {
    const trimmed = newEntryName.trim();
    if (!rootPath || !trimmed) { pushToast(`Enter a ${isDir ? "folder" : "file"} name first`, "info"); return; }
    const relPath = currentDir === "." ? trimmed : `${currentDir}/${trimmed}`;
    setBusy(true);
    try {
      await workspaceCreateEntry(rootPath, relPath, isDir);
      setNewEntryName("");
      pushToast(`Created ${isDir ? "folder" : "file"}: ${relPath}`, "good");
      await loadDir(rootPath, currentDir);
    } catch (err) { pushToast(err instanceof Error ? err.message : "Failed to create entry", "bad"); } finally { setBusy(false); }
  };

  const renameEntry = async (entry: WorkspaceDirEntry) => {
    const trimmed = (newEntryName.trim() || window.prompt("Rename to:", entry.name)?.trim() || "");
    if (!rootPath || !trimmed || trimmed === entry.name) return;
    const slash = entry.path.lastIndexOf("/");
    const targetPath = slash >= 0 ? `${entry.path.slice(0, slash)}/${trimmed}` : trimmed;
    setBusy(true);
    try {
      await workspaceRenameEntry(rootPath, entry.path, targetPath);
      setOpenTabs((prev) => {
        const next = prev.map((tab) => (tab.path === entry.path ? { ...tab, path: targetPath } : tab));
        persistOpenTabs(rootPath, next);
        return next;
      });
      if (selectedFile === entry.path) setSelectedFile(targetPath);
      setNewEntryName("");
      pushToast(`Renamed ${entry.path} to ${targetPath}`, "good");
      await loadDir(rootPath, currentDir);
    } catch (err) { pushToast(err instanceof Error ? err.message : "Failed to rename entry", "bad"); } finally { setBusy(false); }
  };

  const deleteEntry = async (entry: WorkspaceDirEntry) => {
    if (!rootPath) return;
    setBusy(true);
    try {
      await workspaceDeleteEntry(rootPath, entry.path);
      closeTab(entry.path);
      pushToast(`Deleted ${entry.path}`, "good");
      await loadDir(rootPath, currentDir);
    } catch (err) { pushToast(err instanceof Error ? err.message : "Failed to delete entry", "bad"); } finally { setBusy(false); }
  };

  const parentDir = currentDir === "." || !currentDir.includes("/") ? "." : currentDir.slice(0, currentDir.lastIndexOf("/"));
  const visibleEntries = filterText.trim()
    ? entries.filter((entry) => entry.name.toLowerCase().includes(filterText.trim().toLowerCase()))
    : entries;

  if (!rootPath) {
    return (
      <div className="stack">
        <h1>Workspace IDE</h1>
        <EmptyState
          title="No workspace selected or created"
          how="Open a local folder directly (no Docker needed) or register a project so Loom can mount its repository and worktrees."
        />
        <div className="row wrap">
          <button className="btn primary" type="button" onClick={() => void pickFolder()}><FolderOpen size={14} /> Open Local Folder</button>
          <button className="btn" type="button" onClick={onRegisterProject}>Create Project</button>
        </div>
        {recent.length > 0 ? (
          <div className="stack">
            <strong>Recent Local Folders</strong>
            <div className="list">
              {recent.slice(0, 6).map((dir) => (
                <div key={dir} className="item">
                  <span className="path grow">{dir}</span>
                  <button className="btn small" type="button" onClick={() => void openRoot(dir)}>Open</button>
                </div>
              ))}
            </div>
          </div>
        ) : null}
      </div>
    );
  }

  return (
    <div className="stack">
      <div className="row wrap">
        <FolderOpen size={16} />
        <strong className="path">{rootPath}</strong>
        <Badge tone="info">Local Workspace</Badge>
        {gitStatus ? (
          <>
            <Badge tone={gitStatus.changes.length > 0 ? "warn" : "good"}>
              <GitBranch size={11} /> {gitStatus.branch || "HEAD"}
              {gitStatus.changes.length > 0 ? ` (${gitStatus.changes.length})` : " (clean)"}
            </Badge>
            <button className="btn ghost small" type="button" onClick={() => void toggleDiff()}>
              {diffText !== null ? "Hide Diff" : "Diff"}
            </button>
          </>
        ) : null}
        <span className="spacer" />
        <button className="btn ghost small" type="button" onClick={() => void loadDir(rootPath, currentDir)} disabled={busy}><RefreshCw size={12} /> Refresh</button>
        <button className="btn ghost small" type="button" onClick={() => setShowShell((v) => !v)}><Terminal size={12} /> {showShell ? "Hide Terminal" : "Terminal"}</button>
        <button className="btn ghost small" type="button" aria-label="Shortcuts" onClick={() => setShowShortcuts((v) => !v)}><Keyboard size={12} /></button>
        <button className="btn ghost small" type="button" aria-label="IDE Settings" onClick={() => window.dispatchEvent(new CustomEvent("loom:open-settings", { detail: { category: "workspace" } }))}><Settings size={12} /></button>
        <button className="btn ghost small" type="button" onClick={() => void pickFolder()}>Switch Folder</button>
        {selectedFile ? <button className="btn primary small" type="button" onClick={() => void saveFile()} disabled={busy || !dirty}><Save size={12} /> {dirty ? "Save" : "Saved"}</button> : null}
      </div>

      {diffText !== null ? <pre className="ide-terminal" aria-label="Local Git Diff">{diffText}</pre> : null}
      <LocalSearchResults
        query={searchQuery} results={searchResults} busy={searchBusy}
        onSelectHit={(hit) => void openFileAt(hit.path, hit.line)}
        onClear={() => { setSearchQuery(""); setSearchResults([]); }}
      />
      {showSettings ? <LocalSettingsPanel settings={ideSettings} onChange={updateIdeSettings} onClose={() => setShowSettings(false)} /> : null}
      {showShortcuts ? <LocalShortcutsModal onClose={() => setShowShortcuts(false)} /> : null}
      {ctxMenu ? (
        <LocalContextMenu
          menu={ctxMenu} onClose={() => setCtxMenu(null)}
          onOpen={(entry) => void openEntry(entry)}
          onRename={(entry) => void renameEntry(entry)}
          onCopyPath={(entry) => { void navigator.clipboard?.writeText(entry.path); pushToast(`Copied ${entry.path}`, "good"); }}
          onCopyFullPath={(entry) => { const full = `${rootPath}/${entry.path}`; void navigator.clipboard?.writeText(full); pushToast(`Copied ${full}`, "good"); }}
          onNewFile={() => void createEntry(false)} onNewFolder={() => void createEntry(true)}
          onDelete={(entry) => void deleteEntry(entry)} onRefresh={() => void loadDir(rootPath, currentDir)}
          onOpenTerminal={() => setShowShell(true)} onOpenPalette={() => setState({ paletteOpen: true })}
        />
      ) : null}
      {tabMenu ? (
        <LocalTabContextMenu
          menu={tabMenu} onClose={() => setTabMenu(null)} onCloseTab={closeTab}
          onCloseOthers={(keep) => { setOpenTabs((prev) => { const next = prev.filter((t) => t.path === keep); persistOpenTabs(rootPath, next); return next; }); setSelectedFile(keep); }}
          onCloseAll={() => { setOpenTabs([]); setSelectedFile(""); persistOpenTabs(rootPath, []); }}
          onCopyPath={(p) => { void navigator.clipboard?.writeText(p); pushToast(`Copied ${p}`, "good"); }}
          onCopyFullPath={(p) => { const full = `${rootPath}/${p}`; void navigator.clipboard?.writeText(full); pushToast(`Copied ${full}`, "good"); }}
        />
      ) : null}

      <div className="ide-shell">
        <section className="ide-pane" aria-label="Local File Explorer">
          <div className="ide-pane-head">
            <span className="path">{currentDir}</span>
            <span className="spacer" />
            {currentDir !== "." ? (
              <button className="btn ghost small" type="button" onClick={() => void loadDir(rootPath, parentDir)}><ArrowUp size={12} /> Up</button>
            ) : null}
          </div>
          <div className="row wrap">
            <input id="local-new-entry-name" name="entry_name" aria-label="New file or folder name" className="grow" value={newEntryName} onChange={(e) => setNewEntryName(e.target.value)} placeholder="new-file.ts or folder" />
            <button className="btn ghost small" type="button" onClick={() => void createEntry(false)} disabled={busy}><FilePlus size={12} /> File</button>
            <button className="btn ghost small" type="button" onClick={() => void createEntry(true)} disabled={busy}><FolderPlus size={12} /> Folder</button>
          </div>
          <div className="row wrap">
            <input ref={filterRef} id="local-filter-files" name="filter_files" aria-label="Filter files" className="grow" value={filterText} onChange={(e) => setFilterText(e.target.value)} placeholder="Filter files... (Ctrl+P)" />
          </div>
          <div className="list" onContextMenu={(e) => { if (e.target === e.currentTarget || (e.target as HTMLElement).closest(".empty")) { e.preventDefault(); setCtxMenu({ x: e.clientX, y: e.clientY, entry: null }); } }}>
            {visibleEntries.length === 0 ? (
              <EmptyState title={filterText.trim() ? "No matching files" : "Empty folder"} how={filterText.trim() ? "Clear the filter to see all entries." : "No visible files in this directory."} />
            ) : visibleEntries.map((entry) => (
              <div key={entry.path} className={`item ${selectedFile === entry.path ? "active" : ""}`} onContextMenu={(e) => { e.preventDefault(); setCtxMenu({ x: e.clientX, y: e.clientY, entry }); }}>
                <button type="button" className="btn ghost small grow" onClick={() => void openEntry(entry)}>
                  {entry.is_dir ? <FolderOpen size={13} /> : <FileCode2 size={13} />}
                  <span className="path">{entry.name}</span>
                </button>
                <button type="button" className="btn ghost small" aria-label={`Rename ${entry.name}`} disabled={busy} onClick={() => void renameEntry(entry)}><Pencil size={12} /></button>
                <button type="button" className="btn ghost small" aria-label={`Delete ${entry.name}`} disabled={busy} onClick={() => void deleteEntry(entry)}><Trash2 size={12} /></button>
              </div>
            ))}
          </div>
        </section>

        <section className="ide-pane" aria-label="Local File Editor">
          <div className="ide-pane-head">
            {openTabs.length === 0 ? (
              <span className="path">Select a file to edit locally</span>
            ) : (
              <div className="tabs">
                {openTabs.map((tab) => (
                  <div key={tab.path} className="row" onContextMenu={(e) => { e.preventDefault(); setTabMenu({ x: e.clientX, y: e.clientY, path: tab.path }); }}>
                    <button type="button" className={selectedFile === tab.path ? "active" : ""} onClick={() => setSelectedFile(tab.path)}>
                      {tab.path.split("/").pop()}{tab.dirty ? " *" : ""}
                    </button>
                    <button type="button" className="btn ghost small" aria-label={`Close ${tab.path}`} onClick={() => closeTab(tab.path)}><X size={11} /></button>
                  </div>
                ))}
              </div>
            )}
          </div>
          {selectedFile ? (
            <>
              <LocalBreadcrumbs rootPath={rootPath} filePath={selectedFile} onSelectDir={(dir) => void loadDir(rootPath, dir)} />
              <MonacoCodePane
                path={selectedFile} value={content} readOnly={false}
                fontSize={ideSettings.fontSize} tabSize={ideSettings.tabSize}
                wordWrap={ideSettings.wordWrap} minimap={ideSettings.minimap}
                stickyScroll={stickyScroll}
                revealLine={revealTarget?.line} revealNonce={revealTarget?.nonce}
                onSaveShortcut={() => void saveFile()}
                onChange={(next) => { setOpenTabs((prev) => prev.map((tab) => (tab.path === selectedFile ? { ...tab, content: next, dirty: true } : tab))); }}
              />
            </>
          ) : (
            <EmptyState title="Local IDE Ready" how="Pick any file from the explorer to view and edit directly on disk (Ctrl+S to save)." />
          )}
        </section>
      </div>
      {showShell ? <LocalTerminalDrawer cwd={rootPath} /> : null}
    </div>
  );
}

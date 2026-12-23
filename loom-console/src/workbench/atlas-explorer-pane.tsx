import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ChevronDown,
  ChevronRight,
  ChevronsDownUp,
  FileCode2,
  FileJson,
  FilePlus,
  FileText,
  Folder,
  FolderOpen,
  FolderPlus,
  GitCommitHorizontal,
  Pencil,
  RefreshCw,
  Search,
  Trash2,
} from "lucide-react";
import { api } from "../core/api-client.ts";
import {
  atlasScanWorkspace,
  isDesktopApp,
  workspaceCreateEntry,
  workspaceDeleteEntry,
  workspaceListDir,
  workspacePickFolder,
  workspaceReadFile,
  workspaceRenameEntry,
  type AtlasFileEntry,
  type AtlasSymbolEntry,
  type WorkspaceDirEntry,
} from "../core/desktop-bridge.ts";
import { relTime, shortId } from "../core/format.ts";
import { pushToast, useConsoleStore } from "../core/store.ts";
import {
  openFileTab,
  requestRevealLine,
  setLocalWorkspace,
  updateStatusMeta,
  useWorkbenchStore,
} from "../core/workbench-store.ts";
import { Badge, EmptyState } from "../ui/shared.tsx";

interface TreeNode {
  name: string;
  path: string;
  isDir: boolean;
  size: number;
  children: TreeNode[];
}

interface GitStatusResp {
  branch?: string;
  staged?: string[];
  unstaged?: string[];
  untracked?: string[];
}

interface CommitEntry {
  sha: string;
  author?: string;
  timestamp?: string;
  subject?: string;
}

interface OutlineItem {
  name: string;
  kind: string;
  lineno: number;
}

interface InlineDraft {
  mode: "file" | "dir" | "rename";
  parentPath: string;
  targetPath?: string;
  value: string;
}

type GitBadgeKind = "M" | "U" | "S" | null;

const SYMBOL_PATTERNS: { kind: string; re: RegExp }[] = [
  { kind: "function", re: /^\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)/ },
  { kind: "class", re: /^\s*(?:export\s+(?:default\s+)?)?(?:abstract\s+)?class\s+([A-Za-z_$][\w$]*)/ },
  { kind: "interface", re: /^\s*(?:export\s+)?interface\s+([A-Za-z_$][\w$]*)/ },
  { kind: "type", re: /^\s*(?:export\s+)?type\s+([A-Za-z_$][\w$]*)\s*=/ },
  { kind: "const", re: /^\s*(?:export\s+)?const\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?\(/ },
  { kind: "def", re: /^\s*(?:async\s+)?def\s+([A-Za-z_]\w*)\s*\(/ },
  { kind: "class", re: /^\s*class\s+([A-Za-z_]\w*)/ },
  { kind: "fn", re: /^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?fn\s+([A-Za-z_]\w*)/ },
  { kind: "struct", re: /^\s*(?:pub(?:\([^)]*\))?\s+)?(?:struct|enum|trait)\s+([A-Za-z_]\w*)/ },
  { kind: "heading", re: /^(#{1,3})\s+(.+)$/ },
];

function parseActiveFileOutline(path: string, content: string): OutlineItem[] {
  if (!content) return [];
  const lower = path.toLowerCase();
  const isMd = lower.endsWith(".md");
  const out: OutlineItem[] = [];
  const lines = content.split("\n");
  for (let i = 0; i < lines.length && out.length < 80; i += 1) {
    const line = lines[i];
    if (isMd) {
      const hm = /^(#{1,3})\s+(.+)$/.exec(line);
      if (hm) {
        out.push({ name: hm[2].trim(), kind: `h${hm[1].length}`, lineno: i + 1 });
      }
      continue;
    }
    for (const pat of SYMBOL_PATTERNS) {
      if (pat.kind === "heading") continue;
      const m = pat.re.exec(line);
      if (m && m[1]) {
        out.push({ name: m[1], kind: pat.kind, lineno: i + 1 });
        break;
      }
    }
  }
  return out;
}

function buildTreeFromEntries(entries: { path: string; isDir: boolean; size?: number }[]): TreeNode[] {
  const roots: TreeNode[] = [];
  const dirMap = new Map<string, TreeNode>();

  const ensureDir = (dirPath: string): TreeNode => {
    const existing = dirMap.get(dirPath);
    if (existing) return existing;
    const parts = dirPath.split("/");
    const name = parts[parts.length - 1];
    const node: TreeNode = { name, path: dirPath, isDir: true, size: 0, children: [] };
    dirMap.set(dirPath, node);
    if (parts.length === 1) {
      roots.push(node);
    } else {
      const parent = ensureDir(parts.slice(0, -1).join("/"));
      parent.children.push(node);
    }
    return node;
  };

  for (const item of entries) {
    const clean = item.path.replace(/^\/+|\/+$/g, "");
    if (!clean) continue;
    if (item.isDir) {
      ensureDir(clean);
      continue;
    }
    const parts = clean.split("/");
    const name = parts[parts.length - 1];
    const fileNode: TreeNode = { name, path: clean, isDir: false, size: item.size ?? 0, children: [] };
    if (parts.length === 1) {
      roots.push(fileNode);
    } else {
      const parent = ensureDir(parts.slice(0, -1).join("/"));
      if (!parent.children.some((c) => c.path === clean)) {
        parent.children.push(fileNode);
      }
    }
  }

  const sortNodes = (nodes: TreeNode[]): TreeNode[] => {
    nodes.sort((a, b) => {
      if (a.isDir !== b.isDir) return a.isDir ? -1 : 1;
      return a.name.toLowerCase().localeCompare(b.name.toLowerCase());
    });
    for (const node of nodes) {
      if (node.isDir) sortNodes(node.children);
    }
    return nodes;
  };
  return sortNodes(roots);
}

function fileIconClass(name: string): string {
  const ext = name.split(".").pop()?.toLowerCase() || "";
  if (ext === "ts" || ext === "tsx") return "wb-ico-ts";
  if (ext === "js" || ext === "jsx" || ext === "mjs") return "wb-ico-js";
  if (ext === "py") return "wb-ico-py";
  if (ext === "rs") return "wb-ico-rs";
  if (ext === "json" || ext === "toml" || ext === "yml" || ext === "yaml") return "wb-ico-json";
  if (ext === "css" || ext === "scss") return "wb-ico-css";
  if (ext === "md" || ext === "txt") return "wb-ico-md";
  if (ext === "html") return "wb-ico-html";
  return "wb-ico-default";
}

function renderFileIcon(name: string) {
  const ext = name.split(".").pop()?.toLowerCase() || "";
  const cls = `wb-tree-ico ${fileIconClass(name)}`;
  if (ext === "json") return <FileJson size={13} className={cls} aria-hidden="true" />;
  if (ext === "md" || ext === "txt") return <FileText size={13} className={cls} aria-hidden="true" />;
  return <FileCode2 size={13} className={cls} aria-hidden="true" />;
}

function joinRel(parent: string, name: string): string {
  const cleanName = name.trim().replace(/^\/+|\/+$/g, "");
  if (!parent) return cleanName;
  return `${parent.replace(/\/+$/, "")}/${cleanName}`;
}

export interface AtlasExplorerPaneProps {
  projectId: string;
  projectName?: string;
  rootPath?: string;
}

export function AtlasExplorerPane({ projectId, projectName, rootPath }: AtlasExplorerPaneProps) {
  const { token, desktopSessionActive } = useConsoleStore();
  const { tabs, activeTabId, localWorkspaceRoot, localWorkspaceName } = useWorkbenchStore();

  const [files, setFiles] = useState<AtlasFileEntry[]>([]);
  const [localEntries, setLocalEntries] = useState<WorkspaceDirEntry[]>([]);
  const [symbols, setSymbols] = useState<AtlasSymbolEntry[]>([]);
  const [gitMap, setGitMap] = useState<Record<string, GitBadgeKind>>({});
  const [commits, setCommits] = useState<CommitEntry[]>([]);
  const [cacheHit, setCacheHit] = useState<boolean | null>(null);
  const [source, setSource] = useState<"local" | "atlas-rust" | "api-valkey" | null>(null);
  const [filter, setFilter] = useState("");
  const [loading, setLoading] = useState(false);

  const [rootExpanded, setRootExpanded] = useState(true);
  const [expandedDirs, setExpandedDirs] = useState<Set<string>>(() => new Set());
  const [outlineOpen, setOutlineOpen] = useState(true);
  const [timelineOpen, setTimelineOpen] = useState(false);
  const [draft, setDraft] = useState<InlineDraft | null>(null);

  const desktop = isDesktopApp();
  const usingLocal = desktop && Boolean(localWorkspaceRoot);
  const effectiveName = usingLocal
    ? localWorkspaceName || localWorkspaceRoot.split(/[\\/]/).pop() || "Workspace"
    : projectName || projectId || "Workspace";
  const effectiveRoot = usingLocal ? localWorkspaceRoot : rootPath || "";

  const activeFileTab = useMemo(() => {
    const tab = tabs.find((t) => t.id === activeTabId);
    return tab && tab.kind === "file" ? tab : null;
  }, [tabs, activeTabId]);

  const loadLocalDir = useCallback(async (relDir?: string) => {
    if (!localWorkspaceRoot) return;
    const rows = await workspaceListDir(localWorkspaceRoot, relDir);
    setLocalEntries((prev) => {
      if (!relDir) return rows;
      const prefix = `${relDir.replace(/\/+$/, "")}/`;
      const keep = prev.filter((item) => {
        const clean = item.path.replace(/^\/+/, "");
        return !clean.startsWith(prefix);
      });
      return [...keep, ...rows];
    });
  }, [localWorkspaceRoot]);

  const scan = useCallback(async (refresh = false) => {
    if (usingLocal) {
      setLoading(true);
      try {
        await loadLocalDir();
        setSource("local");
        setCacheHit(null);
        setSymbols([]);
      } catch (err) {
        pushToast(err instanceof Error ? err.message : "Failed to list local folder", "bad");
        setLocalEntries([]);
      } finally {
        setLoading(false);
      }
      return;
    }

    if (!projectId || (!token && !desktopSessionActive)) {
      setFiles([]);
      setSymbols([]);
      return;
    }

    setLoading(true);
    try {
      if (desktop && rootPath) {
        try {
          const native = await atlasScanWorkspace(rootPath, 1000);
          setFiles(native.files);
          setSymbols(native.symbols);
          setCacheHit(native.cache_hit);
          setSource("atlas-rust");
          setExpandedDirs((prev) => {
            if (prev.size > 0) return prev;
            const next = new Set<string>();
            for (const f of native.files) {
              const slash = f.path.indexOf("/");
              if (slash > 0) next.add(f.path.slice(0, slash));
            }
            return next;
          });
          return;
        } catch {
          // Fall back to API Valkey RepoMap when native command is unavailable.
        }
      }
      const qs = refresh ? "?refresh=true" : "";
      const res = await api.get<{
        cache_hit?: boolean;
        files?: AtlasFileEntry[];
        symbols?: AtlasSymbolEntry[];
      }>(`/api/projects/${encodeURIComponent(projectId)}/files/map${qs}`);
      const nextFiles = Array.isArray(res?.files) ? res.files : [];
      setFiles(nextFiles);
      setSymbols(Array.isArray(res?.symbols) ? res.symbols : []);
      setCacheHit(Boolean(res?.cache_hit));
      setSource("api-valkey");
      setExpandedDirs((prev) => {
        if (prev.size > 0) return prev;
        const next = new Set<string>();
        for (const f of nextFiles) {
          const slash = f.path.indexOf("/");
          if (slash > 0) next.add(f.path.slice(0, slash));
        }
        return next;
      });
    } catch {
      setFiles([]);
      setSymbols([]);
      setCacheHit(null);
      setSource(null);
    } finally {
      setLoading(false);
    }
  }, [usingLocal, loadLocalDir, projectId, rootPath, token, desktopSessionActive, desktop]);

  const loadGitMeta = useCallback(async () => {
    if (!projectId || (!token && !desktopSessionActive)) {
      setGitMap({});
      setCommits([]);
      return;
    }
    const pid = encodeURIComponent(projectId);
    const [stRes, cmRes] = await Promise.all([
      api.get<GitStatusResp>(`/api/projects/${pid}/git/status`).catch(() => null),
      api.get<CommitEntry[]>(`/api/projects/${pid}/git/commits?limit=15`).catch(() => []),
    ]);
    if (stRes) {
      const nextMap: Record<string, GitBadgeKind> = {};
      for (const p of stRes.unstaged || []) nextMap[p] = "M";
      for (const p of stRes.untracked || []) nextMap[p] = "U";
      for (const p of stRes.staged || []) nextMap[p] = "S";
      setGitMap(nextMap);
      if (stRes.branch) {
        updateStatusMeta({ branch: stRes.branch });
      }
    }
    setCommits(Array.isArray(cmRes) ? cmRes : []);
  }, [projectId, token, desktopSessionActive]);

  useEffect(() => {
    void scan(false);
  }, [scan]);

  useEffect(() => {
    void loadGitMeta();
  }, [loadGitMeta]);

  const handleOpenFolder = useCallback(async () => {
    if (!desktop) {
      pushToast("Native folder picker requires AIDE Desktop. Select a project workspace above.", "info");
      return;
    }
    try {
      const picked = await workspacePickFolder();
      if (picked) {
        setLocalWorkspace(picked);
        setExpandedDirs(new Set());
        pushToast(`Opened workspace ${picked}`, "good");
      }
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to open folder", "bad");
    }
  }, [desktop]);

  useEffect(() => {
    const onOpen = () => void handleOpenFolder();
    const onNew = () => setDraft({ mode: "file", parentPath: "", value: "" });
    window.addEventListener("aide:open-folder", onOpen);
    window.addEventListener("aide:explorer-new-file", onNew);
    return () => {
      window.removeEventListener("aide:open-folder", onOpen);
      window.removeEventListener("aide:explorer-new-file", onNew);
    };
  }, [handleOpenFolder]);

  const openFile = async (relPath: string, name: string) => {
    try {
      if (usingLocal) {
        const res = await workspaceReadFile(localWorkspaceRoot, relPath);
        openFileTab(relPath, name, res.content, false, "local");
        return;
      }
      const res = await api.get<{ content?: string }>(
        `/api/projects/${encodeURIComponent(projectId)}/files/content?path=${encodeURIComponent(relPath)}`,
      );
      openFileTab(relPath, name, res?.content ?? "", false, source || "api-valkey");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to open file", "bad");
    }
  };

  const toggleDir = async (dirPath: string) => {
    const willExpand = !expandedDirs.has(dirPath);
    setExpandedDirs((prev) => {
      const next = new Set(prev);
      if (willExpand) next.add(dirPath);
      else next.delete(dirPath);
      return next;
    });
    if (willExpand && usingLocal) {
      try {
        await loadLocalDir(dirPath);
      } catch (err) {
        pushToast(err instanceof Error ? err.message : "Failed to read folder", "bad");
      }
    }
  };

  const submitDraft = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!draft) return;
    const rawName = draft.value.trim();
    if (!rawName) {
      setDraft(null);
      return;
    }
    try {
      if (draft.mode === "rename" && draft.targetPath) {
        if (!usingLocal) {
          pushToast("Rename requires a local Desktop workspace.", "info");
          setDraft(null);
          return;
        }
        const parent = draft.parentPath;
        const nextRel = joinRel(parent, rawName);
        await workspaceRenameEntry(localWorkspaceRoot, draft.targetPath, nextRel);
        pushToast(`Renamed to ${rawName}`, "good");
      } else {
        const rel = joinRel(draft.parentPath, rawName);
        const isDir = draft.mode === "dir";
        if (usingLocal) {
          await workspaceCreateEntry(localWorkspaceRoot, rel, isDir);
        } else {
          const apiTarget = isDir ? `${rel}/.gitkeep` : rel;
          await api.put(`/api/projects/${encodeURIComponent(projectId)}/files/content`, {
            path: apiTarget,
            content: "",
          });
        }
        if (draft.parentPath) {
          setExpandedDirs((prev) => new Set(prev).add(draft.parentPath));
        }
        pushToast(`Created ${rawName}`, "good");
        if (!isDir) {
          openFileTab(rel, rawName.split("/").pop() || rawName, "", false, usingLocal ? "local" : "api-valkey");
        }
      }
      setDraft(null);
      await scan(true);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Workspace operation failed", "bad");
    }
  };

  const handleDelete = async (node: TreeNode) => {
    if (!usingLocal) {
      pushToast("Delete requires a local Desktop workspace.", "info");
      return;
    }
    try {
      await workspaceDeleteEntry(localWorkspaceRoot, node.path);
      pushToast(`Deleted ${node.name}`, "good");
      await scan(true);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Delete failed", "bad");
    }
  };

  const q = filter.trim().toLowerCase();

  const treeNodes = useMemo(() => {
    if (usingLocal) {
      const normalized = localEntries
        .map((e) => ({ path: e.path.replace(/\\/g, "/"), isDir: e.is_dir, size: e.size }))
        .filter((e) => !q || e.path.toLowerCase().includes(q));
      return buildTreeFromEntries(normalized);
    }
    const normalized = files
      .filter((f) => !q || f.path.toLowerCase().includes(q))
      .slice(0, 400)
      .map((f) => ({ path: f.path, isDir: false, size: f.size }));
    return buildTreeFromEntries(normalized);
  }, [usingLocal, localEntries, files, q]);

  const outlineItems = useMemo<OutlineItem[]>(() => {
    if (!activeFileTab) return [];
    const parsed = parseActiveFileOutline(activeFileTab.path, activeFileTab.content ?? "");
    if (parsed.length > 0) return parsed;
    return symbols
      .filter((s) => s.file_path === activeFileTab.path)
      .map((s) => ({ name: s.name, kind: s.kind, lineno: s.lineno }));
  }, [activeFileTab, symbols]);

  const renderNodes = (nodes: TreeNode[], depth: number): React.ReactNode => {
    return nodes.map((node) => {
      const depthClass = `wb-depth-${Math.min(depth, 10)}`;
      const isExpanded = Boolean(q) || expandedDirs.has(node.path);
      const gitStatus = gitMap[node.path] || null;
      const isSelected = activeFileTab?.path === node.path;

      if (draft?.mode === "rename" && draft.targetPath === node.path) {
        return (
          <form key={node.path} className={`wb-tree-draft ${depthClass}`} onSubmit={(e) => void submitDraft(e)}>
            <input
              type="text"
              autoFocus
              aria-label={`Rename ${node.name}`}
              value={draft.value}
              onChange={(e) => setDraft({ ...draft, value: e.target.value })}
              onKeyDown={(e) => {
                if (e.key === "Escape") setDraft(null);
              }}
              onBlur={() => setDraft(null)}
            />
          </form>
        );
      }

      if (node.isDir) {
        return (
          <div key={node.path} role="treeitem" aria-expanded={isExpanded}>
            <div className="wb-tree-row">
              <button
                type="button"
                className={`wb-tree-item ${depthClass}`}
                title={node.path}
                onClick={() => void toggleDir(node.path)}
              >
                {isExpanded ? <ChevronDown size={13} aria-hidden="true" /> : <ChevronRight size={13} aria-hidden="true" />}
                {isExpanded ? (
                  <FolderOpen size={13} className="wb-ico-folder" aria-hidden="true" />
                ) : (
                  <Folder size={13} className="wb-ico-folder" aria-hidden="true" />
                )}
                <span className="wb-tree-name">{node.name}</span>
              </button>
              <div className="wb-tree-row-actions">
                <button
                  type="button"
                  className="wb-tiny-btn"
                  aria-label={`New file in ${node.name}`}
                  title="New File"
                  onClick={() => {
                    setExpandedDirs((prev) => new Set(prev).add(node.path));
                    setDraft({ mode: "file", parentPath: node.path, value: "" });
                  }}
                >
                  <FilePlus size={11} />
                </button>
                <button
                  type="button"
                  className="wb-tiny-btn"
                  aria-label={`New folder in ${node.name}`}
                  title="New Folder"
                  onClick={() => {
                    setExpandedDirs((prev) => new Set(prev).add(node.path));
                    setDraft({ mode: "dir", parentPath: node.path, value: "" });
                  }}
                >
                  <FolderPlus size={11} />
                </button>
                {usingLocal ? (
                  <button
                    type="button"
                    className="wb-tiny-btn"
                    aria-label={`Delete ${node.name}`}
                    title="Delete"
                    onClick={() => void handleDelete(node)}
                  >
                    <Trash2 size={11} />
                  </button>
                ) : null}
              </div>
            </div>
            {isExpanded ? (
              <div role="group">
                {draft && (draft.mode === "file" || draft.mode === "dir") && draft.parentPath === node.path ? (
                  <form className={`wb-tree-draft wb-depth-${Math.min(depth + 1, 10)}`} onSubmit={(e) => void submitDraft(e)}>
                    <input
                      type="text"
                      autoFocus
                      placeholder={draft.mode === "dir" ? "Folder name..." : "File name..."}
                      aria-label={draft.mode === "dir" ? "New folder name" : "New file name"}
                      value={draft.value}
                      onChange={(e) => setDraft({ ...draft, value: e.target.value })}
                      onKeyDown={(e) => {
                        if (e.key === "Escape") setDraft(null);
                      }}
                    />
                  </form>
                ) : null}
                {renderNodes(node.children, depth + 1)}
              </div>
            ) : null}
          </div>
        );
      }

      const parentPath = node.path.includes("/") ? node.path.slice(0, node.path.lastIndexOf("/")) : "";

      return (
        <div key={node.path} className={`wb-tree-row ${isSelected ? "selected" : ""}`} role="treeitem">
          <button
            type="button"
            className={`wb-tree-item ${depthClass} ${isSelected ? "active" : ""}`}
            title={node.path}
            onClick={() => void openFile(node.path, node.name)}
          >
            <span className="wb-tree-spacer" aria-hidden="true" />
            {renderFileIcon(node.name)}
            <span className="wb-tree-name">{node.name}</span>
            {gitStatus ? (
              <span className={`wb-git-badge wb-git-${gitStatus}`} aria-label={`Git status ${gitStatus}`}>
                {gitStatus}
              </span>
            ) : null}
          </button>
          {usingLocal ? (
            <div className="wb-tree-row-actions">
              <button
                type="button"
                className="wb-tiny-btn"
                aria-label={`Rename ${node.name}`}
                title="Rename"
                onClick={() => setDraft({ mode: "rename", parentPath, targetPath: node.path, value: node.name })}
              >
                <Pencil size={11} />
              </button>
              <button
                type="button"
                className="wb-tiny-btn"
                aria-label={`Delete ${node.name}`}
                title="Delete"
                onClick={() => void handleDelete(node)}
              >
                <Trash2 size={11} />
              </button>
            </div>
          ) : null}
        </div>
      );
    });
  };

  if (!projectId && !usingLocal) {
    return (
      <div className="wb-side-section" aria-label="Atlas Fast Explorer">
        <div className="wb-side-head">
          <span>EXPLORER</span>
          <button
            type="button"
            className="wb-tiny-btn"
            aria-label="Open Folder..."
            title="Open Folder..."
            onClick={() => void handleOpenFolder()}
          >
            <FolderOpen size={13} />
          </button>
        </div>
        <EmptyState title="No folder opened" how="Select a project workspace or click Open Folder." />
        <button type="button" className="btn small primary" onClick={() => void handleOpenFolder()}>
          <FolderOpen size={13} /> Open Folder...
        </button>
      </div>
    );
  }

  return (
    <div className="wb-side-section wb-explorer-pane" aria-label="Atlas Fast Explorer">
      <div className="wb-side-head">
        <span>EXPLORER</span>
        <div className="wb-explorer-tools">
          <button
            type="button"
            className="wb-tiny-btn"
            aria-label="Open Folder..."
            title="Open Folder..."
            onClick={() => void handleOpenFolder()}
          >
            <FolderOpen size={13} />
          </button>
          <button
            type="button"
            className="wb-tiny-btn"
            aria-label="New File"
            title="New File"
            onClick={() => {
              setRootExpanded(true);
              setDraft({ mode: "file", parentPath: "", value: "" });
            }}
          >
            <FilePlus size={13} />
          </button>
          <button
            type="button"
            className="wb-tiny-btn"
            aria-label="New Folder"
            title="New Folder"
            onClick={() => {
              setRootExpanded(true);
              setDraft({ mode: "dir", parentPath: "", value: "" });
            }}
          >
            <FolderPlus size={13} />
          </button>
          <button
            type="button"
            className="wb-tiny-btn"
            aria-label="Collapse All"
            title="Collapse All Folders"
            onClick={() => setExpandedDirs(new Set())}
          >
            <ChevronsDownUp size={13} />
          </button>
          <button
            type="button"
            className="wb-tiny-btn"
            aria-label="Refresh Atlas Explorer"
            title="Refresh"
            onClick={() => {
              void scan(true);
              void loadGitMeta();
            }}
          >
            <RefreshCw size={12} />
          </button>
        </div>
      </div>

      <div className="wb-side-search">
        <Search size={12} aria-hidden="true" />
        <input
          type="search"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          placeholder="Filter files..."
          aria-label="Filter Atlas files"
        />
      </div>

      <div className="wb-explorer-scroll">
        <button
          type="button"
          className="wb-accordion-head wb-workspace-head"
          aria-expanded={rootExpanded}
          title={effectiveRoot || effectiveName}
          onClick={() => setRootExpanded((v) => !v)}
        >
          {rootExpanded ? <ChevronDown size={13} aria-hidden="true" /> : <ChevronRight size={13} aria-hidden="true" />}
          <span className="wb-workspace-label">{effectiveName} (WORKSPACE)</span>
          <span className="spacer" />
          {source ? (
            <Badge tone={source === "local" || cacheHit ? "good" : "info"}>
              {source === "local" ? "Local" : source === "atlas-rust" ? "Rust" : cacheHit ? "Valkey Hit" : "Indexed"}
            </Badge>
          ) : null}
        </button>

        {rootExpanded ? (
          <div className="wb-tree-list" role="tree" aria-label="Indexed workspace files">
            {draft && (draft.mode === "file" || draft.mode === "dir") && draft.parentPath === "" ? (
              <form className="wb-tree-draft wb-depth-0" onSubmit={(e) => void submitDraft(e)}>
                <input
                  type="text"
                  autoFocus
                  placeholder={draft.mode === "dir" ? "Folder name..." : "File name..."}
                  aria-label={draft.mode === "dir" ? "New folder name" : "New file name"}
                  value={draft.value}
                  onChange={(e) => setDraft({ ...draft, value: e.target.value })}
                  onKeyDown={(e) => {
                    if (e.key === "Escape") setDraft(null);
                  }}
                />
              </form>
            ) : null}
            {loading ? <div className="muted small wb-tree-note">Scanning workspace...</div> : null}
            {!loading && treeNodes.length === 0 ? (
              <div className="muted small wb-tree-note">No indexed files match.</div>
            ) : (
              renderNodes(treeNodes, 0)
            )}
          </div>
        ) : null}
      </div>

      <div className="wb-explorer-accordions">
        <section className="wb-accordion" aria-label="Outline">
          <button
            type="button"
            className="wb-accordion-head"
            aria-expanded={outlineOpen}
            onClick={() => setOutlineOpen((v) => !v)}
          >
            {outlineOpen ? <ChevronDown size={13} aria-hidden="true" /> : <ChevronRight size={13} aria-hidden="true" />}
            <span>OUTLINE</span>
            <span className="spacer" />
            <span className="muted small">{activeFileTab ? outlineItems.length : 0}</span>
          </button>
          {outlineOpen ? (
            <div className="wb-accordion-body">
              {!activeFileTab ? (
                <div className="muted small">Open a file to view its outline.</div>
              ) : outlineItems.length === 0 ? (
                <div className="muted small">No symbols in {activeFileTab.title}.</div>
              ) : (
                outlineItems.map((sym) => (
                  <button
                    key={`${sym.kind}:${sym.name}:${sym.lineno}`}
                    type="button"
                    className="wb-symbol-item"
                    onClick={() => requestRevealLine(activeFileTab.path, sym.lineno)}
                  >
                    <span className="wb-symbol-kind">{sym.kind}</span>
                    <span className="mono wb-symbol-name">{sym.name}</span>
                    <span className="muted small">L{sym.lineno}</span>
                  </button>
                ))
              )}
            </div>
          ) : null}
        </section>

        <section className="wb-accordion" aria-label="Timeline">
          <button
            type="button"
            className="wb-accordion-head"
            aria-expanded={timelineOpen}
            onClick={() => setTimelineOpen((v) => !v)}
          >
            {timelineOpen ? <ChevronDown size={13} aria-hidden="true" /> : <ChevronRight size={13} aria-hidden="true" />}
            <span>TIMELINE</span>
            <span className="spacer" />
            <span className="muted small">{commits.length}</span>
          </button>
          {timelineOpen ? (
            <div className="wb-accordion-body">
              {commits.length === 0 ? (
                <div className="muted small">No recent commits.</div>
              ) : (
                commits.map((cm) => (
                  <div key={cm.sha} className="wb-timeline-item" title={cm.subject || cm.sha}>
                    <GitCommitHorizontal size={12} className="wb-timeline-ico" aria-hidden="true" />
                    <div className="wb-timeline-text">
                      <span className="wb-timeline-subj">{cm.subject || shortId(cm.sha)}</span>
                      <span className="muted small mono">
                        {shortId(cm.sha)} {cm.timestamp ? relTime(cm.timestamp) : ""}
                      </span>
                    </div>
                  </div>
                ))
              )}
            </div>
          ) : null}
        </section>
      </div>
    </div>
  );
}

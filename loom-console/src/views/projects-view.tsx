import { useCallback, useEffect, useRef, useState } from "react";
import { Archive, Delete, FolderOpen, FolderPlus, RefreshCw, Server, Sparkles, Trash2, Upload } from "lucide-react";
import { api } from "../core/api-client.ts";
import { pushToast, setProjectId, setState, useConsoleStore, type ProjectSummary } from "../core/store.ts";
import { navigate } from "../routes.ts";
import { Badge, Card, EmptyState, ErrorState, LoadingState } from "../ui/shared.tsx";
import { ProjectAutopilotView } from "./project-autopilot-view.tsx";

interface DiscoveredWorkspace {
  name: string;
  path: string;
  kind: "code-workspace" | "directory";
  folders_count?: number;
}

function toDiscoveredItem(raw: unknown, fallbackKind: "code-workspace" | "directory"): DiscoveredWorkspace | null {
  if (typeof raw === "string" && raw.trim()) {
    const trimmed = raw.trim();
    const parts = trimmed.split(/[/\\]/).filter(Boolean);
    const name = parts[parts.length - 1] || trimmed;
    const kind = trimmed.endsWith(".code-workspace") ? "code-workspace" : fallbackKind;
    return { name, path: trimmed, kind };
  }
  if (raw && typeof raw === "object" && "path" in raw) {
    const obj = raw as { path?: unknown; name?: unknown; kind?: unknown; type?: unknown; folders_count?: unknown };
    const path = typeof obj.path === "string" ? obj.path.trim() : "";
    if (!path) return null;
    const parts = path.split(/[/\\]/).filter(Boolean);
    const name = typeof obj.name === "string" && obj.name.trim() ? obj.name.trim() : parts[parts.length - 1] || path;
    const rawKind = String(obj.kind || obj.type || "").toLowerCase();
    const kind: "code-workspace" | "directory" =
      rawKind === "code-workspace" || rawKind === "workspace" || rawKind === "file" || path.endsWith(".code-workspace")
        ? "code-workspace"
        : fallbackKind;
    const folders_count = typeof obj.folders_count === "number" ? obj.folders_count : undefined;
    return { name, path, kind, folders_count };
  }
  return null;
}

function normalizeDiscoveredWorkspaces(raw: unknown): DiscoveredWorkspace[] {
  const collected: DiscoveredWorkspace[] = [];
  if (Array.isArray(raw)) {
    for (const item of raw) {
      const parsed = toDiscoveredItem(item, "directory");
      if (parsed) collected.push(parsed);
    }
  } else if (raw && typeof raw === "object") {
    const obj = raw as Record<string, unknown>;
    const groups: Array<{ key: string; kind: "code-workspace" | "directory" }> = [
      { key: "workspaces", kind: "code-workspace" },
      { key: "files", kind: "code-workspace" },
      { key: "directories", kind: "directory" },
      { key: "dirs", kind: "directory" },
      { key: "projects", kind: "directory" },
      { key: "items", kind: "directory" },
      { key: "entries", kind: "directory" },
    ];
    for (const { key, kind } of groups) {
      const list = obj[key];
      if (!Array.isArray(list)) continue;
      for (const item of list) {
        const parsed = toDiscoveredItem(item, kind);
        if (parsed) collected.push(parsed);
      }
    }
  }
  const seen = new Set<string>();
  return collected.filter((item) => {
    if (seen.has(item.path)) return false;
    seen.add(item.path);
    return true;
  });
}

function parseWorkspaceJsonObject(raw: string): Record<string, unknown> {
  const cleaned = raw
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/(^|\s)\/\/[^\n]*/g, "$1")
    .replace(/,(\s*[}\]])/g, "$1");
  const parsed = JSON.parse(cleaned) as unknown;
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
    throw new Error("Workspace file must contain a JSON object");
  }
  return parsed as Record<string, unknown>;
}

async function readFileText(file: File): Promise<string> {
  if (typeof file.text === "function") {
    return file.text();
  }
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(typeof reader.result === "string" ? reader.result : "");
    reader.onerror = () => reject(reader.error || new Error("Failed to read workspace file"));
    reader.readAsText(file);
  });
}

function DiscoveredWorkspacesPanel({
  items,
  onSelect,
  onImport,
  onClose,
}: {
  items: DiscoveredWorkspace[];
  onSelect: (path: string) => void;
  onImport: (item: DiscoveredWorkspace) => void;
  onClose: () => void;
}) {
  return (
    <div className="ws-browse-panel" aria-label="Discovered server workspaces">
      <div className="ws-browse-head">
        <strong className="small">Discovered Workspaces &amp; Directories ({items.length})</strong>
        <button className="btn small ghost" type="button" onClick={onClose}>
          Close
        </button>
      </div>
      {items.length === 0 ? (
        <EmptyState
          title="No workspaces found on server"
          how="Place a .code-workspace file or repository folder in the server workspace root."
        />
      ) : (
        <ul className="ws-browse-list">
          {items.map((item) => (
            <li key={item.path} className="ws-browse-row">
              <button
                type="button"
                className="ws-browse-select"
                onClick={() => onSelect(item.path)}
              >
                <FolderOpen size={14} aria-hidden="true" />
                <span>{item.name}</span>
                <Badge tone={item.kind === "code-workspace" ? "violet" : "info"}>{item.kind}</Badge>
                {typeof item.folders_count === "number" ? (
                  <span className="muted small">{item.folders_count} folder(s)</span>
                ) : null}
                <span className="path">{item.path}</span>
              </button>
              <button className="btn small" type="button" onClick={() => onImport(item)}>
                Import
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function ProjectsView({ projectId }: { projectId?: string }) {
  if (projectId) {
    return <ProjectAutopilotView projectId={projectId} />;
  }
  return <ProjectsPortfolioView />;
}

function ProjectsPortfolioView() {
  const { projects } = useConsoleStore();
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [id, setId] = useState("");
  const [name, setName] = useState("");
  const [rootPath, setRootPath] = useState("");
  const [wsPath, setWsPath] = useState("");
  const [syncing, setSyncing] = useState(false);
  const [syncStatus, setSyncStatus] = useState<{ ok: boolean; message: string } | null>(null);
  const [importingFile, setImportingFile] = useState(false);
  const [browsingServer, setBrowsingServer] = useState(false);
  const [browseOpen, setBrowseOpen] = useState(false);
  const [discovered, setDiscovered] = useState<DiscoveredWorkspace[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [showArchived, setShowArchived] = useState(false);
  const [deletingAll, setDeletingAll] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    try {
      const rows = await api.get<ProjectSummary[]>(`/api/projects?include_archived=${showArchived}`);
      setState({ projects: Array.isArray(rows) ? rows : [] });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load projects");
    } finally {
      setLoading(false);
    }
  }, [showArchived]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await api.post("/api/projects", {
        id: id.trim(),
        name: name.trim(),
        root_path: rootPath.trim(),
      });
      pushToast(`Workspace "${name}" created`, "good");
      setProjectId(id.trim());
      setId("");
      setName("");
      setRootPath("");
      void load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Create failed", "bad");
    }
  };

  const handleImportWorkspace = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!wsPath.trim()) return;
    try {
      const res = await api.post<{ total?: number; created?: unknown[] }>("/api/projects/import-workspace", {
        workspace_path: wsPath.trim(),
      });
      pushToast(`Imported ${res.created?.length ?? 0} of ${res.total ?? 0} workspace folder(s)`, "good");
      setWsPath("");
      void load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Workspace import failed", "bad");
    }
  };

  const handleFileImport = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setImportingFile(true);
    try {
      const rawText = await readFileText(file);
      const workspaceJson = parseWorkspaceJsonObject(rawText);
      const res = await api.post<{ total?: number; created?: unknown[] }>("/api/projects/import-workspace", {
        workspace_json: workspaceJson,
      });
      pushToast(`Imported ${res.created?.length ?? 0} of ${res.total ?? 0} workspace folder(s) from ${file.name}`, "good");
      void load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Workspace file import failed", "bad");
    } finally {
      setImportingFile(false);
    }
  };

  const handleBrowseServer = async () => {
    setBrowsingServer(true);
    try {
      const raw = await api.get<unknown>("/api/projects/browse-workspaces");
      setDiscovered(normalizeDiscoveredWorkspaces(raw));
      setBrowseOpen(true);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to browse server workspaces", "bad");
    } finally {
      setBrowsingServer(false);
    }
  };

  const handleDirectImport = async (item: DiscoveredWorkspace) => {
    try {
      const payload =
        item.kind === "code-workspace" || item.path.endsWith(".code-workspace")
          ? { workspace_path: item.path }
          : { folders: [{ path: item.path, name: item.name }] };
      const res = await api.post<{ total?: number; created?: unknown[] }>("/api/projects/import-workspace", payload);
      pushToast(`Imported ${res.created?.length ?? 0} of ${res.total ?? 0} workspace folder(s)`, "good");
      setWsPath(item.path);
      void load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Workspace import failed", "bad");
    }
  };

  const handleSyncWorkspace = async () => {
    setSyncing(true);
    try {
      const body = wsPath.trim() ? { workspace_path: wsPath.trim() } : {};
      const res = await api.post<{ synced?: number; updated?: number; total?: number; message?: string }>(
        "/api/projects/sync-workspace",
        body,
      );
      const count = res?.synced ?? res?.updated ?? res?.total ?? 0;
      const msg = res?.message || `Synced ${count} workspace folder(s)`;
      setSyncStatus({ ok: true, message: msg });
      pushToast(msg, "good");
      void load();
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Workspace sync failed";
      setSyncStatus({ ok: false, message: msg });
      pushToast(msg, "bad");
    } finally {
      setSyncing(false);
    }
  };

  const handleArchiveProject = async (projectId: string) => {
    if (!window.confirm(`Archive "${projectId}"? It will be hidden from the workspace list.`)) return;
    try {
      await api.post(`/api/projects/${encodeURIComponent(projectId)}/archive`);
      pushToast(`Archived "${projectId}"`, "good");
      void load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Archive failed", "bad");
    }
  };

  const handleDeleteProject = async (projectId: string) => {
    if (!window.confirm(`Delete "${projectId}"? This requires high-risk approval.`)) return;
    try {
      const res = await api.del<{ status?: string }>(`/api/projects/${encodeURIComponent(projectId)}`);
      pushToast(res?.status === "pending_approval"
        ? `Delete requested for "${projectId}" - awaiting approval`
        : `Deleted "${projectId}"`, "good");
      void load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Delete failed", "bad");
    }
  };

  const handleDeleteAll = async () => {
    if (!window.confirm("Delete ALL workspaces? This cannot be undone.")) return;
    setDeletingAll(true);
    try {
      const active = projects.filter(p => !p.archived_at && !p.deleted_at);
      for (const p of active) {
        await api.del(`/api/projects/${encodeURIComponent(p.id)}`);
      }
      pushToast(`Deleted ${active.length} workspace(s)`, "good");
      void load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Delete all failed", "bad");
    } finally {
      setDeletingAll(false);
    }
  };

  if (loading) return <LoadingState label="Loading Workspaces..." />;
  if (error) return <ErrorState message={error} onRetry={load} />;

  return (
    <div className="stack">
      <div className="row">
        <div className="grow">
          <h1>Projects &amp; Workspaces</h1>
          <p className="muted small">Manage repositories, mount points, and open any project's Autopilot cockpit.</p>
        </div>
        <div className="row gap-sm">
          <label className="field small">
            <input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} />
            <span>Show archived</span>
          </label>
          <button className="btn small destructive" type="button" disabled={deletingAll} onClick={handleDeleteAll}>
            <Trash2 size={13} />
            <span>{deletingAll ? "Deleting..." : "Delete All"}</span>
          </button>
          <button className="btn small" type="button" disabled={syncing} onClick={handleSyncWorkspace}>
            <RefreshCw size={13} />
            <span>{syncing ? "Syncing..." : "Sync .code-workspace"}</span>
          </button>
        </div>
      </div>

      {syncStatus ? (
        <div className={syncStatus.ok ? "notice" : "notice bad"} role="status">
          {syncStatus.message}
        </div>
      ) : null}

      {projects.length === 0 ? (
        <EmptyState title="No projects yet" how="Create one below to start planning missions and coding." />
      ) : (
        <div className="card-grid">
          {projects.map((p) => (
            <Card
              key={p.id}
              title={p.name}
              sub={p.id}
              className={p.archived_at ? "archived" : undefined}
              actions={
                <div className="entity-actions">
                  <Badge tone={p.active === false ? "muted" : p.archived_at ? "muted" : "good"}>
                    {p.archived_at ? "Archived" : p.status || "active"}
                  </Badge>
                  {p.archived_at ? (
                    <>
                      <button
                        className="btn small destructive"
                        type="button"
                        onClick={() => handleDeleteProject(p.id)}
                      >
                        <Delete size={13} /> Delete
                      </button>
                    </>
                  ) : (
                    <>
                      <button
                        className="btn small"
                        type="button"
                        onClick={() => handleArchiveProject(p.id)}
                      >
                        <Archive size={13} /> Archive
                      </button>
                      <button
                        className="btn small destructive"
                        type="button"
                        onClick={() => handleDeleteProject(p.id)}
                      >
                        <Trash2 size={13} /> Delete
                      </button>
                    </>
                  )}
                </div>
              }
            >
              <div className="stack">
                <div className="path">{p.root_path}</div>
                <div className="entity-actions">
                  {!p.archived_at && (
                    <>
                      <button
                        className="btn small primary"
                        type="button"
                        onClick={() => {
                          setProjectId(p.id);
                          navigate(`/projects/${encodeURIComponent(p.id)}`);
                        }}
                      >
                        <Sparkles size={13} />
                        <span>Open Autopilot</span>
                      </button>
                      <button
                        className="btn small"
                        type="button"
                        onClick={() => {
                          setProjectId(p.id);
                          navigate("/tasks");
                        }}
                      >
                        Board
                      </button>
                    </>
                  )}
                </div>
              </div>
            </Card>
          ))}
        </div>
      )}

      <Card title="Import VS Code / Antigravity Workspace" sub="Load all folders from a .code-workspace file">
        <form className="row" onSubmit={handleImportWorkspace}>
          <input
            className="grow"
            value={wsPath}
            onChange={(e) => setWsPath(e.target.value)}
            placeholder="Path to *.code-workspace (e.g. /projects/dev.code-workspace)"
            required
          />
          <button className="btn primary" type="submit">Import Workspace</button>
          <button
            className="btn"
            type="button"
            disabled={importingFile}
            onClick={() => fileInputRef.current?.click()}
          >
            <Upload size={14} />
            <span>{importingFile ? "Importing..." : "Browse File..."}</span>
          </button>
          <button
            className="btn"
            type="button"
            disabled={browsingServer}
            onClick={() => void handleBrowseServer()}
          >
            <Server size={14} />
            <span>{browsingServer ? "Browsing..." : "Browse Server..."}</span>
          </button>
          <input
            ref={fileInputRef}
            type="file"
            accept=".code-workspace,.json"
            className="sr-only"
            aria-label="Choose .code-workspace file"
            onChange={(e) => void handleFileImport(e)}
          />
        </form>
        {browseOpen ? (
          <DiscoveredWorkspacesPanel
            items={discovered}
            onSelect={(path) => setWsPath(path)}
            onImport={(item) => void handleDirectImport(item)}
            onClose={() => setBrowseOpen(false)}
          />
        ) : null}
      </Card>

      <Card title="Create Workspace" sub="Lowercase ID, display name, and local repository root path">
        <form className="form" onSubmit={handleCreate}>
          <div className="grid cols-3">
            <label className="field">
              <span>Id</span>
              <input value={id} onChange={(e) => setId(e.target.value)} placeholder="my-project" required />
            </label>
            <label className="field">
              <span>Name</span>
              <input value={name} onChange={(e) => setName(e.target.value)} placeholder="My Project" required />
            </label>
            <label className="field">
              <span>Root path</span>
              <input value={rootPath} onChange={(e) => setRootPath(e.target.value)} placeholder="/projects/my-app" required />
            </label>
          </div>
          <div className="row">
            <button className="btn primary" type="submit">
              <FolderPlus size={14} />
              <span>Create Workspace</span>
            </button>
          </div>
        </form>
      </Card>
    </div>
  );
}

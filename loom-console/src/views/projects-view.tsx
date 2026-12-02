import { useCallback, useEffect, useState } from "react";
import { FolderPlus, RefreshCw, Sparkles } from "lucide-react";
import { api } from "../core/api-client.ts";
import { pushToast, setProjectId, setState, useConsoleStore, type ProjectSummary } from "../core/store.ts";
import { navigate } from "../routes.ts";
import { Badge, Card, EmptyState, ErrorState, LoadingState } from "../ui/shared.tsx";
import { ProjectAutopilotView } from "./project-autopilot-view.tsx";

export function ProjectsView({ projectId }: { projectId?: string }) {
  if (projectId) {
    return <ProjectAutopilotView projectId={projectId} />;
  }
  return <ProjectsPortfolioView />;
}

function ProjectsPortfolioView() {
  const { projects } = useConsoleStore();
  const [id, setId] = useState("");
  const [name, setName] = useState("");
  const [rootPath, setRootPath] = useState("");
  const [wsPath, setWsPath] = useState("");
  const [syncing, setSyncing] = useState(false);
  const [syncStatus, setSyncStatus] = useState<{ ok: boolean; message: string } | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const rows = await api.get<ProjectSummary[]>("/api/projects");
      setState({ projects: Array.isArray(rows) ? rows : [] });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load projects");
    } finally {
      setLoading(false);
    }
  }, []);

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

  if (loading) return <LoadingState label="Loading Workspaces..." />;
  if (error) return <ErrorState message={error} onRetry={load} />;

  return (
    <div className="stack">
      <div className="row">
        <div className="grow">
          <h1>Projects &amp; Workspaces</h1>
          <p className="muted small">Manage repositories, mount points, and open any project's Autopilot cockpit.</p>
        </div>
        <button className="btn small" type="button" disabled={syncing} onClick={handleSyncWorkspace}>
          <RefreshCw size={13} />
          <span>{syncing ? "Syncing..." : "Sync .code-workspace"}</span>
        </button>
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
              actions={<Badge tone={p.active === false ? "muted" : "good"}>{p.status || "active"}</Badge>}
            >
              <div className="stack">
                <div className="path">{p.root_path}</div>
                <div className="entity-actions">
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
        </form>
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

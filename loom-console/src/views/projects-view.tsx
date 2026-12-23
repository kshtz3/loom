import { useCallback, useEffect, useState } from "react";
import { Archive, Delete, FolderPlus, RefreshCw, Sparkles, Trash2 } from "lucide-react";
import { api } from "../core/api-client.ts";
import { pushToast, setProjectId, setState, useConsoleStore, type ProjectSummary } from "../core/store.ts";
import { navigate } from "../routes.ts";
import { Badge, Card, EmptyState, ErrorState, LoadingState } from "../ui/shared.tsx";
import { ProjectAutopilotView } from "./project-autopilot-view.tsx";
import { WorkspaceImportCard } from "./workspace-discovery.tsx";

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

  const handleArchiveProject = async (targetId: string) => {
    if (!window.confirm(`Archive "${targetId}"? It will be hidden from the workspace list.`)) return;
    try {
      await api.post(`/api/projects/${encodeURIComponent(targetId)}/archive`);
      pushToast(`Archived "${targetId}"`, "good");
      void load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Archive failed", "bad");
    }
  };

  const handleDeleteProject = async (targetId: string) => {
    if (!window.confirm(`Delete "${targetId}"? This requires high-risk approval.`)) return;
    try {
      const res = await api.del<{ status?: string }>(`/api/projects/${encodeURIComponent(targetId)}`);
      pushToast(
        res?.status === "pending_approval"
          ? `Delete requested for "${targetId}" - awaiting approval`
          : `Deleted "${targetId}"`,
        "good",
      );
      void load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Delete failed", "bad");
    }
  };

  const handleDeleteAll = async () => {
    if (!window.confirm("Delete ALL workspaces? This cannot be undone.")) return;
    setDeletingAll(true);
    try {
      const active = projects.filter((p) => !p.archived_at && !p.deleted_at);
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
          <p className="muted small">Manage AIDE repositories, mount points, and open any project's Autopilot cockpit.</p>
        </div>
        <div className="row gap-sm">
          <label className="field small">
            <input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} />
            <span>Show archived</span>
          </label>
          <button className="btn small destructive" type="button" disabled={deletingAll} onClick={() => void handleDeleteAll()}>
            <Trash2 size={13} />
            <span>{deletingAll ? "Deleting..." : "Delete All"}</span>
          </button>
          <button className="btn small" type="button" disabled={syncing} onClick={() => void handleSyncWorkspace()}>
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
                    <button className="btn small destructive" type="button" onClick={() => void handleDeleteProject(p.id)}>
                      <Delete size={13} /> Delete
                    </button>
                  ) : (
                    <>
                      <button className="btn small" type="button" onClick={() => void handleArchiveProject(p.id)}>
                        <Archive size={13} /> Archive
                      </button>
                      <button className="btn small destructive" type="button" onClick={() => void handleDeleteProject(p.id)}>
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

      <WorkspaceImportCard wsPath={wsPath} onChangeWsPath={setWsPath} onImported={() => void load()} />

      <Card title="Create Workspace" sub="Lowercase ID, display name, and local repository root path">
        <form className="form" onSubmit={(e) => void handleCreate(e)}>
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

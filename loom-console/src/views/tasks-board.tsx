import { useCallback, useEffect, useState } from "react";
import { Plus, RefreshCw } from "lucide-react";
import { api } from "../core/api-client.ts";
import { shortId } from "../core/format.ts";
import { pushToast, useConsoleStore } from "../core/store.ts";
import { SearchableSelect } from "../ui/searchable-select.tsx";
import { Badge, Drawer, EmptyState, ErrorState, LoadingState, Modal } from "../ui/shared.tsx";

interface TaskItem {
  id: string;
  project_id: string;
  title: string;
  description?: string;
  status: string;
  priority?: string;
  assigned_agent_name?: string | null;
}

const COLUMNS = ["ready", "claimed", "running", "in_review", "done", "blocked", "failed"];

export function TasksBoardView() {
  const { projectId, projects } = useConsoleStore();
  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [selected, setSelected] = useState<TaskItem | null>(null);
  const [createOpen, setCreateOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [desc, setDesc] = useState("");
  const [targetProj, setTargetProj] = useState(projectId || "");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
      const rows = await api.get<TaskItem[]>(`/api/tasks${qs}`);
      setTasks(Array.isArray(rows) ? rows : []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load tasks");
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    load();
  }, [load]);

  const moveTask = async (task: TaskItem, status: string) => {
    try {
      await api.post(`/api/tasks/${encodeURIComponent(task.id)}/status`, { status });
      pushToast(`Moved "${task.title}" to ${status}`, "good");
      setSelected(null);
      load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Transition failed", "bad");
    }
  };

  const createTask = async (e: React.FormEvent) => {
    e.preventDefault();
    const pid = targetProj || projectId || projects[0]?.id;
    if (!pid || !title.trim()) return;
    try {
      await api.post("/api/tasks", { project_id: pid, title: title.trim(), description: desc.trim() });
      pushToast("Task created", "good");
      setTitle("");
      setDesc("");
      setCreateOpen(false);
      load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Create failed", "bad");
    }
  };

  if (loading) return <LoadingState label="Loading Kanban Board..." />;
  if (error) return <ErrorState message={error} onRetry={load} />;

  return (
    <div className="stack section-gap">
      <div className="view-head">
        <div>
          <h1>Tasks &amp; Kanban</h1>
          <p className="muted small">Track work across execution stages and update task status.</p>
        </div>
        <div className="row">
          <button className="btn" type="button" onClick={load}>
            <RefreshCw size={14} />
            <span>Refresh</span>
          </button>
          <button className="btn primary" type="button" onClick={() => setCreateOpen(true)}>
            <Plus size={14} />
            <span>New Task</span>
          </button>
        </div>
      </div>

      <div className="board">
        {COLUMNS.map((col) => {
          const colTasks = tasks.filter((t) => t.status === col);
          return (
            <section key={col} className="board-col">
              <div className="board-col-head">
                <h3>{col.replace("_", " ")}</h3>
                <Badge tone={col === "done" ? "good" : col === "failed" || col === "blocked" ? "bad" : "info"}>
                  {colTasks.length}
                </Badge>
              </div>
              <div className="board-col-body">
                {colTasks.length === 0 ? (
                  <EmptyState title="Empty" />
                ) : (
                  colTasks.map((t) => (
                    <button key={t.id} type="button" className="task-card" onClick={() => setSelected(t)}>
                      <span className="title">{t.title}</span>
                      <span className="meta">
                        <span>{shortId(t.project_id)}</span>
                        {t.priority ? <span>{t.priority}</span> : null}
                        {t.assigned_agent_name ? <span>{t.assigned_agent_name}</span> : null}
                      </span>
                    </button>
                  ))
                )}
              </div>
            </section>
          );
        })}
      </div>

      {selected ? (
        <Drawer title={selected.title} onClose={() => setSelected(null)}>
          <div className="stack">
            <div className="drawer-section">
              <h3>Details</h3>
              <dl className="kv">
                <dt>ID</dt><dd className="entity-id">{selected.id}</dd>
                <dt>Project</dt><dd>{selected.project_id}</dd>
                <dt>Status</dt><dd><Badge>{selected.status}</Badge></dd>
                <dt>Assignee</dt><dd>{selected.assigned_agent_name || "Unassigned"}</dd>
              </dl>
              {selected.description ? <p>{selected.description}</p> : null}
            </div>
            <div className="drawer-section">
              <h3>Transition</h3>
              <div className="row">
                {COLUMNS.filter((c) => c !== selected.status).map((c) => (
                  <button key={c} className="btn small" type="button" onClick={() => moveTask(selected, c)}>
                    {c.replace("_", " ")}
                  </button>
                ))}
              </div>
            </div>
          </div>
        </Drawer>
      ) : null}

      {createOpen ? (
        <Modal title="New Task" onClose={() => setCreateOpen(false)}>
          <form className="form" onSubmit={createTask}>
            <div className="field">
              <span>Project</span>
              <SearchableSelect
                ariaLabel="Task project"
                value={targetProj || projectId || projects[0]?.id || ""}
                onChange={(val) => setTargetProj(val)}
                placeholder="No projects"
                options={projects.map((p) => ({
                  value: p.id,
                  label: p.name,
                  subtitle: p.root_path,
                }))}
              />
            </div>
            <label className="field">
              <span>Title</span>
              <input value={title} onChange={(e) => setTitle(e.target.value)} required />
            </label>
            <label className="field">
              <span>Description</span>
              <textarea value={desc} onChange={(e) => setDesc(e.target.value)} />
            </label>
            <div className="row end">
              <button className="btn primary" type="submit">Create</button>
            </div>
          </form>
        </Modal>
      ) : null}
    </div>
  );
}

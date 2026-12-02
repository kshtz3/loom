import { useCallback, useEffect, useState } from "react";
import { Plus, RefreshCw } from "lucide-react";
import { ApiError, api } from "../core/api-client.ts";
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

const COLUMNS = ["backlog", "ready", "claimed", "running", "in_review", "verifying", "done", "blocked", "failed", "cancelled"];

interface TaskDetail extends TaskItem {
  dependencies: { id: string; title: string; status: string }[];
  subtasks: { id: string; title: string; status: string }[];
  parent: { id: string; title: string; status: string } | null;
  mission: { id: string; goal: string; status: string } | null;
  evidence: { id: string; acceptance_criterion_id: string; evidence_type: string }[];
  gates: { stage: string; passed: boolean; summary: string }[];
  missing_criteria: string[];
  git: { branch: string | null; head_commit: string | null; base_commit: string | null };
  screenshots: { id: string; source: string | null }[];
  messages: { at: string | null; from: string | null; to: string | null; kind: string | null; body: unknown }[];
}

interface TransitionFailure {
  code: string;
  message: string;
}

const TRANSITION_HINTS: Record<string, string> = {
  illegal_transition: "That move is not allowed from the current status.",
  missing_evidence: "Record evidence for every acceptance criterion before closing this task.",
};

export function TasksBoardView() {
  const { projectId, projects, liveEvents } = useConsoleStore();
  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [selected, setSelected] = useState<TaskItem | null>(null);
  const [detail, setDetail] = useState<TaskDetail | null>(null);
  const [failure, setFailure] = useState<TransitionFailure | null>(null);
  const [dragId, setDragId] = useState<string | null>(null);
  const [overCol, setOverCol] = useState<string | null>(null);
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
    void load();
  }, [load]);

  const openTask = async (task: TaskItem) => {
    setSelected(task);
    setDetail(null);
    try {
      setDetail(await api.get<TaskDetail>(`/api/tasks/${encodeURIComponent(task.id)}`));
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Could not load task detail", "bad");
    }
  };

  const moveTask = async (task: TaskItem, status: string) => {
    if (task.status === status) return;
    setFailure(null);
    try {
      await api.patch(`/api/tasks/${encodeURIComponent(task.id)}/transition`, { status });
      pushToast(`Moved "${task.title}" to ${status}`, "good");
      setSelected(null);
      setDetail(null);
      void load();
    } catch (err) {
      const code = err instanceof ApiError ? err.code : "error";
      const message = err instanceof Error ? err.message : "Transition failed";
      setFailure({ code, message });
    }
  };

  const latestEvent = liveEvents[0]?.id;
  useEffect(() => {
    if (!latestEvent) return undefined;
    const timer = setTimeout(() => void load(), 500);
    return () => clearTimeout(timer);
  }, [latestEvent, load]);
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
      void load();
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

      {failure ? (
        <div className="notice bad tx-banner" role="alert">
          <span className="grow">
            <strong>{failure.code}</strong>: {TRANSITION_HINTS[failure.code] || failure.message}
          </span>
          <button className="btn ghost small" type="button" onClick={() => setFailure(null)}>
            Dismiss
          </button>
        </div>
      ) : null}

      <div className="board">
        {COLUMNS.map((col) => {
          const colTasks = tasks.filter((t) => t.status === col);
          return (
            <section
              key={col}
              className={`board-col ${overCol === col ? "drop-target" : ""}`}
              aria-label={`${col.replace("_", " ")} column`}
              onDragOver={(e) => {
                e.preventDefault();
                setOverCol(col);
              }}
              onDragLeave={() => setOverCol((cur) => (cur === col ? null : cur))}
              onDrop={(e) => {
                e.preventDefault();
                setOverCol(null);
                const dragged = tasks.find((t) => t.id === dragId);
                setDragId(null);
                if (dragged) void moveTask(dragged, col);
              }}
            >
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
                    <button
                      key={t.id}
                      type="button"
                      className="task-card"
                      draggable
                      onDragStart={() => setDragId(t.id)}
                      onDragEnd={() => setDragId(null)}
                      onClick={() => void openTask(t)}
                    >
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
        <Drawer title={selected.title} onClose={() => { setSelected(null); setDetail(null); }}>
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
            {detail ? (
              <>
                <div className="drawer-section">
                  <h3>Evidence</h3>
                  {detail.evidence.length === 0 ? <p className="muted small">No evidence recorded.</p> : (
                    <ul className="list">
                      {detail.evidence.map((ev) => (
                        <li key={ev.id} className="item">
                          <span className="grow">{ev.acceptance_criterion_id}</span>
                          <Badge tone="good">{ev.evidence_type}</Badge>
                        </li>
                      ))}
                    </ul>
                  )}
                  {detail.missing_criteria.length > 0 ? (
                    <p className="muted small">Missing: {detail.missing_criteria.join(", ")}</p>
                  ) : null}
                </div>
                <div className="drawer-section">
                  <h3>Quality gates</h3>
                  {detail.gates.length === 0 ? <p className="muted small">No gate results yet.</p> : (
                    <ul className="list">
                      {detail.gates.map((g) => (
                        <li key={g.stage} className="item">
                          <span className="grow">{g.stage}</span>
                          <Badge tone={g.passed ? "good" : "bad"}>{g.passed ? "pass" : "fail"}</Badge>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
                <div className="drawer-section">
                  <h3>Relations and Git</h3>
                  <dl className="kv">
                    <dt>Parent</dt><dd>{detail.parent ? detail.parent.title : "None"}</dd>
                    <dt>Depends on</dt><dd>{detail.dependencies.map((d) => d.title).join(", ") || "None"}</dd>
                    <dt>Subtasks</dt><dd>{detail.subtasks.length}</dd>
                    <dt>Mission</dt><dd>{detail.mission ? detail.mission.goal : "None"}</dd>
                    <dt>Branch</dt><dd className="path">{detail.git.branch || "No worktree"}</dd>
                    <dt>Screenshots</dt><dd>{detail.screenshots.length}</dd>
                  </dl>
                </div>
                <div className="drawer-section">
                  <h3>Message trail</h3>
                  {detail.messages.length === 0 ? <p className="muted small">No messages.</p> : (
                    <div className="feed">
                      {detail.messages.map((m, i) => (
                        <div key={`${m.at}-${i}`} className="feed-item">
                          <span className="feed-kind">{m.from || "system"}</span>
                          <span className="feed-text">{typeof m.body === "string" ? m.body : JSON.stringify(m.body)}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </>
            ) : (
              <LoadingState label="Loading task detail..." />
            )}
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

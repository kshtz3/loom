import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  ClipboardList,
  Eye,
  FileCode2,
  FolderOpen,
  GitCompare,
  RefreshCw,
} from "lucide-react";
import { api } from "../core/api-client.ts";
import { relTime } from "../core/format.ts";
import { pushToast, useConsoleStore } from "../core/store.ts";
import { navigate } from "../routes.ts";
import { Badge, Card, Drawer, EmptyState, LoadingState } from "../ui/shared.tsx";
import { SearchableSelect } from "../ui/searchable-select.tsx";
import { SpecsInspectorPanel, type MissionPlan } from "../ui/specs-inspector-panel.tsx";
import { OrchestratorView } from "./orchestrator-view.tsx";

interface ProjectDetail {
  id: string;
  name: string;
  description?: string;
  root_path: string;
  status?: string;
  autonomy_mode?: string;
  budget_cents?: number | null;
  budget_spent_cents?: number;
}

interface MissionRow {
  id: string;
  objective?: string;
  goal?: string;
  status: string;
  created_at?: string;
  plan?: MissionPlan;
}

interface LoopStatusInfo {
  status?: string;
  phase?: string;
  iteration?: number;
}

interface TaskRow {
  id: string;
  title: string;
  status: string;
  depends_on?: string[];
  assigned_agent_name?: string | null;
}

interface FileEntry {
  name: string;
  path: string;
  is_dir: boolean;
}

interface ConflictEntry {
  path: string;
  status?: string;
}

function normalizeConflicts(raw: unknown): ConflictEntry[] {
  const list = Array.isArray(raw)
    ? raw
    : (raw as { conflicts?: unknown[]; files?: unknown[] } | null)?.conflicts
      ?? (raw as { files?: unknown[] } | null)?.files
      ?? [];
  if (!Array.isArray(list)) return [];
  return list
    .map((item) => {
      if (typeof item === "string") return { path: item };
      if (item && typeof item === "object" && "path" in item) {
        const entry = item as { path: unknown; status?: unknown };
        return {
          path: String(entry.path),
          status: typeof entry.status === "string" ? entry.status : undefined,
        };
      }
      return null;
    })
    .filter((entry): entry is ConflictEntry => entry !== null && entry.path.length > 0);
}

export function ProjectAutopilotView({ projectId }: { projectId: string }) {
  const { projects } = useConsoleStore();
  const fallbackProject = projects.find((p) => p.id === projectId) || null;
  const [project, setProject] = useState<ProjectDetail | null>(fallbackProject);
  const [missions, setMissions] = useState<MissionRow[]>([]);
  const [tasks, setTasks] = useState<TaskRow[]>([]);
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const [inspectorTab, setInspectorTab] = useState<"files" | "diff" | "specs" | "conflicts">("diff");
  const [files, setFiles] = useState<FileEntry[]>([]);
  const [fileFilter, setFileFilter] = useState("");
  const [selectedFile, setSelectedFile] = useState("");
  const [filePreview, setFilePreview] = useState("Select a file to inspect (read-only).");
  const [diffText, setDiffText] = useState("");
  const [conflicts, setConflicts] = useState<ConflictEntry[]>([]);
  const [loopStatus, setLoopStatus] = useState<LoopStatusInfo | null>(null);
  const [resolvingPath, setResolvingPath] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    const pid = encodeURIComponent(projectId);
    const qs = `?project_id=${pid}`;
    try {
      const [projRes, misRes, tkRes, flRes, dfRes, cfRes, loopRes] = await Promise.all([
        api.get<ProjectDetail>(`/api/projects/${pid}`).catch(() => fallbackProject),
        api.get<MissionRow[]>(`/api/missions${qs}`).catch(() => []),
        api.get<TaskRow[]>(`/api/tasks${qs}`).catch(() => []),
        api.get<{ entries?: FileEntry[] }>(`/api/projects/${pid}/files?path=.`).catch(() => ({ entries: [] })),
        api.get<{ diff?: string }>(`/api/projects/${pid}/git/diff`).catch(() => ({ diff: "" })),
        api.get<unknown>(`/api/projects/${pid}/git/conflicts`).catch(() => ({ conflicts: [] })),
        api.get<LoopStatusInfo | unknown[]>(`/api/orchestrator/loop/status?project_id=${pid}`).catch(() => null),
      ]);
      if (projRes) setProject(projRes);
      setMissions(Array.isArray(misRes) ? misRes : []);
      setTasks(Array.isArray(tkRes) ? tkRes : []);
      setFiles(Array.isArray(flRes?.entries) ? flRes.entries : []);
      setDiffText(dfRes?.diff || "");
      setConflicts(normalizeConflicts(cfRes));
      setLoopStatus(loopRes && !Array.isArray(loopRes) && typeof loopRes === "object" ? (loopRes as LoopStatusInfo) : null);
    } finally {
      setLoading(false);
    }
  }, [projectId, fallbackProject]);

  useEffect(() => {
    setLoading(true);
    void load();
  }, [load]);

  const openFile = async (entry: FileEntry) => {
    const pid = encodeURIComponent(projectId);
    if (entry.is_dir) {
      const fl = await api
        .get<{ entries?: FileEntry[] }>(`/api/projects/${pid}/files?path=${encodeURIComponent(entry.path)}`)
        .catch(() => ({ entries: [] }));
      if (Array.isArray(fl?.entries)) setFiles(fl.entries);
      return;
    }
    setSelectedFile(entry.path);
    try {
      const res = await api.get<{ content?: string }>(
        `/api/projects/${pid}/files/content?path=${encodeURIComponent(entry.path)}`,
      );
      setFilePreview(res?.content ?? "");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to inspect file", "bad");
    }
  };

  const resolveConflict = async (filePath: string, strategy: "ours" | "theirs" | "both") => {
    const pid = encodeURIComponent(projectId);
    setResolvingPath(filePath);
    try {
      await api.post(`/api/projects/${pid}/git/conflicts/resolve`, {
        path: filePath,
        strategy,
      });
      pushToast(`Resolved ${filePath} (${strategy})`, "good");
      await load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Conflict resolution failed", "bad");
    } finally {
      setResolvingPath(null);
    }
  };

  if (loading && !project) {
    return <LoadingState label="Loading Project Autopilot..." />;
  }

  const diffLines = diffText ? diffText.split("\n") : ["No uncommitted diff in active worktree."];
  const activeMission = missions.find((m) => m.status === "running" || m.status === "planning") ?? missions[0];
  const specMission = missions.find((m) => m.plan && (m.plan.brd || m.plan.srs || m.plan.svs)) ?? missions[0];
  const phaseLabel = loopStatus?.phase || activeMission?.status || "idle";
  const focusLabel = activeMission?.objective || activeMission?.goal || "Awaiting mission";
  const focusActive = loopStatus?.status === "running" || activeMission?.status === "running";
  const fileQuery = fileFilter.trim().toLowerCase();
  const filteredFiles = fileQuery
    ? files.filter((f) => f.name.toLowerCase().includes(fileQuery) || f.path.toLowerCase().includes(fileQuery))
    : files;

  return (
    <div className="stack section-gap">
      <div className="view-head">
        <div className="stack">
          <div className="row">
            <button className="btn ghost small" type="button" onClick={() => navigate("/projects")}>
              <ArrowLeft size={14} />
              <span>All Projects</span>
            </button>
            <FolderOpen size={16} aria-hidden="true" />
            <h1>{project?.name || projectId}</h1>
            {project?.autonomy_mode ? (
              <Badge tone="violet">{project.autonomy_mode.replace(/_/g, " ")}</Badge>
            ) : null}
            {project?.autonomy_mode ? (
              <SearchableSelect
                ariaLabel="Autonomy mode"
                value={project.autonomy_mode}
                onChange={async (val) => {
                  try {
                    await api.patch(`/api/projects/${encodeURIComponent(projectId)}/autonomy-mode`, {
                      autonomy_mode: val,
                    });
                    pushToast(`Autonomy mode set to ${val.replace(/_/g, " ")}`, "good");
                    await load();
                  } catch (err) {
                    pushToast(err instanceof Error ? err.message : "Failed to set autonomy mode", "bad");
                  }
                }}
                placeholder="Select mode"
                options={[
                  { value: "manual", label: "Manual" },
                  { value: "assisted", label: "Assisted" },
                  { value: "supervised_autonomous", label: "Supervised Autonomous" },
                  { value: "autonomous_within_policy", label: "Autonomous Within Policy" },
                ]}
              />
            ) : null}
            <Badge tone={project?.status === "active" ? "good" : "muted"}>
              {project?.status || "active"}
            </Badge>
            <span className="pill live-focus-pill" aria-label="Live focus">
              <span className={focusActive ? "focus-dot active" : "focus-dot"} aria-hidden="true" />
              <strong>Focus: {phaseLabel}</strong>
              <span className="focus-target">| {focusLabel}</span>
            </span>
          </div>
          {project?.root_path ? <span className="path">{project.root_path}</span> : null}
        </div>
        <div className="row">
          <button className="btn small" type="button" onClick={() => navigate("/governance?tab=mcp-keys")}>
            <span>Connect IDE / MCP</span>
          </button>
          <button className="btn small" type="button" onClick={() => void load()}>
            <RefreshCw size={13} />
            <span>Refresh</span>
          </button>
          <button className="btn small" type="button" onClick={() => navigate("/tasks")}>
            Tasks ({tasks.length})
          </button>
          <button className="btn primary small" type="button" onClick={() => setInspectorOpen(true)}>
            <Eye size={13} />
            <span>Artifact &amp; Diff Inspector</span>
          </button>
        </div>
      </div>

      <div className="grid cols-2">
        <Card title="Active Missions" sub={`${missions.length} mission(s) in project`}>
          {missions.length === 0 ? (
            <EmptyState title="No missions yet" how="Use Launch Mission below to decompose a goal." />
          ) : (
            <ul className="list">
              {missions.slice(0, 4).map((m) => (
                <li key={m.id} className="item">
                  <div className="grow">
                    <div className="title">{m.objective || m.goal || m.id}</div>
                    <div className="meta">
                      <span className="entity-id">{m.id}</span> | {relTime(m.created_at)}
                    </div>
                  </div>
                  <Badge tone={m.status === "completed" ? "good" : m.status === "failed" ? "bad" : "info"}>
                    {m.status}
                  </Badge>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card title="Task DAG &amp; Status" sub={`${tasks.length} tracked task(s)`}>
          {tasks.length === 0 ? (
            <EmptyState title="No tasks in DAG" how="Tasks appear once a mission is planned." />
          ) : (
            <ul className="list">
              {tasks.slice(0, 4).map((t) => (
                <li key={t.id} className="item">
                  <div className="grow">
                    <div className="title">{t.title}</div>
                    <div className="meta">
                      {t.assigned_agent_name || "Unassigned"}
                      {t.depends_on && t.depends_on.length > 0 ? ` | depends on ${t.depends_on.length}` : ""}
                    </div>
                  </div>
                  <Badge
                    tone={
                      t.status === "done"
                        ? "good"
                        : t.status === "blocked" || t.status === "failed"
                        ? "bad"
                        : "info"
                    }
                  >
                    {t.status}
                  </Badge>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <OrchestratorView fixedProjectId={projectId} embedded />

      {inspectorOpen ? (
        <Drawer title={`Artifact Inspector: ${project?.name || projectId}`} onClose={() => setInspectorOpen(false)}>
          <div className="stack">
            <div className="row">
              <div className="tabs">
                <button
                  type="button"
                  className={inspectorTab === "diff" ? "active" : ""}
                  onClick={() => setInspectorTab("diff")}
                >
                  <GitCompare size={13} /> Diff View
                </button>
                <button
                  type="button"
                  className={inspectorTab === "files" ? "active" : ""}
                  onClick={() => setInspectorTab("files")}
                >
                  <FileCode2 size={13} /> Files
                </button>
                <button
                  type="button"
                  className={inspectorTab === "specs" ? "active" : ""}
                  onClick={() => setInspectorTab("specs")}
                >
                  <ClipboardList size={13} /> Specs (BRD / SRS / SVS)
                </button>
                <button
                  type="button"
                  className={inspectorTab === "conflicts" ? "active" : ""}
                  onClick={() => setInspectorTab("conflicts")}
                >
                  <AlertTriangle size={13} /> Conflicts ({conflicts.length})
                </button>
              </div>
              <span className="spacer" />
              <Badge tone="muted">Read-only</Badge>
            </div>

            {inspectorTab === "diff" ? (
              <div className="ide-editor">
                {diffLines.map((line, idx) => (
                  <div
                    key={idx}
                    className={`diff-line ${line.startsWith("+") ? "add" : line.startsWith("-") ? "del" : ""}`}
                  >
                    <span className="diff-ln">{idx + 1}</span>
                    <span>{line}</span>
                  </div>
                ))}
              </div>
            ) : null}

            {inspectorTab === "files" ? (
              <div className="stack">
                <input
                  type="search"
                  className="file-filter-input"
                  value={fileFilter}
                  onChange={(e) => setFileFilter(e.target.value)}
                  placeholder="Filter files..."
                  aria-label="Filter files"
                />
                <div className="ide-tree">
                  {files.length === 0 ? (
                    <EmptyState title="No files mounted" />
                  ) : filteredFiles.length === 0 ? (
                    <EmptyState title="No matching files" how="Clear or adjust the file filter." />
                  ) : (
                    filteredFiles.map((f) => (
                      <button
                        key={f.path}
                        type="button"
                        className={`tree-row ${selectedFile === f.path ? "active" : ""}`}
                        onClick={() => void openFile(f)}
                      >
                        <FileCode2 size={14} />
                        <span>{f.is_dir ? `${f.name}/` : f.name}</span>
                      </button>
                    ))
                  )}
                </div>
                <pre className="ide-editor" aria-label="Read-only artifact preview">
                  {filePreview}
                </pre>
              </div>
            ) : null}

            {inspectorTab === "specs" ? <SpecsInspectorPanel plan={specMission?.plan} /> : null}

            {inspectorTab === "conflicts" ? (
              <div className="stack">
                {conflicts.length === 0 ? (
                  <EmptyState title="No merge conflicts" how="Worktree is clean." />
                ) : (
                  conflicts.map((conflict) => {
                    const busy = resolvingPath === conflict.path;
                    return (
                      <div key={conflict.path} className="item">
                        <div className="grow">
                          <div className="title path">{conflict.path}</div>
                          {conflict.status ? <div className="meta">{conflict.status}</div> : null}
                        </div>
                        <div className="row">
                          <button
                            className="btn small"
                            type="button"
                            disabled={busy}
                            onClick={() => void resolveConflict(conflict.path, "ours")}
                          >
                            Accept Ours
                          </button>
                          <button
                            className="btn small"
                            type="button"
                            disabled={busy}
                            onClick={() => void resolveConflict(conflict.path, "theirs")}
                          >
                            Accept Theirs
                          </button>
                          <button
                            className="btn small primary"
                            type="button"
                            disabled={busy}
                            onClick={() => void resolveConflict(conflict.path, "both")}
                          >
                            Accept Both
                          </button>
                        </div>
                      </div>
                    );
                  })
                )}
              </div>
            ) : null}
          </div>
        </Drawer>
      ) : null}
    </div>
  );
}

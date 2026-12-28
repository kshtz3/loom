import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowUp,
  BookOpen,
  Bot,
  FileCode2,
  FolderOpen,
  GitCompare,
  ListChecks,
  Network,
  Terminal as TermIcon,
} from "lucide-react";
import { api } from "../core/api-client.ts";
import { pushToast, setProjectId, useConsoleStore } from "../core/store.ts";
import { navigate } from "../routes.ts";
import { ChatPanel } from "../ui/chat-panel.tsx";
import { MonacoCodePane, MonacoDiffPane } from "../ui/monaco-code-pane.tsx";
import { SearchableSelect } from "../ui/searchable-select.tsx";
import { Badge, EmptyState, LoadingState } from "../ui/shared.tsx";
import { AtlasExplorerPane } from "../workbench/atlas-explorer-pane.tsx";
import { IdeLedgerPanel, IdeWikiPanel } from "./ide-knowledge-panels.tsx";

interface TaskRow {
  id: string;
  title: string;
  status: string;
  assigned_agent_name?: string | null;
}

interface AgentRow {
  id: string;
  display_name: string;
  state?: string;
  status?: string;
  role_id?: string | null;
  model?: string;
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

interface QualityFinding {
  file: string;
  line: number;
  severity: string;
  rule: string;
  message: string;
  tool: string;
}

interface QualityFindingsSummary {
  total: number;
  by_severity?: Record<string, number>;
  files?: Array<{ file: string; total: number; findings: QualityFinding[] }>;
}

function formatQualityFindings(summary: QualityFindingsSummary | null): string {
  if (!summary || !summary.total) {
    return "0 lint/type/Sonar findings recorded for this project.";
  }
  const counts = summary.by_severity || {};
  const header = `${summary.total} finding(s) | blocker:${counts.blocker || 0} critical:${counts.critical || 0} major:${counts.major || 0} minor:${counts.minor || 0}`;
  const lines = (summary.files || []).flatMap((f) =>
    (f.findings || []).map((item) => `[${item.severity}] ${item.tool} ${item.file}:${item.line} ${item.rule} ${item.message}`.trim()),
  );
  return [header, ...lines.slice(0, 40)].join("\n");
}

function splitUnifiedDiff(diffText: string): { original: string; modified: string } {
  if (!diffText.trim()) {
    return { original: "", modified: "No uncommitted diff in active worktree." };
  }
  const origLines: string[] = [];
  const modLines: string[] = [];
  for (const line of diffText.split("\n")) {
    if (line.startsWith("---") || line.startsWith("+++") || line.startsWith("@@") || line.startsWith("diff ")) {
      continue;
    }
    if (line.startsWith("-")) {
      origLines.push(line.slice(1));
    } else if (line.startsWith("+")) {
      modLines.push(line.slice(1));
    } else {
      const clean = line.startsWith(" ") ? line.slice(1) : line;
      origLines.push(clean);
      modLines.push(clean);
    }
  }
  return { original: origLines.join("\n"), modified: modLines.join("\n") };
}

function parentDirPath(current: string): string {
  const clean = current.replace(/\/+$/, "");
  if (!clean || clean === ".") return ".";
  const idx = clean.lastIndexOf("/");
  return idx <= 0 ? "." : clean.slice(0, idx);
}

export function IdeWorkbenchView() {
  const { projectId, projects } = useConsoleStore();
  const activeProject = projects.find((p) => p.id === projectId) || projects[0] || null;
  const [tasks, setTasks] = useState<TaskRow[]>([]);
  const [agents, setAgents] = useState<AgentRow[]>([]);
  const [files, setFiles] = useState<FileEntry[]>([]);
  const [currentDir, setCurrentDir] = useState(".");
  const [explorerMode, setExplorerMode] = useState<"files" | "atlas">("files");
  const [diffText, setDiffText] = useState("");
  const [conflicts, setConflicts] = useState<ConflictEntry[]>([]);
  const [qualityFindings, setQualityFindings] = useState<QualityFindingsSummary | null>(null);
  const [resolvingPath, setResolvingPath] = useState<string | null>(null);
  const [centerTab, setCenterTab] = useState<"editor" | "diff" | "conflicts" | "wiki" | "ledger">("editor");
  const [bottomTab, setBottomTab] = useState<"terminal" | "tests" | "problems">("terminal");
  const [rightTab, setRightTab] = useState<"agents" | "chat">("agents");
  const [selectedFile, setSelectedFile] = useState("");
  const [editorText, setEditorText] = useState("// Select a file from Explorer to inspect (read-only).\n");
  const [loading, setLoading] = useState(true);

  const loadDirectory = useCallback(async (pid: string, dirPath: string) => {
    const fl = await api
      .get<{ entries?: FileEntry[] }>(`/api/projects/${pid}/files?path=${encodeURIComponent(dirPath)}`)
      .catch(() => ({ entries: [] }));
    if (Array.isArray(fl?.entries)) {
      setFiles(fl.entries);
      setCurrentDir(dirPath);
    }
  }, []);

  const loadWorkspace = useCallback(async () => {
    if (!activeProject) {
      setLoading(false);
      return;
    }
    try {
      const qs = `?project_id=${encodeURIComponent(activeProject.id)}`;
      const pid = encodeURIComponent(activeProject.id);
      const [tk, ag, fl, df, cf, qf] = await Promise.all([
        api.get<TaskRow[]>(`/api/tasks${qs}`).catch(() => []),
        api.get<AgentRow[]>(`/api/agents${qs}`).catch(() => []),
        api.get<{ entries?: FileEntry[] }>(`/api/projects/${pid}/files?path=.`).catch(() => ({ entries: [] })),
        api.get<{ diff?: string }>(`/api/projects/${pid}/git/diff`).catch(() => ({ diff: "" })),
        api.get<unknown>(`/api/projects/${pid}/git/conflicts`).catch(() => ({ conflicts: [] })),
        api.get<QualityFindingsSummary>(`/api/projects/${pid}/quality/findings`).catch(() => null),
      ]);
      setTasks(Array.isArray(tk) ? tk : []);
      setAgents(Array.isArray(ag) ? ag : []);
      setFiles(Array.isArray(fl?.entries) ? fl.entries : []);
      setCurrentDir(".");
      setDiffText(df?.diff || "");
      setConflicts(normalizeConflicts(cf));
      setQualityFindings(qf);
    } finally {
      setLoading(false);
    }
  }, [activeProject]);

  const openFile = async (entry: FileEntry) => {
    if (!activeProject) return;
    const pid = encodeURIComponent(activeProject.id);
    if (entry.is_dir) {
      await loadDirectory(pid, entry.path);
      return;
    }
    setSelectedFile(entry.path);
    setCenterTab("editor");
    try {
      const res = await api.get<{ content?: string }>(`/api/projects/${pid}/files/content?path=${encodeURIComponent(entry.path)}`);
      setEditorText(res?.content ?? "");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to open file", "bad");
    }
  };

  const resolveConflict = async (filePath: string, strategy: "ours" | "theirs" | "both") => {
    if (!activeProject) return;
    const pid = encodeURIComponent(activeProject.id);
    setResolvingPath(filePath);
    try {
      await api.post(`/api/projects/${pid}/git/conflicts/resolve`, {
        path: filePath,
        strategy,
      });
      pushToast(`Resolved ${filePath} (${strategy})`, "good");
      await loadWorkspace();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to resolve conflict", "bad");
    } finally {
      setResolvingPath(null);
    }
  };

  useEffect(() => {
    void loadWorkspace();
  }, [loadWorkspace]);

  if (loading) return <LoadingState label="Loading IDE Workbench..." />;
  if (!activeProject) {
    return (
      <div className="stack">
        <h1>Workspace IDE</h1>
        <EmptyState
          title="No workspace selected or created"
          how="Create a project first so AIDE can mount its repository and worktrees."
        />
        <div className="row">
          <button className="btn primary" type="button" onClick={() => navigate("/projects")}>
            Create Project
          </button>
        </div>
      </div>
    );
  }

  const parsedDiff = splitUnifiedDiff(diffText);

  return (
    <div className="stack">
      <div className="row">
        <FolderOpen size={18} />
        <h1>{activeProject.name}</h1>
        <span className="path">{activeProject.root_path}</span>
        <span className="spacer" />
        <SearchableSelect
          ariaLabel="Switch IDE workspace"
          value={activeProject.id}
          onChange={(val) => setProjectId(val)}
          options={projects.map((p) => ({
            value: p.id,
            label: p.name,
            subtitle: p.root_path,
          }))}
        />
        <button className="btn small" type="button" onClick={() => navigate("/tasks")}>
          Kanban ({tasks.length})
        </button>
      </div>

      <div className="ide-shell">
        <section className="ide-pane" aria-label="File Explorer">
          <div className="ide-pane-head">
            <div className="tabs">
              <button
                type="button"
                className={explorerMode === "files" ? "active" : ""}
                onClick={() => setExplorerMode("files")}
              >
                Files
              </button>
              <button
                type="button"
                className={explorerMode === "atlas" ? "active" : ""}
                onClick={() => setExplorerMode("atlas")}
              >
                <Network size={12} /> Atlas Map
              </button>
            </div>
            <Badge tone="violet">Worktree</Badge>
          </div>
          {explorerMode === "atlas" ? (
            <div className="ide-tree">
              <AtlasExplorerPane projectId={activeProject.id} rootPath={activeProject.root_path} />
            </div>
          ) : (
            <div className="ide-tree">
              {currentDir !== "." ? (
                <button
                  type="button"
                  className="tree-row"
                  onClick={() => void loadDirectory(encodeURIComponent(activeProject.id), parentDirPath(currentDir))}
                >
                  <ArrowUp size={13} />
                  <span>.. ({currentDir})</span>
                </button>
              ) : null}
              {files.length === 0 ? (
                <EmptyState title="No files mounted" how="Mount repository under /projects or sync .code-workspace." />
              ) : (
                files.map((f) => (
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
          )}
        </section>

        <section className="ide-pane" aria-label="Editor and Terminal">
          <div className="ide-pane-head">
            <div className="tabs">
              <button
                type="button"
                className={centerTab === "editor" ? "active" : ""}
                onClick={() => setCenterTab("editor")}
              >
                <FileCode2 size={13} /> {selectedFile || "File Preview"}
              </button>
              <button
                type="button"
                className={centerTab === "diff" ? "active" : ""}
                onClick={() => setCenterTab("diff")}
              >
                <GitCompare size={13} /> Diff View
              </button>
              <button
                type="button"
                className={centerTab === "conflicts" ? "active" : ""}
                onClick={() => setCenterTab("conflicts")}
              >
                <AlertTriangle size={13} /> Conflicts ({conflicts.length})
              </button>
              <button
                type="button"
                className={centerTab === "wiki" ? "active" : ""}
                onClick={() => setCenterTab("wiki")}
              >
                <BookOpen size={13} /> Wiki &amp; Cache
              </button>
              <button
                type="button"
                className={centerTab === "ledger" ? "active" : ""}
                onClick={() => setCenterTab("ledger")}
              >
                <ListChecks size={13} /> Proof Ledger
              </button>
            </div>
            <Badge tone="muted">Read-only</Badge>
          </div>

          {centerTab === "editor" ? (
            <div className="ide-editor" aria-label="Read-only file preview">
              <MonacoCodePane
                path={selectedFile || "preview.ts"}
                value={editorText}
                readOnly
                height="380px"
              />
            </div>
          ) : centerTab === "diff" ? (
            <div className="ide-editor" aria-label="Read-only diff preview">
              <MonacoDiffPane
                path={selectedFile || "workspace.diff"}
                original={parsedDiff.original}
                modified={parsedDiff.modified}
                readOnly
                height="380px"
              />
            </div>
          ) : centerTab === "wiki" ? (
            <IdeWikiPanel projectId={activeProject.id} />
          ) : centerTab === "ledger" ? (
            <IdeLedgerPanel projectId={activeProject.id} />
          ) : (
            <div className="ide-tree" aria-label="Git merge conflicts">
              {conflicts.length === 0 ? (
                <EmptyState title="No merge conflicts" how="Working tree is clean for this workspace." />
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
                        <button className="btn small" type="button" disabled={busy} onClick={() => void resolveConflict(conflict.path, "ours")}>
                          Accept Ours
                        </button>
                        <button className="btn small" type="button" disabled={busy} onClick={() => void resolveConflict(conflict.path, "theirs")}>
                          Accept Theirs
                        </button>
                        <button className="btn small primary" type="button" disabled={busy} onClick={() => void resolveConflict(conflict.path, "both")}>
                          Accept Both
                        </button>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          )}

          <div className="ide-bottom">
            <div className="ide-pane-head">
              <div className="tabs">
                <button type="button" className={bottomTab === "terminal" ? "active" : ""} onClick={() => setBottomTab("terminal")}>
                  <TermIcon size={13} /> Terminal
                </button>
                <button type="button" className={bottomTab === "tests" ? "active" : ""} onClick={() => setBottomTab("tests")}>
                  Tests
                </button>
                <button type="button" className={bottomTab === "problems" ? "active" : ""} onClick={() => setBottomTab("problems")}>
                  Problems &amp; Sonar{qualityFindings?.total ? ` (${qualityFindings.total})` : ""}
                </button>
              </div>
            </div>
            <div className="ide-terminal">
              {bottomTab === "terminal"
                ? `$ loom workspace: ${activeProject.id}\nReady for sandboxed command execution.`
                : bottomTab === "tests"
                ? "Run tests from the Tests view or via loom-mcp tests.run."
                : formatQualityFindings(qualityFindings)}
            </div>
          </div>
        </section>

        <section className="ide-pane" aria-label="Parallel Agents and PM">
          <div className="ide-pane-head">
            <div className="tabs">
              <button type="button" className={rightTab === "agents" ? "active" : ""} onClick={() => setRightTab("agents")}>
                <Bot size={13} /> Agents ({agents.length})
              </button>
              <button type="button" className={rightTab === "chat" ? "active" : ""} onClick={() => setRightTab("chat")}>
                PM Chat
              </button>
            </div>
          </div>

          <ChatPanel projectId={activeProject.id} />
        </section>
      </div>
    </div>
  );
}

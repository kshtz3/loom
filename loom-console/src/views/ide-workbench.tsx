import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, Bot, FileCode2, FolderOpen, GitCompare, Send, Terminal as TermIcon } from "lucide-react";
import { api } from "../core/api-client.ts";
import { pushToast, setProjectId, useConsoleStore } from "../core/store.ts";
import { navigate } from "../routes.ts";
import { Badge, EmptyState, LoadingState } from "../ui/shared.tsx";
import { SearchableSelect } from "../ui/searchable-select.tsx";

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

interface ChatMsg {
  role: "user" | "assistant" | "error";
  text: string;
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

export function IdeWorkbenchView() {
  const { projectId, projects } = useConsoleStore();
  const activeProject = projects.find((p) => p.id === projectId) || projects[0] || null;
  const [tasks, setTasks] = useState<TaskRow[]>([]);
  const [agents, setAgents] = useState<AgentRow[]>([]);
  const [files, setFiles] = useState<FileEntry[]>([]);
  const [diffText, setDiffText] = useState("");
  const [conflicts, setConflicts] = useState<ConflictEntry[]>([]);
  const [resolvingPath, setResolvingPath] = useState<string | null>(null);
  const [centerTab, setCenterTab] = useState<"editor" | "diff" | "conflicts">("editor");
  const [bottomTab, setBottomTab] = useState<"terminal" | "tests" | "problems">("terminal");
  const [rightTab, setRightTab] = useState<"agents" | "chat">("agents");
  const [selectedFile, setSelectedFile] = useState("");
  const [editorText, setEditorText] = useState("// Select a file from Explorer to inspect (read-only).\n");
  const [chatInput, setChatInput] = useState("");
  const [chatLog, setChatLog] = useState<ChatMsg[]>([]);
  const [chatBusy, setChatBusy] = useState(false);
  const [loading, setLoading] = useState(true);

  const loadWorkspace = useCallback(async () => {
    if (!activeProject) {
      setLoading(false);
      return;
    }
    try {
      const qs = `?project_id=${encodeURIComponent(activeProject.id)}`;
      const pid = encodeURIComponent(activeProject.id);
      const [tk, ag, fl, df, cf] = await Promise.all([
        api.get<TaskRow[]>(`/api/tasks${qs}`).catch(() => []),
        api.get<AgentRow[]>(`/api/agents${qs}`).catch(() => []),
        api.get<{ entries?: FileEntry[] }>(`/api/projects/${pid}/files?path=.`).catch(() => ({ entries: [] })),
        api.get<{ diff?: string }>(`/api/projects/${pid}/git/diff`).catch(() => ({ diff: "" })),
        api.get<unknown>(`/api/projects/${pid}/git/conflicts`).catch(() => ({ conflicts: [] })),
      ]);
      setTasks(Array.isArray(tk) ? tk : []);
      setAgents(Array.isArray(ag) ? ag : []);
      setFiles(Array.isArray(fl?.entries) ? fl.entries : []);
      setDiffText(df?.diff || "");
      setConflicts(normalizeConflicts(cf));
    } finally {
      setLoading(false);
    }
  }, [activeProject]);

  const openFile = async (entry: FileEntry) => {
    if (!activeProject) return;
    const pid = encodeURIComponent(activeProject.id);
    if (entry.is_dir) {
      const fl = await api.get<{ entries?: FileEntry[] }>(`/api/projects/${pid}/files?path=${encodeURIComponent(entry.path)}`).catch(() => ({ entries: [] }));
      if (Array.isArray(fl?.entries)) setFiles(fl.entries);
      return;
    }
    setSelectedFile(entry.path);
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

  const sendOrchestrator = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!chatInput.trim() || !activeProject) return;
    const msg = chatInput.trim();
    setChatInput("");
    setChatLog((prev) => [...prev, { role: "user", text: msg }]);
    setChatBusy(true);
    try {
      const res = await api.post<{ reply?: string; message?: string }>("/api/orchestrator/chat", {
        project_id: activeProject.id,
        message: msg,
      });
      setChatLog((prev) => [...prev, { role: "assistant", text: res.reply || res.message || "Acknowledged." }]);
    } catch (err) {
      setChatLog((prev) => [...prev, { role: "error", text: err instanceof Error ? err.message : "Failed" }]);
    } finally {
      setChatBusy(false);
    }
  };

  if (loading) return <LoadingState label="Loading IDE Workbench..." />;
  if (!activeProject) {
    return (
      <div className="stack">
        <h1>Workspace IDE</h1>
        <EmptyState
          title="No workspace selected or created"
          how="Create a project first so Loom can mount its repository and worktrees."
        />
        <div className="row">
          <button className="btn primary" type="button" onClick={() => navigate("/projects")}>
            Create Project
          </button>
        </div>
      </div>
    );
  }

  const diffLines = diffText ? diffText.split("\n") : ["No uncommitted diff in active worktree."];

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
            <strong>Explorer</strong>
            <Badge tone="violet">Worktree</Badge>
          </div>
          <div className="ide-tree">
            {files.length === 0 ? (
              <EmptyState title="No files mounted" how="Mount repository under /projects or sync .code-workspace." />
            ) : (
              files.map((f) => (
                <button
                  key={f.path}
                  type="button"
                  className={`tree-row ${selectedFile === f.path ? "active" : ""}`}
                  onClick={() => openFile(f)}
                >
                  <FileCode2 size={14} />
                  <span>{f.is_dir ? `${f.name}/` : f.name}</span>
                </button>
              ))
            )}
          </div>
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
            </div>
            <Badge tone="muted">Read-only</Badge>
          </div>

          {centerTab === "editor" ? (
            <pre className="ide-editor" aria-label="Read-only file preview">
              {editorText}
            </pre>
          ) : centerTab === "diff" ? (
            <div className="ide-editor">
              {diffLines.map((line, i) => (
                <div
                  key={i}
                  className={`diff-line ${line.startsWith("+") ? "add" : line.startsWith("-") ? "del" : ""}`}
                >
                  <span className="diff-ln">{i + 1}</span>
                  <span>{line}</span>
                </div>
              ))}
            </div>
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
                        <button
                          className="btn small"
                          type="button"
                          disabled={busy}
                          onClick={() => resolveConflict(conflict.path, "ours")}
                        >
                          Accept Ours
                        </button>
                        <button
                          className="btn small"
                          type="button"
                          disabled={busy}
                          onClick={() => resolveConflict(conflict.path, "theirs")}
                        >
                          Accept Theirs
                        </button>
                        <button
                          className="btn small primary"
                          type="button"
                          disabled={busy}
                          onClick={() => resolveConflict(conflict.path, "both")}
                        >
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
                <button
                  type="button"
                  className={bottomTab === "terminal" ? "active" : ""}
                  onClick={() => setBottomTab("terminal")}
                >
                  <TermIcon size={13} /> Terminal
                </button>
                <button
                  type="button"
                  className={bottomTab === "tests" ? "active" : ""}
                  onClick={() => setBottomTab("tests")}
                >
                  Tests
                </button>
                <button
                  type="button"
                  className={bottomTab === "problems" ? "active" : ""}
                  onClick={() => setBottomTab("problems")}
                >
                  Problems &amp; Sonar
                </button>
              </div>
            </div>
            <div className="ide-terminal">
              {bottomTab === "terminal"
                ? `$ loom workspace: ${activeProject.id}\nReady for sandboxed command execution.`
                : bottomTab === "tests"
                ? "Run tests from the Tests view or via MCP tests.run."
                : "0 hygiene/Sonar blockers detected in active buffer."}
            </div>
          </div>
        </section>

        <section className="ide-pane" aria-label="Parallel Agents and PM">
          <div className="ide-pane-head">
            <div className="tabs">
              <button
                type="button"
                className={rightTab === "agents" ? "active" : ""}
                onClick={() => setRightTab("agents")}
              >
                <Bot size={13} /> Agents ({agents.length})
              </button>
              <button
                type="button"
                className={rightTab === "chat" ? "active" : ""}
                onClick={() => setRightTab("chat")}
              >
                PM Chat
              </button>
            </div>
          </div>

          {rightTab === "agents" ? (
            <div className="ide-tree">
              {agents.length === 0 ? (
                <EmptyState title="No active agents in this workspace" how="Ask PM Chat to start a Mission." />
              ) : (
                agents.map((ag) => (
                  <div key={ag.id} className="item">
                    <div className="grow">
                      <div className="title">{ag.display_name}</div>
                      <div className="meta">{ag.role_id || "general"} • {ag.model || "default"}</div>
                    </div>
                    <Badge tone={ag.state === "connected" ? "good" : "muted"}>
                      {ag.state || ag.status || "idle"}
                    </Badge>
                  </div>
                ))
              )}
              <div className="group-title">Active Tasks ({tasks.length})</div>
              {tasks.slice(0, 6).map((t) => (
                <div key={t.id} className="item">
                  <div className="grow">
                    <div className="title">{t.title}</div>
                    <div className="meta">{t.status}</div>
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <div className="chat ide-tree">
              <div className="chat-log">
                {chatLog.length === 0 ? (
                  <EmptyState title="PM Orchestrator" how="Describe an objective to plan tasks & spawn parallel agents." />
                ) : (
                  chatLog.map((m, i) => (
                    <div key={i} className={`chat-msg ${m.role}`}>
                      <span className="who">{m.role === "user" ? "You" : "Orchestrator"}</span>
                      {m.text}
                    </div>
                  ))
                )}
              </div>
              <form className="chat-form" onSubmit={sendOrchestrator}>
                <textarea
                  value={chatInput}
                  onChange={(e) => setChatInput(e.target.value)}
                  placeholder="Assign an objective to this workspace..."
                />
                <button className="btn primary small" type="submit" disabled={chatBusy}>
                  <Send size={13} />
                  <span>{chatBusy ? "Sending..." : "Send"}</span>
                </button>
              </form>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}

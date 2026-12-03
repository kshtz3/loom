import { useCallback, useEffect, useState } from "react";
import { GitCommit, RefreshCw, Undo2 } from "lucide-react";
import { api } from "../core/api-client.ts";
import { relTime, shortId } from "../core/format.ts";
import { pushToast, useConsoleStore } from "../core/store.ts";
import { DiffViewer } from "../ui/diff-viewer.tsx";
import { Badge, Card, EmptyState, ErrorState, LoadingState } from "../ui/shared.tsx";

interface GitStatus {
  branch: string;
  staged: string[];
  unstaged: string[];
  untracked: string[];
}

interface BranchList {
  current: string;
  branches: { name: string; current: boolean }[];
}

interface CommitRow {
  sha: string;
  author: string;
  timestamp: string;
  subject: string;
}

interface ConflictList {
  conflicts?: { path: string; hunks: unknown[] }[];
}

const EMPTY_STATUS: GitStatus = { branch: "", staged: [], unstaged: [], untracked: [] };

export function GitWorkbenchView() {
  const { projectId, projects } = useConsoleStore();
  const active = projects.find((p) => p.id === projectId) || projects[0];
  const pid = active ? encodeURIComponent(active.id) : "";
  const [status, setStatus] = useState<GitStatus>(EMPTY_STATUS);
  const [branches, setBranches] = useState<BranchList>({ current: "", branches: [] });
  const [commits, setCommits] = useState<CommitRow[]>([]);
  const [conflicts, setConflicts] = useState<string[]>([]);
  const [diff, setDiff] = useState("");
  const [picked, setPicked] = useState<string[]>([]);
  const [message, setMessage] = useState("");
  const [branchName, setBranchName] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!pid) {
      setLoading(false);
      return;
    }
    setError(null);
    try {
      const st = await api.get<GitStatus>(`/api/projects/${pid}/git/status`).catch(() => null);
      if (!st) {
        setStatus(EMPTY_STATUS);
        setBranches({ current: "", branches: [] });
        setCommits([]);
        setDiff("");
        setConflicts([]);
        setPicked([]);
        setError("No worktree found for this project. Import or clone a repository to use Git features.");
        setLoading(false);
        return;
      }
      const [br, cm, df, cf] = await Promise.all([
        api.get<BranchList>(`/api/projects/${pid}/git/branches`),
        api.get<CommitRow[]>(`/api/projects/${pid}/git/commits?limit=15`),
        api.get<{ diff?: string }>(`/api/projects/${pid}/git/diff`),
        api.get<ConflictList>(`/api/projects/${pid}/git/conflicts`).catch(() => ({ conflicts: [] })),
      ]);
      setStatus(st);
      setBranches(br);
      setCommits(Array.isArray(cm) ? cm : []);
      setDiff(df?.diff || "");
      setConflicts((cf?.conflicts || []).map((c) => c.path));
      setPicked([]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load Git state");
    } finally {
      setLoading(false);
    }
  }, [pid]);

  useEffect(() => {
    setLoading(true);
    void load();
  }, [load]);

  const act = async (label: string, run: () => Promise<unknown>) => {
    try {
      await run();
      pushToast(label, "good");
      await load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : `${label} failed`, "bad");
    }
  };

  const toggle = (path: string) =>
    setPicked((cur) => (cur.includes(path) ? cur.filter((p) => p !== path) : [...cur, path]));

  if (!active) {
    return (
      <div className="stack">
        <h1>Git &amp; Diffs</h1>
        <EmptyState title="Select a workspace" how="Choose a project from the top bar to inspect its branches, commits, and diffs." />
      </div>
    );
  }
  if (loading) return <LoadingState label="Loading Git workbench..." />;
  if (error) return <ErrorState message={error} onRetry={load} />;

  const stagedSet = new Set(status.staged);
  const changed = [...new Set([...status.staged, ...status.unstaged, ...status.untracked])];
  const toStage = picked.filter((p) => !stagedSet.has(p));
  const toUnstage = picked.filter((p) => stagedSet.has(p));

  return (
    <div className="stack section-gap">
      <div className="view-head">
        <div>
          <h1>Git &amp; Diffs</h1>
          <p className="muted small">{active.name} on <strong>{status.branch || branches.current || "-"}</strong></p>
        </div>
        <button className="btn" type="button" onClick={load}>
          <RefreshCw size={14} />
          <span>Refresh</span>
        </button>
      </div>

      {conflicts.length > 0 ? (
        <div className="notice warn" role="alert">
          <strong>{conflicts.length} conflicted file(s):</strong> {conflicts.join(", ")}. Resolve them in the Artifact Inspector before committing.
        </div>
      ) : null}

      <div className="split">
        <Card title="Changes" sub="Select files to stage or unstage" actions={<Badge tone="violet">{changed.length} changed</Badge>}>
          {changed.length === 0 ? (
            <EmptyState title="Working tree clean" how="Agent edits appear here as soon as they touch the worktree." />
          ) : (
            <ul className="list">
              {changed.map((path) => (
                <li key={path} className="item">
                  <label className="row grow">
                    <input type="checkbox" checked={picked.includes(path)} onChange={() => toggle(path)} />
                    <span className="path">{path}</span>
                  </label>
                  <Badge tone={stagedSet.has(path) ? "good" : "muted"}>{stagedSet.has(path) ? "staged" : "unstaged"}</Badge>
                </li>
              ))}
            </ul>
          )}
          <div className="row">
            <button
              className="btn"
              type="button"
              disabled={toStage.length === 0}
              onClick={() => act("Staged files", () => api.post(`/api/projects/${pid}/git/stage`, { paths: toStage }))}
            >
              Stage selected
            </button>
            <button
              className="btn ghost"
              type="button"
              disabled={toUnstage.length === 0}
              onClick={() => act("Unstaged files", () => api.post(`/api/projects/${pid}/git/unstage`, { paths: toUnstage }))}
            >
              Unstage selected
            </button>
          </div>
          <form
            className="form"
            onSubmit={(e) => {
              e.preventDefault();
              if (!message.trim()) return;
              void act("Committed", async () => {
                await api.post(`/api/projects/${pid}/git/commit`, { message: message.trim() });
                setMessage("");
              });
            }}
          >
            <label className="field">
              <span>Commit message</span>
              <textarea value={message} onChange={(e) => setMessage(e.target.value)} />
            </label>
            <div className="row end">
              <button className="btn primary" type="submit" disabled={status.staged.length === 0 || !message.trim()}>
                <GitCommit size={14} />
                <span>Commit {status.staged.length} file(s)</span>
              </button>
            </div>
          </form>
        </Card>

        <div className="stack">
          <Card title="Branches" sub={`Current: ${branches.current || "-"}`}>
            <ul className="list">
              {branches.branches.map((b) => (
                <li key={b.name} className="item">
                  <span className="grow path">{b.name}</span>
                  {b.current ? <Badge tone="good">current</Badge> : null}
                </li>
              ))}
            </ul>
            <form
              className="row"
              onSubmit={(e) => {
                e.preventDefault();
                if (!branchName.trim()) return;
                void act("Branch created", async () => {
                  await api.post(`/api/projects/${pid}/git/branches`, { branch_name: branchName.trim() });
                  setBranchName("");
                });
              }}
            >
              <input className="grow" aria-label="New branch name" value={branchName} onChange={(e) => setBranchName(e.target.value)} placeholder="new-branch" />
              <button className="btn" type="submit" disabled={!branchName.trim()}>Create branch</button>
            </form>
          </Card>

          <Card title="Recent commits" sub="Rollback creates a revert and needs approval">
            {commits.length === 0 ? (
              <EmptyState title="No commits yet" />
            ) : (
              <ul className="list">
                {commits.map((c) => (
                  <li key={c.sha} className="item">
                    <div className="grow">
                      <div className="title">{c.subject}</div>
                      <div className="meta">{shortId(c.sha)} - {c.author} - {relTime(c.timestamp)}</div>
                    </div>
                    <button
                      className="btn danger-outline small"
                      type="button"
                      onClick={() => act("Revert requested", () => api.post(`/api/projects/${pid}/git/revert`, { commit_sha: c.sha }))}
                    >
                      <Undo2 size={12} />
                      <span>Rollback</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      </div>

      <Card title="Working diff" sub="Uncommitted changes in the active worktree">
        <DiffViewer diff={diff} emptyLabel="No uncommitted diff in the active worktree." />
      </Card>
    </div>
  );
}

import { useCallback, useEffect, useState } from "react";
import { MessageSquarePlus, RefreshCw, Send, Users } from "lucide-react";
import { api } from "../core/api-client.ts";
import { relTime } from "../core/format.ts";
import { pushToast, useConsoleStore } from "../core/store.ts";
import { Badge, EmptyState, LoadingState } from "../ui/shared.tsx";

interface GroupThread {
  id: string;
  project_id: string;
  title: string;
  status?: string;
  message_count?: number;
  updated_at?: string | null;
  created_at?: string | null;
}

interface ThreadMessage {
  id: string;
  thread_id: string;
  seq: number;
  sender_kind: string;
  sender_label: string;
  message_type: string;
  mentions: string[];
  content: string;
  created_at?: string | null;
}

const MENTION_CHIPS = ["@architect", "@backend", "@frontend", "@challenger", "@auditor"];

export function ThreadsPanel({ projectId }: { projectId: string }) {
  const { streamTopics } = useConsoleStore();
  const [threads, setThreads] = useState<GroupThread[]>([]);
  const [selectedId, setSelectedId] = useState<string>("");
  const [messages, setMessages] = useState<ThreadMessage[]>([]);
  const [newTitle, setNewTitle] = useState("");
  const [draft, setDraft] = useState("");
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);

  const loadThreads = useCallback(async () => {
    if (!projectId) {
      setThreads([]);
      setSelectedId("");
      return;
    }
    setLoading(true);
    try {
      const data = await api.get<GroupThread[]>(
        `/api/projects/${encodeURIComponent(projectId)}/threads`,
      );
      const list = Array.isArray(data) ? data : [];
      setThreads(list);
      setSelectedId((prev) => (prev && list.some((t) => t.id === prev) ? prev : list[0]?.id || ""));
    } catch {
      setThreads([]);
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  const loadMessages = useCallback(async (threadId: string) => {
    if (!threadId) {
      setMessages([]);
      return;
    }
    try {
      const data = await api.get<ThreadMessage[]>(
        `/api/threads/${encodeURIComponent(threadId)}/messages`,
      );
      setMessages(Array.isArray(data) ? data : []);
    } catch {
      setMessages([]);
    }
  }, []);

  useEffect(() => {
    void loadThreads();
  }, [loadThreads]);

  useEffect(() => {
    void loadMessages(selectedId);
  }, [selectedId, loadMessages]);

  const lastThreadEvtId = streamTopics.thread[0]?.id || "";
  useEffect(() => {
    if (!lastThreadEvtId || !projectId) return;
    void loadThreads();
    if (selectedId) void loadMessages(selectedId);
  }, [lastThreadEvtId, projectId, selectedId, loadThreads, loadMessages]);

  const createThread = async (e: React.FormEvent) => {
    e.preventDefault();
    const title = newTitle.trim();
    if (!projectId || !title) return;
    setBusy(true);
    try {
      const created = await api.post<GroupThread>(
        `/api/projects/${encodeURIComponent(projectId)}/threads`,
        { title },
      );
      setNewTitle("");
      await loadThreads();
      if (created?.id) setSelectedId(created.id);
      pushToast("Thread created", "good");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to create thread", "bad");
    } finally {
      setBusy(false);
    }
  };

  const runRoundtable = async () => {
    const topic = newTitle.trim() || threads.find((t) => t.id === selectedId)?.title || "Coordinate next milestone";
    if (!projectId) return;
    setBusy(true);
    try {
      const res = await api.post<{ thread_id?: string; total_turns?: number }>("/api/orchestrator/team-roundtable", {
        project_id: projectId,
        topic,
        max_turns: 4,
      });
      setNewTitle("");
      await loadThreads();
      if (res?.thread_id) {
        setSelectedId(res.thread_id);
        await loadMessages(res.thread_id);
      }
      pushToast(`Roundtable completed (${res?.total_turns ?? 0} turns)`, "good");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Roundtable failed", "bad");
    } finally {
      setBusy(false);
    }
  };

  const postMessage = async (e: React.FormEvent) => {
    e.preventDefault();
    const content = draft.trim();
    if (!selectedId || !content) return;
    const mentions = MENTION_CHIPS.filter((m) => content.includes(m)).map((m) => m.slice(1));
    setBusy(true);
    try {
      await api.post(`/api/threads/${encodeURIComponent(selectedId)}/messages`, {
        content,
        sender_kind: "user",
        sender_label: "Operator",
        message_type: "discussion",
        mentions,
      });
      setDraft("");
      await loadMessages(selectedId);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to post message", "bad");
    } finally {
      setBusy(false);
    }
  };

  if (!projectId) {
    return (
      <div className="wb-dock-pad">
        <EmptyState title="Select a project" how="Choose a workspace to view agent group threads." />
      </div>
    );
  }

  return (
    <div className="wb-threads">
      <form className="wb-thread-create" onSubmit={createThread}>
        <input
          type="text"
          value={newTitle}
          onChange={(e) => setNewTitle(e.target.value)}
          placeholder="New agent thread topic..."
          aria-label="New thread topic"
        />
        <button type="submit" className="btn small" disabled={busy || !newTitle.trim()}>
          <MessageSquarePlus size={13} />
          <span>New</span>
        </button>
        <button
          type="button"
          className="btn small"
          title="Run live multi-agent roundtable (@architect, @backend, @frontend, @challenger)"
          disabled={busy || !projectId}
          onClick={() => void runRoundtable()}
        >
          <Users size={13} />
          <span>Roundtable</span>
        </button>
        <button
          type="button"
          className="btn ghost small"
          aria-label="Refresh threads"
          onClick={() => void loadThreads()}
        >
          <RefreshCw size={13} />
        </button>
      </form>

      {loading ? <LoadingState label="Loading threads..." /> : null}

      <div className="wb-thread-list" role="tablist" aria-label="Agent group threads">
        {threads.length === 0 ? (
          <div className="muted small">No group threads yet. Start one above.</div>
        ) : (
          threads.map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={t.id === selectedId}
              className={`wb-thread-chip ${t.id === selectedId ? "active" : ""}`}
              onClick={() => setSelectedId(t.id)}
            >
              <span className="wb-thread-chip-title">{t.title}</span>
              <Badge tone="muted">{t.message_count ?? 0}</Badge>
            </button>
          ))
        )}
      </div>

      <div className="wb-thread-messages" aria-label="Thread message feed">
        {!selectedId ? (
          <EmptyState title="No thread selected" how="Create or select a thread to coordinate specialists." />
        ) : messages.length === 0 ? (
          <EmptyState title="Empty thread" how="Post a directive with @mentions to kick off discussion." />
        ) : (
          messages.map((m) => (
            <article key={m.id} className="wb-thread-msg">
              <div className="wb-thread-msg-head">
                <strong>{m.sender_label || m.sender_kind}</strong>
                <Badge tone={m.sender_kind === "orchestrator" ? "violet" : m.sender_kind === "user" ? "info" : "muted"}>
                  {m.message_type}
                </Badge>
                <span className="spacer" />
                <span className="muted small">{relTime(m.created_at)}</span>
              </div>
              <p className="wb-thread-msg-body">{m.content}</p>
            </article>
          ))
        )}
      </div>

      {selectedId ? (
        <form className="wb-thread-composer" onSubmit={postMessage}>
          <div className="wb-chip-row">
            {MENTION_CHIPS.map((chip) => (
              <button
                key={chip}
                type="button"
                className="wb-mention-chip"
                onClick={() => setDraft((prev) => `${prev}${prev && !prev.endsWith(" ") ? " " : ""}${chip} `)}
              >
                {chip}
              </button>
            ))}
          </div>
          <div className="row gap-sm">
            <input
              type="text"
              className="grow"
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              placeholder="Message agents in thread..."
              aria-label="Thread message input"
            />
            <button type="submit" className="btn primary small" disabled={busy || !draft.trim()}>
              <Send size={13} />
              <span>Post</span>
            </button>
          </div>
        </form>
      ) : null}
    </div>
  );
}

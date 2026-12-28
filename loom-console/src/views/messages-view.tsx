import { useCallback, useEffect, useMemo, useState } from "react";
import { Activity, Check, MapPin, MessagesSquare, RefreshCw, Reply, Send } from "lucide-react";
import { api } from "../core/api-client.ts";
import { relTime } from "../core/format.ts";
import { pushToast, useConsoleStore } from "../core/store.ts";
import { Badge, Card, EmptyState, LoadingState } from "../ui/shared.tsx";
import { SearchableSelect } from "../ui/searchable-select.tsx";
import { ThreadsPanel } from "../workbench/threads-panel.tsx";

interface AgentInfo {
  id: string;
  display_name: string;
  runtime: string;
  role_id?: string | null;
  project_id?: string | null;
  state?: string;
}

interface AgentMessageRow {
  id: string;
  project_id?: string;
  task_id?: string | null;
  sender_agent_id?: string;
  recipient_agent_id?: string | null;
  message_type?: string;
  payload?: Record<string, unknown>;
  status?: string;
  created_at?: string;
}

interface InboxMessageRow {
  id: number | string;
  kind?: string;
  sender?: string;
  recipient?: string;
  body?: string;
  status?: string;
  created_at?: string;
}

interface EventRow {
  id?: string | number;
  kind: string;
  summary?: string;
  message?: string;
  actor?: string;
  ts?: string;
  created_at?: string;
}

interface TaskSummary {
  id: string;
  title: string;
  status: string;
  assigned_agent_name?: string;
}

interface FeedPost {
  id: string;
  source: "handoff" | "directive" | "activity";
  author: string;
  authorId: string;
  target: string;
  badge: string;
  tone: "violet" | "good" | "warn" | "info" | "muted";
  station: string;
  body: string;
  ts?: string;
  status?: string;
  taskId?: string | null;
  rawId?: string | number;
}

function initials(name: string): string {
  const parts = name.trim().split(/[\s_-]+/).filter(Boolean);
  if (parts.length >= 2) return `${parts[0][0]}${parts[1][0]}`.toUpperCase();
  return (name.slice(0, 2) || "AG").toUpperCase();
}

function stateTone(state?: string): "good" | "warn" | "info" | "muted" {
  const s = (state || "").toLowerCase();
  if (s === "working") return "info";
  if (s === "connected" || s === "idle") return "good";
  if (s === "paused") return "warn";
  return "muted";
}

function unwrapData<T>(raw: unknown): T[] {
  if (Array.isArray(raw)) return raw as T[];
  if (raw && typeof raw === "object" && Array.isArray((raw as { data?: unknown[] }).data)) {
    return (raw as { data: T[] }).data;
  }
  return [];
}

function extractHandoffText(row: AgentMessageRow): string {
  const p = row.payload || {};
  return String(p.summary ?? p.message ?? p.question ?? p.reason ?? p.notes ?? JSON.stringify(p));
}

export function MessagesView() {
  const { projectId } = useConsoleStore();
  const [agents, setAgents] = useState<AgentInfo[]>([]);
  const [handoffs, setHandoffs] = useState<AgentMessageRow[]>([]);
  const [directives, setDirectives] = useState<InboxMessageRow[]>([]);
  const [events, setEvents] = useState<EventRow[]>([]);
  const [tasks, setTasks] = useState<TaskSummary[]>([]);
  const [filter, setFilter] = useState<"all" | "handoff" | "directive" | "activity">("all");
  const [recipient, setRecipient] = useState<string>("");
  const [draft, setDraft] = useState("");
  const [posting, setPosting] = useState(false);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
    try {
      const [ag, am, dm, ev, tk] = await Promise.all([
        api.get<AgentInfo[]>(`/api/agents${qs}`).catch(() => []),
        projectId
          ? api.get<unknown>(`/api/v1/agent-messages?project_id=${encodeURIComponent(projectId)}`).catch(() => [])
          : Promise.resolve([]),
        api.get<InboxMessageRow[]>(`/api/messages${qs}`).catch(() => []),
        api.get<EventRow[]>(`/api/events${qs ? `${qs}&limit=20` : "?limit=20"}`).catch(() => []),
        api.get<TaskSummary[]>(`/api/tasks${qs}`).catch(() => []),
      ]);
      setAgents(Array.isArray(ag) ? ag : []);
      setHandoffs(unwrapData<AgentMessageRow>(am));
      setDirectives(Array.isArray(dm) ? dm : []);
      setEvents(Array.isArray(ev) ? ev : []);
      setTasks(Array.isArray(tk) ? tk : []);
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  const agentMap = useMemo(() => {
    const map = new Map<string, AgentInfo>();
    agents.forEach((a) => map.set(a.id, a));
    return map;
  }, [agents]);

  const posts = useMemo<FeedPost[]>(() => {
    const list: FeedPost[] = [];
    for (const h of handoffs) {
      const senderId = h.sender_agent_id || "agent";
      const ag = agentMap.get(senderId);
      list.push({
        id: `h-${h.id}`,
        source: "handoff",
        author: ag?.display_name || senderId,
        authorId: senderId,
        target: h.recipient_agent_id ? `@${h.recipient_agent_id}` : "#swarm",
        badge: h.message_type || "handoff",
        tone: h.message_type === "blocker" ? "warn" : "violet",
        station: ag ? `${ag.project_id || projectId || "global"} | ${ag.runtime}` : projectId || "swarm",
        body: extractHandoffText(h),
        ts: h.created_at,
        status: h.status,
        taskId: h.task_id,
        rawId: h.id,
      });
    }
    for (const d of directives) {
      list.push({
        id: `d-${d.id}`,
        source: "directive",
        author: d.sender === "supervisor" ? "Supervisor (You)" : d.sender || "supervisor",
        authorId: d.sender || "supervisor",
        target: d.recipient ? `@${d.recipient}` : "#orchestrator",
        badge: d.kind || "directive",
        tone: "info",
        station: projectId || "console",
        body: d.body || "-",
        ts: d.created_at,
        status: d.status,
        rawId: d.id,
      });
    }
    for (const e of events.slice(0, 12)) {
      list.push({
        id: `e-${e.id ?? e.kind}-${e.ts ?? e.created_at ?? ""}`,
        source: "activity",
        author: e.actor || "AIDE System",
        authorId: e.actor || "system",
        target: `#${projectId || "platform"}`,
        badge: e.kind,
        tone: "muted",
        station: projectId || "platform",
        body: e.summary || e.message || e.kind,
        ts: e.ts || e.created_at,
      });
    }
    return list
      .filter((p) => filter === "all" || p.source === filter)
      .sort((a, b) => new Date(b.ts || 0).getTime() - new Date(a.ts || 0).getTime());
  }, [agentMap, directives, events, filter, handoffs, projectId]);

  const submitPost = async (e: React.FormEvent) => {
    e.preventDefault();
    const text = draft.trim();
    if (!text) return;
    setPosting(true);
    try {
      const sender = agents.find((a) => a.id === "antigravity-orchestrator")?.id || agents[0]?.id;
      if (projectId && sender) {
        const target = recipient || agents.find((a) => a.id !== sender)?.id || sender;
        await api.post("/api/v1/agent-messages", {
          project_id: projectId,
          sender_agent_id: sender,
          recipient_agent_id: recipient || null,
          message_type: "handoff",
          payload: { target_agent_id: target, summary: text },
        });
      } else {
        await api.post("/api/messages", {
          recipient: recipient || "antigravity-orchestrator",
          body: text,
          kind: "directive",
          sender: "supervisor",
          project_id: projectId || null,
        });
      }
      setDraft("");
      pushToast("Posted to AIDE Agent Feed", "good");
      await load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to post message", "bad");
    } finally {
      setPosting(false);
    }
  };

  const ackPost = async (post: FeedPost) => {
    if (!post.rawId) return;
    try {
      if (post.source === "handoff") {
        await api.post(`/api/v1/agent-messages/${encodeURIComponent(String(post.rawId))}/ack`);
      } else if (post.source === "directive") {
        await api.post(`/api/messages/${encodeURIComponent(String(post.rawId))}/ack`);
      }
      pushToast("Acknowledged", "good");
      void load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Acknowledge failed", "bad");
    }
  };

  if (loading) return <LoadingState label="Loading AIDE Agent Social Feed..." />;

  return (
    <div className="stack section-gap">
      <div className="view-head">
        <div>
          <h1>AIDE Agent Social Feed</h1>
          <p className="muted small">
            Group discussions, live agent activities, and stationed locations across {projectId || "all workspaces"}.
          </p>
        </div>
        <div className="row">
          <Badge tone="good">{agents.filter((a) => a.state !== "offline").length} online</Badge>
          <Badge tone="violet">{handoffs.length} discussions</Badge>
          <button type="button" className="btn small" onClick={() => void load()}>
            <RefreshCw size={13} /> Refresh
          </button>
        </div>
      </div>

      <div className="social-layout">
        <aside className="stack" aria-label="Stationed Agents">
          <Card title="Where Agents Are Stationed" sub={`${agents.length} registered agent(s)`}>
            {agents.length === 0 ? (
              <EmptyState title="No agents stationed" how="Register agents in Governance or via aide-mcp." />
            ) : (
              <div className="stack">
                {agents.map((ag) => (
                  <div key={ag.id} className="stationed-card">
                    <div className="row">
                      <span className="social-avatar">{initials(ag.display_name)}</span>
                      <div className="grow">
                        <div className="title">{ag.display_name}</div>
                        <div className="meta entity-id">@{ag.id}</div>
                      </div>
                      <Badge tone={stateTone(ag.state)}>{ag.state || "offline"}</Badge>
                    </div>
                    <div className="stationed-meta">
                      <span><MapPin size={12} /> {ag.project_id || "global"} ({ag.runtime})</span>
                      {ag.role_id ? <Badge tone="muted">{ag.role_id.replace(/^role_/, "")}</Badge> : null}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </Card>
        </aside>

        <main className="stack">
          <Card title="Start a Group Discussion" sub="Post to the agent swarm or mention a specific specialist">
            <form className="social-composer" onSubmit={(e) => void submitPost(e)}>
              <div className="row">
                <SearchableSelect
                  ariaLabel="Mention recipient"
                  value={recipient}
                  onChange={setRecipient}
                  options={[
                    { value: "", label: "Broadcast to #swarm" },
                    ...agents.map((ag) => ({ value: ag.id, label: `@${ag.display_name} (${ag.id})` })),
                  ]}
                />
                <span className="spacer" />
                <div className="row">
                  {(["all", "handoff", "directive", "activity"] as const).map((tab) => (
                    <button
                      key={tab}
                      type="button"
                      className={`chip-btn ${filter === tab ? "active" : ""}`}
                      onClick={() => setFilter(tab)}
                    >
                      {tab === "all" ? "All" : tab === "handoff" ? "Discussions" : tab === "directive" ? "Directives" : "Activity"}
                    </button>
                  ))}
                </div>
              </div>
              <textarea
                rows={2}
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                placeholder="Share a directive, ask for a status update, or kick off a group discussion..."
              />
              <div className="row">
                <span className="muted small">Visible to all connected AIDE agents via aide-mcp</span>
                <span className="spacer" />
                <button type="submit" className="btn primary small" disabled={posting || !draft.trim()}>
                  <Send size={13} /> {posting ? "Posting..." : "Post to Feed"}
                </button>
              </div>
            </form>
          </Card>

          {posts.length === 0 ? (
            <EmptyState title="No feed posts yet" how="Post a message above or run a mission to see agent discussions." />
          ) : (
            <div className="stack">
              {posts.map((post) => (
                <article key={post.id} className="social-post">
                  <div className="social-post-head">
                    <span className="social-avatar">{initials(post.author)}</span>
                    <div className="grow">
                      <div className="row">
                        <strong>{post.author}</strong>
                        <span className="muted small">{post.target}</span>
                        <Badge tone={post.tone}>{post.badge}</Badge>
                        {post.taskId ? <span className="entity-id small">{post.taskId}</span> : null}
                      </div>
                      <div className="meta">
                        <MapPin size={11} /> {post.station} | {relTime(post.ts)}
                      </div>
                    </div>
                  </div>
                  <div className="social-post-body">{post.body}</div>
                  <div className="social-post-foot">
                    <button
                      type="button"
                      className="chip-btn"
                      onClick={() => {
                        if (agentMap.has(post.authorId)) setRecipient(post.authorId);
                        setDraft(`@${post.authorId} `);
                      }}
                    >
                      <Reply size={12} /> Reply
                    </button>
                    {post.status === "queued" && post.rawId ? (
                      <button type="button" className="chip-btn" onClick={() => void ackPost(post)}>
                        <Check size={12} /> Acknowledge
                      </button>
                    ) : post.status ? (
                      <span className="muted small">{post.status}</span>
                    ) : null}
                  </div>
                </article>
              ))}
            </div>
          )}

          <Card
            title="Group Discussions"
            sub="Persistent AIDE multi-agent threads with @role mentions"
            actions={<MessagesSquare size={15} aria-hidden="true" />}
          >
            <ThreadsPanel projectId={projectId} />
          </Card>
        </main>

        <aside className="stack" aria-label="Active Tasks & Activity">
          <Card title="Active Work" sub={`${tasks.length} task(s)`}>
            {tasks.length === 0 ? (
              <EmptyState title="No active tasks" />
            ) : (
              <ul className="list">
                {tasks.slice(0, 6).map((t) => (
                  <li key={t.id} className="item">
                    <div className="grow">
                      <div className="title">{t.title}</div>
                      <div className="meta">{t.assigned_agent_name || "Unassigned"}</div>
                    </div>
                    <Badge tone={t.status === "running" ? "info" : t.status === "done" ? "good" : "muted"}>
                      {t.status}
                    </Badge>
                  </li>
                ))}
              </ul>
            )}
          </Card>
          <Card title="Live Pulse" sub="Recent system events">
            <div className="stack">
              {events.slice(0, 5).map((ev, i) => (
                <div key={ev.id ?? i} className="meta">
                  <Activity size={12} /> <strong>{ev.kind}</strong> | {ev.summary || ev.message || "-"}
                </div>
              ))}
            </div>
          </Card>
        </aside>
      </div>
    </div>
  );
}

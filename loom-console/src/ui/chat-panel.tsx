import { useCallback, useEffect, useRef, useState } from "react";
import { Bot, Users, Clock } from "lucide-react";
import { api } from "../core/api-client.ts";
import { pushToast } from "../core/store.ts";
import { Badge, EmptyState } from "./shared.tsx";
import { ChatMessage, type ChatMessageProps } from "./chat-message.tsx";
import { ChatInput } from "./chat-input.tsx";

interface AgentRosterEntry {
  id: string;
  display_name: string;
  state?: string;
  role_id?: string | null;
  model?: string;
}

export interface ChatPanelProps {
  projectId: string;
  className?: string;
  externalDraft?: string;
  onDraftConsumed?: () => void;
  onAssistantReply?: (reply: string) => void;
  headerSlot?: React.ReactNode;
  footerSlot?: React.ReactNode;
}

export function ChatPanel({
  projectId,
  className,
  externalDraft,
  onDraftConsumed,
  onAssistantReply,
  headerSlot,
  footerSlot,
}: ChatPanelProps) {
  const [messages, setMessages] = useState<ChatMessageProps[]>([]);
  const [inputValue, setInputValue] = useState("");
  const [busy, setBusy] = useState(false);
  const [roster, setRoster] = useState<AgentRosterEntry[]>([]);
  const messagesEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView?.({ behavior: "smooth" });
  }, [messages]);

  useEffect(() => {
    if (externalDraft) {
      setInputValue(externalDraft);
      onDraftConsumed?.();
    }
  }, [externalDraft, onDraftConsumed]);

  const loadRoster = useCallback(async () => {
    if (!projectId) {
      setRoster([]);
      return;
    }
    try {
      const agents = await api.get<AgentRosterEntry[]>(`/api/agents?project_id=${encodeURIComponent(projectId)}`);
      if (Array.isArray(agents)) setRoster(agents);
    } catch {
      setRoster([]);
    }
  }, [projectId]);

  useEffect(() => {
    void loadRoster();
  }, [loadRoster]);

  const sendMessage = async (text: string, files: File[]) => {
    setBusy(true);
    const userMsg: ChatMessageProps = {
      id: `u-${Date.now()}`,
      role: "user",
      text,
      timestamp: new Date().toISOString(),
      status: "delivered",
    };
    setMessages((prev) => [...prev, userMsg]);
    setInputValue("");
    try {
      const res = await api.post<{ reply?: string; message?: string }>("/api/orchestrator/chat", {
        project_id: projectId,
        message: text,
        files: files.map((f) => ({ name: f.name, type: f.type })),
      });
      const replyText = res.reply || res.message || "Acknowledged.";
      const assistantMsg: ChatMessageProps = {
        id: `a-${Date.now()}`,
        role: "assistant",
        text: replyText,
        timestamp: new Date().toISOString(),
        status: "delivered",
        agentName: "AIDE Orchestrator",
        agentRole: "Project Manager",
      };
      setMessages((prev) => [...prev, assistantMsg]);
      onAssistantReply?.(replyText);
    } catch (err) {
      const errMsg: ChatMessageProps = {
        id: `e-${Date.now()}`,
        role: "error",
        text: err instanceof Error ? err.message : "Failed to send message",
        timestamp: new Date().toISOString(),
        status: "error",
      };
      setMessages((prev) => [...prev, errMsg]);
      pushToast(err instanceof Error ? err.message : "Failed", "bad");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className={`chat-panel ${className || ""}`}>
      <div className="chat-panel-header">
        <div className="chat-panel-title">
          <Bot size={16} />
          <span>AIDE Orchestrator</span>
        </div>
        <div className="chat-panel-controls">
          {headerSlot}
          <Badge tone={roster.length > 0 ? "good" : "muted"}>{roster.length} agent(s)</Badge>
        </div>
      </div>
      <div className="chat-panel-body">
        <div className="chat-log">
          {messages.length === 0 ? (
            <EmptyState
              title="AIDE Orchestrator"
              how="Describe an objective or use Voice Bar to plan tasks and steer agents."
            />
          ) : (
            messages.map((m) => (
              <ChatMessage key={m.id} {...m} onCopy={(t) => void navigator.clipboard?.writeText(t)} />
            ))
          )}
          {busy ? (
            <div className="chat-msg typing">
              <span className="chat-msg-who">AIDE Orchestrator is thinking...</span>
              <Clock size={14} className="pulse" />
            </div>
          ) : null}
          <div ref={messagesEndRef} />
        </div>
      </div>
      <div className="chat-panel-roster">
        <div className="chat-roster-head">
          <Users size={14} />
          <span>Swarm Roster</span>
        </div>
        <div className="chat-roster-list">
          {roster.length === 0 ? (
            <div className="chat-roster-empty">No active agents</div>
          ) : (
            roster.map((a) => (
              <div key={a.id} className="chat-roster-item">
                <div className="chat-roster-info">
                  <div className="chat-roster-name">{a.display_name}</div>
                  <div className="chat-roster-role">{a.role_id || "general"} | {a.model || "default"}</div>
                </div>
                <Badge tone={a.state === "connected" ? "good" : "muted"}>{a.state || "idle"}</Badge>
              </div>
            ))
          )}
        </div>
      </div>
      {footerSlot}
      <div className="chat-panel-input">
        <ChatInput value={inputValue} onChange={setInputValue} onSubmit={sendMessage} busy={busy} />
      </div>
    </section>
  );
}

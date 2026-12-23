import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Bot, Clock, History, Plus, SlidersHorizontal, Users, Workflow, X } from "lucide-react";
import { api } from "../core/api-client.ts";
import { workspaceReadFile } from "../core/desktop-bridge.ts";
import { pushToast } from "../core/store.ts";
import {
  getWorkbenchState,
  openFileTab,
  setAiModelSelection,
  setWorkbenchState,
  useWorkbenchStore,
} from "../core/workbench-store.ts";
import { Badge, EmptyState } from "./shared.tsx";
import { ChatMessage, type ChatMessageProps, type ToolTraceItem } from "./chat-message.tsx";
import { ChatInput, type WorkflowOption } from "./chat-input.tsx";
import {
  AiSettingsPopover,
  DEFAULT_AI_SETTINGS,
  type AdvancedAiSettings,
  type ProviderCatalogEntry,
} from "./ai-settings-popover.tsx";

interface AgentRosterEntry {
  id: string;
  display_name: string;
  state?: string;
  role_id?: string | null;
  model?: string;
}

interface PersistedChatRow {
  id: number | string;
  role: "user" | "assistant";
  content: string;
  created_at?: string;
  provider?: string;
  model?: string;
  reasoning?: string;
  tool_calls?: ToolTraceItem[];
  workflow_id?: string;
  latency_ms?: number;
  mentions?: string[];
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

const DEFAULT_MENTIONS = [
  { tag: "@workspace", label: "Active project workspace context", kind: "context" },
  { tag: "@git", label: "Git status, diff, and branch state", kind: "context" },
  { tag: "@terminal", label: "Active terminal output & errors", kind: "context" },
  { tag: "@architect", label: "System Architecture & ADRs", kind: "role" },
  { tag: "@backend", label: "Backend API & Orchestrator", kind: "role" },
  { tag: "@frontend", label: "Console & Desktop UX", kind: "role" },
  { tag: "@challenger", label: "Independent QA Challenger", kind: "role" },
  { tag: "@auditor", label: "Security & Hygiene Auditor", kind: "role" },
];

const FALLBACK_PROVIDERS: ProviderCatalogEntry[] = [
  {
    id: "nvidia",
    label: "NVIDIA Nemotron",
    configured: false,
    credential_count: 0,
    default_model: "nvidia/nemotron-3.5-super-vl-120b-a12b",
    models: ["nvidia/nemotron-3.5-super-vl-120b-a12b", "nvidia/llama-3.3-nemotron-super-49b-v1"],
  },
  {
    id: "google",
    label: "Google Gemini",
    configured: false,
    credential_count: 0,
    default_model: "gemini-2.5-flash",
    models: ["gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.5-flash-lite"],
  },
  {
    id: "kiro",
    label: "Kiro (Claude)",
    configured: false,
    credential_count: 0,
    default_model: "claude-3-7-sonnet-latest",
    models: ["claude-3-7-sonnet-latest", "claude-sonnet-4-20250514", "claude-3-5-haiku-latest"],
  },
  {
    id: "github_copilot",
    label: "GitHub Copilot",
    configured: false,
    credential_count: 0,
    default_model: "gpt-4.1",
    models: ["gpt-4.1", "gpt-4o", "o3-mini"],
  },
  {
    id: "ollama",
    label: "Ollama (Local)",
    configured: true,
    credential_count: 0,
    default_model: "qwen2.5:7b",
    models: ["qwen2.5:7b", "qwen2.5-coder:7b"],
  },
];

export function ChatPanel({
  projectId,
  className,
  externalDraft,
  onDraftConsumed,
  onAssistantReply,
  headerSlot,
  footerSlot,
}: ChatPanelProps) {
  const { selectedAiProvider, selectedAiModel, localWorkspaceRoot, tabs } = useWorkbenchStore();
  const [messages, setMessages] = useState<ChatMessageProps[]>([]);
  const [inputValue, setInputValue] = useState("");
  const [busy, setBusy] = useState(false);
  const [roster, setRoster] = useState<AgentRosterEntry[]>([]);
  const [providers, setProviders] = useState<ProviderCatalogEntry[]>(FALLBACK_PROVIDERS);
  const [workflows, setWorkflows] = useState<WorkflowOption[]>([]);
  const [aiSettings, setAiSettings] = useState<AdvancedAiSettings>(DEFAULT_AI_SETTINGS);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [workflowsOpen, setWorkflowsOpen] = useState(false);
  const [rosterOpen, setRosterOpen] = useState(false);
  const [wfTitle, setWfTitle] = useState("");
  const [wfPrompt, setWfPrompt] = useState("");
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

  useEffect(() => {
    if (!selectedAiProvider) return;
    setAiSettings((prev) => {
      const nextModel = selectedAiModel || prev.model;
      if (prev.provider === selectedAiProvider && prev.model === nextModel) return prev;
      return { ...prev, provider: selectedAiProvider, model: nextModel };
    });
  }, [selectedAiProvider, selectedAiModel]);

  const loadMetadata = useCallback(async () => {
    const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
    try {
      const [provRes, wfRes] = await Promise.all([
        api.get<{ providers?: ProviderCatalogEntry[]; active_model?: string }>(`/api/orchestrator/providers${qs}`),
        api.get<WorkflowOption[]>(`/api/orchestrator/workflows${qs}`),
      ]);
      if (Array.isArray(provRes?.providers) && provRes.providers.length > 0) {
        setProviders(provRes.providers);
        const ready = provRes.providers.find((p) => p.configured) || provRes.providers[0];
        if (ready && !provRes.providers.some((p) => p.id === aiSettings.provider && p.configured)) {
          const nextModel = ready.default_model || aiSettings.model;
          setAiSettings((prev) => ({
            ...prev,
            provider: ready.id,
            model: nextModel,
          }));
          setAiModelSelection(ready.id, nextModel);
        }
      }
      if (Array.isArray(wfRes)) setWorkflows(wfRes);
    } catch {
      // Keep default catalog when server hasn't exposed providers/workflows yet.
    }
  }, [projectId]);

  const loadHistory = useCallback(async () => {
    const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
    try {
      const rows = await api.get<PersistedChatRow[]>(`/api/orchestrator/chat${qs}`);
      if (Array.isArray(rows)) {
        setMessages(
          rows.map((r) => ({
            id: String(r.id),
            role: r.role === "user" ? "user" : "assistant",
            text: r.content,
            timestamp: r.created_at,
            status: "delivered",
            agentName: r.role === "assistant" ? "AIDE Orchestrator" : undefined,
            provider: r.provider,
            model: r.model,
            reasoning: r.reasoning,
            toolCalls: r.tool_calls,
            workflowId: r.workflow_id,
            latencyMs: r.latency_ms,
            mentions: r.mentions,
          })),
        );
      }
    } catch {
      // Preserve live unsynced messages on transient fetch error.
    }
  }, [projectId]);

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
    void loadMetadata();
    void loadHistory();
    void loadRoster();
  }, [loadMetadata, loadHistory, loadRoster]);

  const mentionSuggestions = useMemo(() => {
    const fileItems = tabs
      .filter((t) => t.kind === "file" && t.path)
      .map((t) => ({
        tag: `@${t.path}`,
        label: `Open file: ${t.title}`,
        kind: "file",
      }));
    const agentItems = roster.map((a) => ({
      tag: `@${a.id}`,
      label: `${a.display_name} (${a.state || "idle"})`,
      kind: "agent",
    }));
    return [...fileItems, ...DEFAULT_MENTIONS, ...agentItems];
  }, [roster, tabs]);

  const openFileFromChat = async (filePath: string) => {
    const name = filePath.split(/[\\/]/).pop() || filePath;
    if (localWorkspaceRoot) {
      try {
        const localFile = await workspaceReadFile(localWorkspaceRoot, filePath);
        openFileTab(filePath, name, localFile.content, false, "local");
        return;
      } catch {
        // Fall through to backend API workspace when local file isn't found.
      }
    }
    if (!projectId) {
      openFileTab(filePath, name, "", false, "chat");
      return;
    }
    try {
      const res = await api.get<{ content?: string }>(
        `/api/projects/${encodeURIComponent(projectId)}/files/content?path=${encodeURIComponent(filePath)}`,
      );
      openFileTab(filePath, name, res?.content ?? "", false, "api");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : `Could not open ${filePath}`, "bad");
    }
  };

  const sendMessage = async (
    text: string,
    files: File[],
    meta?: { workflowId?: string; mentions?: string[] },
  ) => {
    setBusy(true);
    const userMsg: ChatMessageProps = {
      id: `u-${Date.now()}`,
      role: "user",
      text,
      timestamp: new Date().toISOString(),
      status: "delivered",
      mentions: meta?.mentions,
    };
    setMessages((prev) => [...prev, userMsg]);
    setInputValue("");
    try {
      const res = await api.post<{
        reply?: string;
        message?: string;
        provider?: string;
        model?: string;
        reasoning?: string;
        tool_calls?: ToolTraceItem[];
        workflow_triggered?: string;
        latency_ms?: number;
      }>("/api/orchestrator/chat", {
        project_id: projectId || null,
        message: text,
        provider: aiSettings.provider,
        model: aiSettings.model,
        mode: aiSettings.mode,
        reasoning_effort: aiSettings.reasoningEffort,
        temperature: aiSettings.temperature,
        max_tokens: aiSettings.maxTokens,
        workflow_id: meta?.workflowId,
        mentions: meta?.mentions ?? [],
        attachments: files.map((f) => ({ name: f.name, type: f.type, size: f.size })),
        ai_settings: {
          auto_fallback: aiSettings.autoFallback,
          auto_dispatch: aiSettings.autoDispatch,
          auto_verify: aiSettings.autoVerify,
          quarantine_reads: aiSettings.quarantineReads,
        },
      });
      const replyText = res.reply || res.message || "Acknowledged.";
      const assistantMsg: ChatMessageProps = {
        id: `a-${Date.now()}`,
        role: "assistant",
        text: replyText,
        timestamp: new Date().toISOString(),
        status: "delivered",
        agentName: "AIDE Orchestrator",
        provider: res.provider || aiSettings.provider,
        model: res.model || aiSettings.model,
        reasoning: aiSettings.showReasoning ? res.reasoning : "",
        toolCalls: res.tool_calls,
        workflowId: res.workflow_triggered || meta?.workflowId,
        latencyMs: res.latency_ms,
      };
      setMessages((prev) => [...prev, assistantMsg]);
      if (res.model) {
        setWorkbenchState({ statusMeta: { ...getWorkbenchState().statusMeta, activeModel: res.model } });
      }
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

  const createWorkflow = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!wfTitle.trim() || !wfPrompt.trim()) return;
    try {
      await api.post("/api/orchestrator/workflows", {
        project_id: projectId || null,
        name: wfTitle.trim(),
        prompt_template: wfPrompt.trim(),
        mode: aiSettings.mode,
      });
      setWfTitle("");
      setWfPrompt("");
      await loadMetadata();
      pushToast("Saved custom workflow", "good");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to save workflow", "bad");
    }
  };

  const startNewChat = () => {
    setMessages([]);
    setInputValue("");
    setWorkflowsOpen(false);
    setSettingsOpen(false);
  };

  return (
    <section className={`chat-panel ${className || ""}`}>
      <div className="chat-panel-header">
        <div className="chat-panel-title">
          <Bot size={15} />
          <span>AIDE Orchestrator</span>
        </div>
        <div className="chat-panel-controls">
          {headerSlot}
          <button type="button" className="btn ghost small" title="New conversation" aria-label="New conversation" onClick={startNewChat}>
            <Plus size={13} />
          </button>
          <button
            type="button"
            className="btn ghost small"
            title="Reload persisted history"
            aria-label="Reload chat history"
            onClick={() => void loadHistory()}
          >
            <History size={13} />
          </button>
          <button
            type="button"
            className={`btn ghost small ${workflowsOpen ? "active-toggle" : ""}`}
            title="Workflows"
            aria-label="Toggle Workflows"
            onClick={() => {
              setWorkflowsOpen((v) => !v);
              setSettingsOpen(false);
            }}
          >
            <Workflow size={13} />
          </button>
          <button
            type="button"
            className={`btn ghost small ${rosterOpen ? "active-toggle" : ""}`}
            title="Swarm Roster"
            aria-label="Toggle Swarm Roster"
            onClick={() => setRosterOpen((v) => !v)}
          >
            <Users size={13} />
            <span>{roster.length}</span>
          </button>
          <button
            type="button"
            className={`btn ghost small ${settingsOpen ? "active-toggle" : ""}`}
            title="Advanced AI Settings"
            aria-label="Open Advanced AI Settings"
            onClick={() => {
              setSettingsOpen((v) => !v);
              setWorkflowsOpen(false);
            }}
          >
            <SlidersHorizontal size={13} />
          </button>
        </div>
      </div>

      {settingsOpen ? (
        <AiSettingsPopover
          settings={aiSettings}
          providers={providers}
          onChange={(patch) => {
            setAiSettings((prev) => {
              const next = { ...prev, ...patch };
              setAiModelSelection(next.provider, next.model);
              return next;
            });
          }}
          onClose={() => setSettingsOpen(false)}
        />
      ) : null}

      {workflowsOpen ? (
        <div className="chat-workflows-drawer" aria-label="Agent Workflows">
          <div className="ai-settings-head">
            <strong>Slash Workflows ({workflows.length})</strong>
            <button type="button" className="btn ghost small" onClick={() => setWorkflowsOpen(false)}>
              <X size={13} />
            </button>
          </div>
          <div className="chat-wf-list">
            {workflows.map((wf) => (
              <button
                key={wf.id}
                type="button"
                className="chat-wf-card"
                onClick={() => {
                  setWorkflowsOpen(false);
                  void sendMessage(`${wf.slash_command} Execute on current project`, [], { workflowId: wf.id });
                }}
              >
                <div className="row gap-xs">
                  <Badge tone="info">{wf.slash_command}</Badge>
                  <strong>{wf.name}</strong>
                </div>
                <span className="muted small">{wf.description}</span>
              </button>
            ))}
          </div>
          <form className="chat-wf-create" onSubmit={(e) => void createWorkflow(e)}>
            <input
              type="text"
              value={wfTitle}
              onChange={(e) => setWfTitle(e.target.value)}
              placeholder="New workflow title..."
              aria-label="New workflow title"
            />
            <textarea
              rows={2}
              value={wfPrompt}
              onChange={(e) => setWfPrompt(e.target.value)}
              placeholder="Prompt playbook with {input}..."
              aria-label="New workflow prompt"
            />
            <button type="submit" className="btn primary small">
              Save Workflow
            </button>
          </form>
        </div>
      ) : null}

      {rosterOpen ? (
        <div className="chat-panel-roster">
          <div className="chat-roster-head">
            <Users size={13} />
            <span>Swarm Roster ({roster.length})</span>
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
      ) : null}

      <div className="chat-panel-body">
        <div className="chat-log">
          {messages.length === 0 ? (
            <div className="chat-empty-starters">
              <EmptyState
                title="AIDE Multi-Model Chat"
                how="Use @ to target agents/roles or / to run structured workflows across Gemini, Kiro, Copilot, and Nemotron."
              />
              <div className="chat-starter-grid">
                {workflows.slice(0, 4).map((wf) => (
                  <button
                    key={wf.id}
                    type="button"
                    className="chat-starter-chip"
                    onClick={() => setInputValue(`${wf.slash_command} `)}
                  >
                    <span className="mono">{wf.slash_command}</span>
                    <span>{wf.name}</span>
                  </button>
                ))}
              </div>
            </div>
          ) : (
            messages.map((m) => (
              <ChatMessage
                key={m.id}
                {...m}
                onCopy={(t) => void navigator.clipboard?.writeText(t)}
                onOpenFile={(path) => void openFileFromChat(path)}
              />
            ))
          )}
          {busy ? (
            <div className="chat-msg typing">
              <span className="chat-msg-who">Thinking via {aiSettings.provider} ({aiSettings.reasoningEffort})...</span>
              <Clock size={14} className="pulse" />
            </div>
          ) : null}
          <div ref={messagesEndRef} />
        </div>
      </div>

      {footerSlot}

      <div className="chat-panel-input">
        <ChatInput
          value={inputValue}
          onChange={setInputValue}
          onSubmit={sendMessage}
          busy={busy}
          providers={providers}
          provider={aiSettings.provider}
          model={aiSettings.model}
          mode={aiSettings.mode}
          reasoningEffort={aiSettings.reasoningEffort}
          workflows={workflows}
          mentionSuggestions={mentionSuggestions}
          onProviderChange={(prov, mod) => {
            const nextModel = mod || providers.find((p) => p.id === prov)?.default_model || aiSettings.model;
            setAiSettings((prev) => ({ ...prev, provider: prov, model: nextModel }));
            setAiModelSelection(prov, nextModel);
          }}
          onModeChange={(nextMode) => setAiSettings((prev) => ({ ...prev, mode: nextMode }))}
          onReasoningChange={(effort) => setAiSettings((prev) => ({ ...prev, reasoningEffort: effort }))}
          onOpenSettings={() => setSettingsOpen((v) => !v)}
          onSelectWorkflow={(wf) => {
            if (wf.mode === "plan" || wf.mode === "swarm" || wf.mode === "spec" || wf.mode === "ask" || wf.mode === "agent") {
              setAiSettings((prev) => ({ ...prev, mode: wf.mode as AdvancedAiSettings["mode"] }));
            }
          }}
        />
      </div>
    </section>
  );
}

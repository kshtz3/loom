import { useMemo, useRef, useState } from "react";
import { ArrowUp, BrainCircuit, Clock, Image, Plus, Sparkles, Workflow, X } from "lucide-react";
import type { ChatMode, ProviderCatalogEntry, ReasoningEffort } from "./ai-settings-popover.tsx";

export interface WorkflowOption {
  id: string;
  name: string;
  slash_command: string;
  description: string;
  mode?: string;
}

export interface ChatInputProps {
  value: string;
  onChange: (v: string) => void;
  onSubmit: (text: string, files: File[], meta?: { workflowId?: string; mentions?: string[] }) => Promise<void>;
  busy: boolean;
  placeholder?: string;
  providers?: ProviderCatalogEntry[];
  provider?: string;
  model?: string;
  mode?: ChatMode;
  reasoningEffort?: ReasoningEffort;
  workflows?: WorkflowOption[];
  mentionSuggestions?: { tag: string; label: string; kind: string }[];
  onProviderChange?: (provider: string, model: string) => void;
  onModeChange?: (mode: ChatMode) => void;
  onReasoningChange?: (effort: ReasoningEffort) => void;
  onOpenSettings?: () => void;
  onSelectWorkflow?: (wf: WorkflowOption) => void;
}

export function ChatInput({
  value,
  onChange,
  onSubmit,
  busy,
  placeholder = "Ask anything, @ to mention, / for workflows & actions",
  providers = [],
  provider = "nvidia",
  model = "",
  mode = "agent",
  reasoningEffort = "high",
  workflows = [],
  mentionSuggestions = [],
  onProviderChange,
  onModeChange,
  onReasoningChange,
  onOpenSettings,
  onSelectWorkflow,
}: ChatInputProps) {
  const [files, setFiles] = useState<File[]>([]);
  const [selectedWorkflowId, setSelectedWorkflowId] = useState<string>("");
  const [pickedMentions, setPickedMentions] = useState<string[]>([]);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const slashMatch = useMemo(() => {
    const trimmed = value.trimStart();
    if (!trimmed.startsWith("/")) return null;
    const token = trimmed.split(/\s+/)[0].toLowerCase();
    if (trimmed.includes(" ")) return null;
    return token;
  }, [value]);

  const atMatch = useMemo(() => {
    const match = value.match(/(?:^|\s)@([A-Za-z0-9_.:/-]*)$/);
    return match ? match[1].toLowerCase() : null;
  }, [value]);

  const filteredWorkflows = useMemo(() => {
    if (slashMatch === null) return [];
    const q = slashMatch.slice(1);
    return workflows.filter(
      (wf) =>
        wf.slash_command.toLowerCase().includes(q) ||
        wf.id.toLowerCase().includes(q) ||
        wf.name.toLowerCase().includes(q),
    );
  }, [slashMatch, workflows]);

  const filteredMentions = useMemo(() => {
    if (atMatch === null) return [];
    return mentionSuggestions
      .filter((item) => item.tag.toLowerCase().includes(atMatch) || item.label.toLowerCase().includes(atMatch))
      .slice(0, 8);
  }, [atMatch, mentionSuggestions]);

  const activeProvider = providers.find((p) => p.id === provider);
  const modelOptions = activeProvider?.models ?? (model ? [model] : []);

  const handlePaste = (e: React.ClipboardEvent) => {
    const items = Array.from(e.clipboardData?.items ?? []);
    const imgs = items
      .filter((item) => item.type.startsWith("image/"))
      .map((item) => item.getAsFile())
      .filter((f): f is File => f !== null);
    if (imgs.length > 0) {
      e.preventDefault();
      setFiles((prev) => [...prev, ...imgs]);
    }
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    const dropped = Array.from(e.dataTransfer?.files ?? []).filter((f) => f.type.startsWith("image/"));
    if (dropped.length > 0) setFiles((prev) => [...prev, ...dropped]);
  };

  const submitNow = async () => {
    if (busy || (!value.trim() && files.length === 0)) return;
    await onSubmit(value.trim(), files, {
      workflowId: selectedWorkflowId || undefined,
      mentions: pickedMentions,
    });
    setFiles([]);
    setSelectedWorkflowId("");
    setPickedMentions([]);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    await submitNow();
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void submitNow();
    }
  };

  const applySlash = (wf: WorkflowOption) => {
    setSelectedWorkflowId(wf.id);
    onChange(`${wf.slash_command} `);
    onSelectWorkflow?.(wf);
  };

  const applyMention = (tag: string) => {
    const next = value.replace(/(^|\s)@[A-Za-z0-9_.:/-]*$/, `$1${tag} `);
    onChange(next);
    setPickedMentions((prev) => (prev.includes(tag) ? prev : [...prev, tag]));
  };

  return (
    <form
      className="chat-form"
      onSubmit={handleSubmit}
      onPaste={handlePaste}
      onDrop={handleDrop}
      onDragOver={(e) => e.preventDefault()}
    >
      {filteredWorkflows.length > 0 ? (
        <div className="chat-autocomplete-pop" role="listbox" aria-label="Slash workflows">
          {filteredWorkflows.slice(0, 6).map((wf) => (
            <button
              key={wf.id}
              type="button"
              className="chat-autocomplete-item"
              onClick={() => applySlash(wf)}
            >
              <Workflow size={12} aria-hidden="true" />
              <span className="mono">{wf.slash_command}</span>
              <span className="chat-ac-desc">{wf.name}</span>
            </button>
          ))}
        </div>
      ) : null}

      {filteredMentions.length > 0 ? (
        <div className="chat-autocomplete-pop" role="listbox" aria-label="Context mentions">
          {filteredMentions.map((item) => (
            <button
              key={item.tag}
              type="button"
              className="chat-autocomplete-item"
              onClick={() => applyMention(item.tag)}
            >
              <span className="mono">{item.tag}</span>
              <span className="chat-ac-desc">{item.label}</span>
              <span className="muted small">{item.kind}</span>
            </button>
          ))}
        </div>
      ) : null}

      <div className="chat-composer-card">
        {files.length > 0 ? (
          <div className="chat-attached-files">
            {files.map((f, i) => (
              <div key={`${f.name}-${i}`} className="chat-attached-file">
                <Image size={12} />
                <span className="chat-attached-name">{f.name}</span>
                <button
                  type="button"
                  className="btn ghost small"
                  onClick={() => setFiles((prev) => prev.filter((_, idx) => idx !== i))}
                  aria-label="Remove attachment"
                >
                  <X size={11} />
                </button>
              </div>
            ))}
          </div>
        ) : null}

        <textarea
          id="loom-chat-composer"
          name="prompt"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder={placeholder}
          disabled={busy}
          rows={2}
          className="chat-composer-textarea"
          aria-label="Chat input"
        />

        <div className="chat-composer-bar">
          <div className="chat-composer-left">
            <input
              id="loom-chat-attachments"
              name="attachments"
              aria-label="Attach images"
              ref={fileInputRef}
              type="file"
              accept="image/*"
              multiple
              className="wb-hidden-input"
              onChange={(e) => {
                const chosen = Array.from(e.target.files || []);
                if (chosen.length > 0) setFiles((prev) => [...prev, ...chosen]);
              }}
            />
            <button
              type="button"
              className="chat-tool-icon-btn"
              aria-label="Attach image"
              title="Attach image or paste screenshot"
              onClick={() => fileInputRef.current?.click()}
            >
              <Plus size={14} />
            </button>

            <select
              className="chat-inline-select"
              aria-label="Select AI Provider"
              value={provider}
              onChange={(e) => {
                const picked = providers.find((p) => p.id === e.target.value);
                onProviderChange?.(e.target.value, picked?.default_model || "");
              }}
            >
              {(providers.length > 0
                ? providers
                : [
                    { id: "nvidia", label: "NVIDIA Nemotron", configured: true, credential_count: 1, default_model: "nvidia/nemotron-3.5-super-vl-120b-a12b", models: [] },
                    { id: "google", label: "Google Gemini", configured: false, credential_count: 0, default_model: "gemini-2.5-flash", models: [] },
                    { id: "kiro", label: "Kiro (Claude)", configured: false, credential_count: 0, default_model: "claude-3-7-sonnet-latest", models: [] },
                    { id: "github_copilot", label: "GitHub Copilot", configured: false, credential_count: 0, default_model: "gpt-4.1", models: [] },
                  ]
              ).map((p) => (
                <option key={p.id} value={p.id}>
                  {p.label}{p.configured ? "" : " (Key)"}
                </option>
              ))}
            </select>

            {modelOptions.length > 0 ? (
              <select
                className="chat-inline-select chat-model-select"
                aria-label="Select Model"
                value={model}
                onChange={(e) => onProviderChange?.(provider, e.target.value)}
              >
                {modelOptions.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>
            ) : null}

            <select
              className="chat-inline-select"
              aria-label="Select Agent Mode"
              value={mode}
              onChange={(e) => onModeChange?.(e.target.value as ChatMode)}
            >
              <option value="agent">Agent</option>
              <option value="plan">Plan</option>
              <option value="swarm">Swarm</option>
              <option value="spec">Spec (Kiro)</option>
              <option value="ask">Ask</option>
            </select>

            <button
              type="button"
              className="chat-reasoning-pill"
              title="Cycle reasoning effort (Low / Medium / High / XHigh) or open AI Settings"
              onClick={() => {
                const order: ReasoningEffort[] = ["low", "medium", "high", "xhigh"];
                const next = order[(order.indexOf(reasoningEffort) + 1) % order.length];
                onReasoningChange?.(next);
              }}
            >
              <BrainCircuit size={12} aria-hidden="true" />
              <span>{reasoningEffort}</span>
            </button>

            {onOpenSettings ? (
              <button
                type="button"
                className="chat-tool-icon-btn"
                aria-label="Advanced AI Settings"
                title="Advanced AI & Provider Settings"
                onClick={onOpenSettings}
              >
                <Sparkles size={13} />
              </button>
            ) : null}
          </div>

          <button
            type="submit"
            className="chat-send-circle"
            aria-label={busy ? "Sending" : "Send prompt"}
            disabled={busy || (!value.trim() && files.length === 0)}
          >
            {busy ? <Clock size={14} className="pulse" /> : <ArrowUp size={15} />}
          </button>
        </div>
      </div>
    </form>
  );
}

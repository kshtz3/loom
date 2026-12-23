import { useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Code2,
  Copy,
  FileCode2,
  Terminal,
  ThumbsDown,
  ThumbsUp,
  Wrench,
} from "lucide-react";

export interface ToolTraceItem {
  name: string;
  detail?: string;
  status?: string;
}

export interface ChatMessageProps {
  id: string;
  role: "user" | "assistant" | "system" | "error" | "tool";
  text: string;
  status?: "sending" | "delivered" | "error";
  timestamp?: string;
  agentName?: string;
  agentRole?: string;
  provider?: string;
  model?: string;
  reasoning?: string;
  toolCalls?: ToolTraceItem[];
  workflowId?: string;
  latencyMs?: number;
  toolName?: string;
  mentions?: string[];
  onCopy?: (text: string) => void;
  onOpenFile?: (path: string) => void;
}

const CODE_BLOCK = /```([\w+-]+)?\n([\s\S]*?)```/g;
const INLINE_TOKEN = /(`[^`\n]+`|\b(?:[A-Za-z0-9_.-]+\/)+[A-Za-z0-9_.-]+\.[A-Za-z0-9]{1,8}\b)/g;

function renderInlineText(text: string, onOpenFile?: (path: string) => void): React.ReactNode {
  const tokens: React.ReactNode[] = [];
  let last = 0;
  let match: RegExpExecArray | null;
  INLINE_TOKEN.lastIndex = 0;
  while ((match = INLINE_TOKEN.exec(text)) !== null) {
    if (match.index > last) {
      tokens.push(text.slice(last, match.index));
    }
    const raw = match[0];
    if (raw.startsWith("`") && raw.endsWith("`")) {
      const inner = raw.slice(1, -1);
      const looksLikePath = inner.includes("/") && /\.[A-Za-z0-9]{1,8}$/.test(inner);
      if (looksLikePath && onOpenFile) {
        tokens.push(
          <button
            key={match.index}
            type="button"
            className="chat-file-chip"
            title={`Open ${inner} in editor`}
            onClick={() => onOpenFile(inner)}
          >
            <FileCode2 size={11} aria-hidden="true" />
            <span>{inner}</span>
          </button>,
        );
      } else {
        tokens.push(
          <code key={match.index} className="chat-inline-code">
            {inner}
          </code>,
        );
      }
    } else if (onOpenFile) {
      tokens.push(
        <button
          key={match.index}
          type="button"
          className="chat-file-chip"
          title={`Open ${raw} in editor`}
          onClick={() => onOpenFile(raw)}
        >
          <FileCode2 size={11} aria-hidden="true" />
          <span>{raw}</span>
        </button>,
      );
    } else {
      tokens.push(raw);
    }
    last = match.index + raw.length;
  }
  if (last < text.length) tokens.push(text.slice(last));
  return tokens;
}

function renderTextSegments(text: string, onOpenFile?: (path: string) => void): React.ReactNode {
  const parts: Array<{ type: "text" | "code"; content: string; lang?: string }> = [];
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  CODE_BLOCK.lastIndex = 0;
  while ((match = CODE_BLOCK.exec(text)) !== null) {
    if (match.index > lastIndex) parts.push({ type: "text", content: text.slice(lastIndex, match.index) });
    parts.push({ type: "code", content: match[2], lang: match[1] });
    lastIndex = match.index + match[0].length;
  }
  if (lastIndex < text.length) parts.push({ type: "text", content: text.slice(lastIndex) });
  return parts.map((part, i) => {
    if (part.type === "code") {
      return (
        <pre key={i} className="chat-code">
          <div className="chat-code-head">
            <span className="muted small mono">{part.lang || "text"}</span>
            <button
              className="btn ghost small"
              type="button"
              onClick={() => void navigator.clipboard?.writeText(part.content)}
              title="Copy code"
            >
              <Copy size={12} />
            </button>
          </div>
          <code className={`lang-${part.lang || "text"}`}>{part.content}</code>
        </pre>
      );
    }
    return (
      <span key={i} className="chat-text-segment">
        {renderInlineText(part.content, onOpenFile)}
      </span>
    );
  });
}

function formatDuration(latencyMs?: number): string {
  if (!latencyMs || latencyMs <= 0) return "";
  return latencyMs >= 1000 ? `Worked for ${Math.round(latencyMs / 100) / 10}s` : `Worked for ${latencyMs}ms`;
}

export function ChatMessage({
  role,
  text,
  status,
  timestamp,
  agentName,
  provider,
  model,
  reasoning,
  toolCalls,
  workflowId,
  latencyMs,
  toolName,
  mentions,
  onCopy,
  onOpenFile,
}: ChatMessageProps) {
  const [copied, setCopied] = useState(false);
  const [traceOpen, setTraceOpen] = useState(false);
  const [feedback, setFeedback] = useState<"up" | "down" | null>(null);
  const isUser = role === "user";
  const isTool = role === "tool";
  const hasTrace = Boolean((reasoning && reasoning.trim()) || (toolCalls && toolCalls.length > 0));
  const durationLabel = formatDuration(latencyMs);

  const statusIcon =
    status === "sending" ? (
      <Clock size={12} className="pulse" />
    ) : status === "error" ? (
      <AlertCircle size={12} className="status-error" />
    ) : (
      <CheckCircle2 size={12} className="status-good" />
    );

  const roleIcon = isTool ? <Terminal size={13} /> : role === "system" ? <Code2 size={13} /> : null;
  const handleCopy = () => {
    onCopy?.(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  if (isUser) {
    return (
      <div className="chat-msg user chat-msg-user">
        <div className="chat-user-bubble">
          {mentions && mentions.length > 0 ? (
            <div className="chat-mention-row">
              {mentions.map((m) => (
                <span key={m} className="chat-mention-tag">
                  {m}
                </span>
              ))}
            </div>
          ) : null}
          <div className="chat-msg-body">{renderTextSegments(text, onOpenFile)}</div>
        </div>
      </div>
    );
  }

  return (
    <div className={`chat-msg ${role} chat-msg-assistant`}>
      <div className="chat-msg-header">
        {roleIcon && <span className="chat-msg-icon">{roleIcon}</span>}
        <span className="chat-msg-who">
          {agentName || (role === "tool" ? toolName || "Tool" : "AIDE Orchestrator")}
        </span>
        {model || provider ? (
          <span className="chat-model-badge">{[provider, model].filter(Boolean).join(" · ")}</span>
        ) : null}
        {workflowId ? <span className="chat-workflow-badge">{workflowId}</span> : null}
        {statusIcon}
        {timestamp ? <span className="chat-msg-time">{timestamp.slice(11, 19)}</span> : null}
      </div>

      {hasTrace || durationLabel ? (
        <div className="chat-trace-block">
          <button
            type="button"
            className="chat-trace-toggle"
            aria-expanded={traceOpen}
            onClick={() => setTraceOpen((v) => !v)}
          >
            <span>{durationLabel || "Reasoning & tool calls"}</span>
            {toolCalls && toolCalls.length > 0 ? (
              <span className="chat-trace-count">{toolCalls.length} step(s)</span>
            ) : null}
            {traceOpen ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
          </button>
          {traceOpen ? (
            <div className="chat-trace-body">
              {reasoning ? <pre className="chat-thought-pre">{reasoning}</pre> : null}
              {toolCalls && toolCalls.length > 0 ? (
                <div className="chat-tool-trace-list">
                  {toolCalls.map((tc, idx) => (
                    <div key={`${tc.name}-${idx}`} className="chat-tool-trace-item">
                      <Wrench size={11} aria-hidden="true" />
                      <strong>{tc.name}</strong>
                      {tc.detail ? <span className="muted small">{tc.detail}</span> : null}
                    </div>
                  ))}
                </div>
              ) : null}
            </div>
          ) : null}
        </div>
      ) : null}

      <div className="chat-msg-body">{renderTextSegments(text, onOpenFile)}</div>

      <div className="chat-msg-actions">
        <button className="btn ghost small" type="button" onClick={handleCopy} title={copied ? "Copied" : "Copy"}>
          {copied ? <CheckCircle2 size={12} className="status-good" /> : <Copy size={12} />}
        </button>
        <button
          className={`btn ghost small ${feedback === "up" ? "active-toggle" : ""}`}
          type="button"
          aria-label="Helpful"
          onClick={() => setFeedback("up")}
        >
          <ThumbsUp size={12} />
        </button>
        <button
          className={`btn ghost small ${feedback === "down" ? "active-toggle" : ""}`}
          type="button"
          aria-label="Not helpful"
          onClick={() => setFeedback("down")}
        >
          <ThumbsDown size={12} />
        </button>
      </div>
    </div>
  );
}

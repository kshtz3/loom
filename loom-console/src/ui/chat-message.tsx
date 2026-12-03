import { useState } from "react";
import { Copy, Terminal, Code2, AlertCircle, CheckCircle2, Clock } from "lucide-react";

export interface ChatMessageProps {
  id: string;
  role: "user" | "assistant" | "system" | "error" | "tool";
  text: string;
  status?: "sending" | "delivered" | "error";
  timestamp?: string;
  agentName?: string;
  agentRole?: string;
  toolName?: string;
  onCopy?: (text: string) => void;
}

const CODE_BLOCK = /```(\w+)?\n([\s\S]*?)```/g;

function renderTextSegments(text: string): React.ReactNode {
  const parts: Array<{ type: "text" | "code"; content: string; lang?: string }> = [];
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  while ((match = CODE_BLOCK.exec(text))) {
    if (match.index > lastIndex) parts.push({ type: "text", content: text.slice(lastIndex, match.index) });
    parts.push({ type: "code", content: match[2], lang: match[1] });
    lastIndex = match.index + match[0].length;
  }
  if (lastIndex < text.length) parts.push({ type: "text", content: text.slice(lastIndex) });
  return parts.map((part, i) => {
    if (part.type === "code") {
      return (
        <pre key={i} className="chat-code">
          <code className={`lang-${part.lang || "text"}`}>{part.content}</code>
          <button className="btn copy-btn small" type="button" onClick={() => void navigator.clipboard.writeText(part.content)} title="Copy code">
            <Copy size={12} />
          </button>
        </pre>
      );
    }
    return <span key={i} className="chat-text-segment">{part.content}</span>;
  });
}

export function ChatMessage({ role, text, status, timestamp, agentName, agentRole, toolName, onCopy }: ChatMessageProps) {
  const [copied, setCopied] = useState(false);
  const isUser = role === "user";
  const isTool = role === "tool";
  const statusIcon = status === "sending" ? <Clock size={12} className="pulse" /> : status === "error" ? <AlertCircle size={12} className="status-error" /> : <CheckCircle2 size={12} className="status-good" />;
  const roleIcon = isTool ? <Terminal size={14} /> : role === "system" ? <Code2 size={14} /> : null;
  const handleCopy = () => { if (onCopy) onCopy(text); setCopied(true); setTimeout(() => setCopied(false), 1500); };
  return (
    <div className={`chat-msg ${role} ${isUser ? "chat-msg-user" : "chat-msg-assistant"}`}>
      {!isUser && (
        <div className="chat-msg-header">
          {roleIcon && <span className="chat-msg-icon">{roleIcon}</span>}
          <span className="chat-msg-who">{agentName || (role === "tool" ? (toolName || "Tool") : "Orchestrator")}{agentRole ? <span className="chat-msg-role">· {agentRole}</span> : null}</span>
          {statusIcon}
          {timestamp ? <span className="chat-msg-time">{timestamp}</span> : null}
        </div>
      )}
      <div className="chat-msg-body">{renderTextSegments(text)}</div>
      {!isUser && (
        <div className="chat-msg-actions">
          <button className="btn ghost small" type="button" onClick={handleCopy} title={copied ? "Copied!" : "Copy"}>
            {copied ? <CheckCircle2 size={12} className="status-good" /> : <Copy size={12} />}
          </button>
        </div>
      )}
    </div>
  );
}
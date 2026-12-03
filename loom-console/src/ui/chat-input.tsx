import { useState } from "react";
import { Image, Clock } from "lucide-react";
import { X } from "lucide-react";

export interface ChatInputProps {
  value: string;
  onChange: (v: string) => void;
  onSubmit: (text: string, files: File[]) => Promise<void>;
  busy: boolean;
  placeholder?: string;
}

function SendIcon({ size }: { size: number }) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <line x1="22" y1="2" x2="11" y2="13" />
      <polygon points="22 2 15 22 11 13 2 9 22 2" />
    </svg>
  );
}

export function ChatInput({ value, onChange, onSubmit, busy, placeholder = "Type a message…" }: ChatInputProps) {
  const [files, setFiles] = useState<File[]>([]);
  const [pastePending, setPastePending] = useState(false);

  const handlePaste = async (e: React.ClipboardEvent) => {
    const items = Array.from(e.clipboardData?.items ?? []);
    const imageItems = items.filter((item) => (item as DataTransferItem).type.startsWith("image/"));
    if (imageItems.length === 0) return;
    e.preventDefault();
    setPastePending(true);
    const newFiles: File[] = [];
    for (const item of imageItems) {
      const file = (item as DataTransferItem).getAsFile();
      if (file) newFiles.push(file);
    }
    setFiles((prev) => [...prev, ...newFiles]);
    setPastePending(false);
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    const newFiles = Array.from((e.dataTransfer?.files ?? []) as FileList).filter((f) => f.type.startsWith("image/"));
    setFiles((prev) => [...prev, ...newFiles]);
  };

  const handleDragOver = (e: React.DragEvent) => {
    e.preventDefault();
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!value.trim() && files.length === 0) return;
    await onSubmit(value.trim(), files);
    setFiles([]);
  };

  const removeFile = (index: number) => setFiles((prev) => prev.filter((_, i) => i !== index));

  return (
    <form className="chat-form" onSubmit={handleSubmit} onPaste={handlePaste} onDrop={handleDrop} onDragOver={handleDragOver}>
      <div className="chat-input-wrapper">
        {files.length > 0 && (
          <div className="chat-attached-files">
            {files.map((f, i) => (
              <div key={i} className="chat-attached-file">
                <Image size={12} />
                <span className="chat-attached-name">{f.name}</span>
                <button type="button" className="btn danger-outline small" onClick={() => removeFile(i)} aria-label="Remove">
                  <X size={12} />
                </button>
              </div>
            ))}
          </div>
        )}
        {pastePending && <span className="chat-paste-indicator">Pasting image…</span>}
        <textarea
          value={value}
          onChange={(e) => onChange(e.target.value)}
          placeholder={placeholder}
          disabled={busy}
          className="chat-input"
          aria-label="Chat input"
        />
        <button type="submit" className="btn primary small" disabled={busy && !files.length}>
          {busy ? <Clock size={13} className="pulse" /> : <SendIcon size={13} />}
          <span>{busy ? "Sending…" : "Send"}</span>
        </button>
      </div>
    </form>
  );
}
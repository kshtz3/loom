import Editor, { DiffEditor, loader } from "@monaco-editor/react";
import * as monaco from "monaco-editor";

let configured = false;

/** Configure Monaco Editor to use the locally bundled package (offline / Tauri CSP safe). */
export function ensureLocalMonacoConfigured(): typeof monaco {
  if (!configured) {
    loader.config({ monaco });
    configured = true;
  }
  return monaco;
}

ensureLocalMonacoConfigured();

const EXT_LANG: Record<string, string> = {
  ts: "typescript",
  tsx: "typescript",
  js: "javascript",
  jsx: "javascript",
  mjs: "javascript",
  cjs: "javascript",
  py: "python",
  rs: "rust",
  json: "json",
  md: "markdown",
  css: "css",
  html: "html",
  yml: "yaml",
  yaml: "yaml",
  sql: "sql",
  sh: "shell",
  toml: "ini",
  tsv: "plaintext",
  txt: "plaintext",
};

export function detectLanguage(path: string): string {
  const ext = path.split(".").pop()?.toLowerCase() || "";
  return EXT_LANG[ext] || "plaintext";
}

export interface MonacoCodePaneProps {
  path: string;
  value: string;
  readOnly?: boolean;
  height?: string;
  onChange?: (next: string) => void;
}

export function MonacoCodePane({
  path,
  value,
  readOnly = true,
  height = "460px",
  onChange,
}: MonacoCodePaneProps) {
  ensureLocalMonacoConfigured();
  return (
    <div className="monaco-wrap" data-monaco-local="true" aria-label={`Code editor for ${path || "untitled"}`}>
      <Editor
        width="100%"
        height={height}
        theme="vs-dark"
        path={path || "preview.txt"}
        language={detectLanguage(path)}
        value={value}
        onChange={(v) => {
          if (!readOnly && onChange && typeof v === "string") onChange(v);
        }}
        options={{
          readOnly,
          minimap: { enabled: false },
          fontSize: 13,
          scrollBeyondLastLine: false,
          automaticLayout: true,
        }}
      />
    </div>
  );
}

export interface MonacoDiffPaneProps {
  path: string;
  original: string;
  modified: string;
  height?: string;
  readOnly?: boolean;
}

export function MonacoDiffPane({
  path,
  original,
  modified,
  height = "460px",
  readOnly = true,
}: MonacoDiffPaneProps) {
  ensureLocalMonacoConfigured();
  return (
    <div className="monaco-wrap" data-monaco-diff="true" aria-label={`Diff editor for ${path || "untitled"}`}>
      <DiffEditor
        width="100%"
        height={height}
        theme="vs-dark"
        original={original}
        modified={modified}
        language={detectLanguage(path)}
        options={{
          readOnly,
          renderSideBySide: true,
          minimap: { enabled: false },
          fontSize: 13,
          scrollBeyondLastLine: false,
          automaticLayout: true,
        }}
      />
    </div>
  );
}

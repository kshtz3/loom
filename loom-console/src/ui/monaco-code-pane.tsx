import { useEffect, useRef } from "react";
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

interface MonacoEditorLike {
  onDidChangeCursorPosition?: (
    cb: (event: { position: { lineNumber: number; column: number } }) => void,
  ) => { dispose: () => void };
  addCommand?: (keybinding: number, handler: () => void) => unknown;
  revealLineInCenter?: (lineNumber: number) => void;
  setPosition?: (pos: { lineNumber: number; column: number }) => void;
  focus?: () => void;
}

export interface MonacoCodePaneProps {
  path: string;
  value: string;
  readOnly?: boolean;
  height?: string;
  language?: string;
  theme?: "vs-dark" | "vs";
  fontSize?: number;
  tabSize?: number;
  wordWrap?: boolean;
  minimap?: boolean;
  stickyScroll?: boolean;
  revealLine?: number;
  revealNonce?: number;
  onChange?: (next: string) => void;
  onCursorChange?: (line: number, col: number) => void;
  onSaveShortcut?: () => void;
}

export function MonacoCodePane({
  path,
  value,
  readOnly = true,
  height = "460px",
  language,
  theme = "vs-dark",
  fontSize = 13,
  tabSize = 2,
  wordWrap = false,
  minimap = false,
  stickyScroll = true,
  revealLine,
  revealNonce,
  onChange,
  onCursorChange,
  onSaveShortcut,
}: MonacoCodePaneProps) {
  ensureLocalMonacoConfigured();
  const editorRef = useRef<MonacoEditorLike | null>(null);
  const cursorSubRef = useRef<{ dispose: () => void } | null>(null);
  const saveRef = useRef(onSaveShortcut);
  const cursorCbRef = useRef(onCursorChange);
  saveRef.current = onSaveShortcut;
  cursorCbRef.current = onCursorChange;

  useEffect(() => {
    return () => {
      cursorSubRef.current?.dispose();
      cursorSubRef.current = null;
      editorRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (!revealLine || revealLine < 1 || !editorRef.current) return;
    editorRef.current.revealLineInCenter?.(revealLine);
    editorRef.current.setPosition?.({ lineNumber: revealLine, column: 1 });
    editorRef.current.focus?.();
  }, [revealLine, revealNonce]);

  const resolvedLang = language || detectLanguage(path);

  return (
    <div className="monaco-wrap" data-monaco-local="true" aria-label={`Code editor for ${path || "untitled"}`}>
      <Editor
        width="100%"
        height={height}
        theme={theme}
        path={path || "preview.txt"}
        language={resolvedLang}
        value={value}
        onMount={(editor) => {
          const inst = editor as unknown as MonacoEditorLike;
          editorRef.current = inst;
          cursorSubRef.current?.dispose();
          if (inst.onDidChangeCursorPosition) {
            cursorSubRef.current = inst.onDidChangeCursorPosition((ev) => {
              cursorCbRef.current?.(ev.position.lineNumber, ev.position.column);
            });
          }
          const keyMod = (monaco as unknown as { KeyMod?: { CtrlCmd?: number }; KeyCode?: { KeyS?: number } }).KeyMod;
          const keyCode = (monaco as unknown as { KeyCode?: { KeyS?: number } }).KeyCode;
          if (inst.addCommand && keyMod?.CtrlCmd && keyCode?.KeyS) {
            inst.addCommand(keyMod.CtrlCmd | keyCode.KeyS, () => {
              saveRef.current?.();
            });
          }
        }}
        onChange={(v) => {
          if (!readOnly && onChange && typeof v === "string") onChange(v);
        }}
        options={{
          readOnly,
          minimap: { enabled: minimap },
          stickyScroll: { enabled: stickyScroll },
          fontSize,
          tabSize,
          wordWrap: wordWrap ? "on" : "off",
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
  theme?: "vs-dark" | "vs";
}

export function MonacoDiffPane({
  path,
  original,
  modified,
  height = "460px",
  readOnly = true,
  theme = "vs-dark",
}: MonacoDiffPaneProps) {
  ensureLocalMonacoConfigured();
  return (
    <div className="monaco-wrap" data-monaco-diff="true" aria-label={`Diff editor for ${path || "untitled"}`}>
      <DiffEditor
        width="100%"
        height={height}
        theme={theme}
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

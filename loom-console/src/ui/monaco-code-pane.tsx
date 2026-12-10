import Editor from "@monaco-editor/react";

const EXT_LANG: Record<string, string> = {
  ts: "typescript",
  tsx: "typescript",
  js: "javascript",
  jsx: "javascript",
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
};

export function detectLanguage(path: string): string {
  const ext = path.split(".").pop()?.toLowerCase() || "";
  return EXT_LANG[ext] || "plaintext";
}

interface MonacoCodePaneProps {
  path: string;
  value: string;
  readOnly?: boolean;
  onChange?: (next: string) => void;
}

export function MonacoCodePane({ path, value, readOnly = true, onChange }: MonacoCodePaneProps) {
  return (
    <div className="monaco-wrap">
      <Editor
        height="460px"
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

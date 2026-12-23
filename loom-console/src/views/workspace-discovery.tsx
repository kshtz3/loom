import { useRef, useState } from "react";
import { FolderOpen, Server, Upload } from "lucide-react";
import { api } from "../core/api-client.ts";
import { pushToast } from "../core/store.ts";
import { Badge, Card, EmptyState } from "../ui/shared.tsx";

export interface DiscoveredWorkspace {
  name: string;
  path: string;
  kind: "code-workspace" | "directory";
  folders_count?: number;
}

function toDiscoveredItem(raw: unknown, fallbackKind: "code-workspace" | "directory"): DiscoveredWorkspace | null {
  if (typeof raw === "string" && raw.trim()) {
    const trimmed = raw.trim();
    const parts = trimmed.split(/[/\\]/).filter(Boolean);
    const name = parts[parts.length - 1] || trimmed;
    const kind = trimmed.endsWith(".code-workspace") ? "code-workspace" : fallbackKind;
    return { name, path: trimmed, kind };
  }
  if (raw && typeof raw === "object" && "path" in raw) {
    const obj = raw as { path?: unknown; name?: unknown; kind?: unknown; type?: unknown; folders_count?: unknown };
    const path = typeof obj.path === "string" ? obj.path.trim() : "";
    if (!path) return null;
    const parts = path.split(/[/\\]/).filter(Boolean);
    const name = typeof obj.name === "string" && obj.name.trim() ? obj.name.trim() : parts[parts.length - 1] || path;
    const rawKind = String(obj.kind || obj.type || "").toLowerCase();
    const kind: "code-workspace" | "directory" =
      rawKind === "code-workspace" || rawKind === "workspace" || rawKind === "file" || path.endsWith(".code-workspace")
        ? "code-workspace"
        : fallbackKind;
    const folders_count = typeof obj.folders_count === "number" ? obj.folders_count : undefined;
    return { name, path, kind, folders_count };
  }
  return null;
}

function normalizeDiscoveredWorkspaces(raw: unknown): DiscoveredWorkspace[] {
  const collected: DiscoveredWorkspace[] = [];
  if (Array.isArray(raw)) {
    for (const item of raw) {
      const parsed = toDiscoveredItem(item, "directory");
      if (parsed) collected.push(parsed);
    }
  } else if (raw && typeof raw === "object") {
    const obj = raw as Record<string, unknown>;
    const groups: Array<{ key: string; kind: "code-workspace" | "directory" }> = [
      { key: "workspaces", kind: "code-workspace" },
      { key: "files", kind: "code-workspace" },
      { key: "directories", kind: "directory" },
      { key: "dirs", kind: "directory" },
      { key: "projects", kind: "directory" },
      { key: "items", kind: "directory" },
      { key: "entries", kind: "directory" },
    ];
    for (const { key, kind } of groups) {
      const list = obj[key];
      if (!Array.isArray(list)) continue;
      for (const item of list) {
        const parsed = toDiscoveredItem(item, kind);
        if (parsed) collected.push(parsed);
      }
    }
  }
  const seen = new Set<string>();
  return collected.filter((item) => {
    if (seen.has(item.path)) return false;
    seen.add(item.path);
    return true;
  });
}

function parseWorkspaceJsonObject(raw: string): Record<string, unknown> {
  const cleaned = raw
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/(^|\s)\/\/[^\n]*/g, "$1")
    .replace(/,(\s*[}\]])/g, "$1");
  const parsed = JSON.parse(cleaned) as unknown;
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
    throw new Error("Workspace file must contain a JSON object");
  }
  return parsed as Record<string, unknown>;
}

async function readFileText(file: File): Promise<string> {
  if (typeof file.text === "function") return file.text();
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(typeof reader.result === "string" ? reader.result : "");
    reader.onerror = () => reject(reader.error || new Error("Failed to read workspace file"));
    reader.readAsText(file);
  });
}

export function WorkspaceImportCard({
  wsPath,
  onChangeWsPath,
  onImported,
}: {
  wsPath: string;
  onChangeWsPath: (next: string) => void;
  onImported: () => void;
}) {
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [importingFile, setImportingFile] = useState(false);
  const [browsingServer, setBrowsingServer] = useState(false);
  const [browseOpen, setBrowseOpen] = useState(false);
  const [discovered, setDiscovered] = useState<DiscoveredWorkspace[]>([]);

  const handleImportWorkspace = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!wsPath.trim()) return;
    try {
      const res = await api.post<{ total?: number; created?: unknown[] }>("/api/projects/import-workspace", {
        workspace_path: wsPath.trim(),
      });
      pushToast(`Imported ${res.created?.length ?? 0} of ${res.total ?? 0} workspace folder(s)`, "good");
      onChangeWsPath("");
      onImported();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Workspace import failed", "bad");
    }
  };

  const handleFileImport = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setImportingFile(true);
    try {
      const rawText = await readFileText(file);
      const workspaceJson = parseWorkspaceJsonObject(rawText);
      const res = await api.post<{ total?: number; created?: unknown[] }>("/api/projects/import-workspace", {
        workspace_json: workspaceJson,
      });
      pushToast(`Imported ${res.created?.length ?? 0} of ${res.total ?? 0} workspace folder(s) from ${file.name}`, "good");
      onImported();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Workspace file import failed", "bad");
    } finally {
      setImportingFile(false);
    }
  };

  const handleBrowseServer = async () => {
    setBrowsingServer(true);
    try {
      const raw = await api.get<unknown>("/api/projects/browse-workspaces");
      setDiscovered(normalizeDiscoveredWorkspaces(raw));
      setBrowseOpen(true);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to browse server workspaces", "bad");
    } finally {
      setBrowsingServer(false);
    }
  };

  const handleDirectImport = async (item: DiscoveredWorkspace) => {
    try {
      const payload =
        item.kind === "code-workspace" || item.path.endsWith(".code-workspace")
          ? { workspace_path: item.path }
          : { folders: [{ path: item.path, name: item.name }] };
      const res = await api.post<{ total?: number; created?: unknown[] }>("/api/projects/import-workspace", payload);
      pushToast(`Imported ${res.created?.length ?? 0} of ${res.total ?? 0} workspace folder(s)`, "good");
      onChangeWsPath(item.path);
      onImported();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Workspace import failed", "bad");
    }
  };

  return (
    <Card title="Import Workspace Definition" sub="Load all folders from a .code-workspace file or server directory">
      <form className="row" onSubmit={(e) => void handleImportWorkspace(e)}>
        <input
          className="grow"
          value={wsPath}
          onChange={(e) => onChangeWsPath(e.target.value)}
          placeholder="Path to *.code-workspace (e.g. /projects/dev.code-workspace)"
          required
        />
        <button className="btn primary" type="submit">Import Workspace</button>
        <button className="btn" type="button" disabled={importingFile} onClick={() => fileInputRef.current?.click()}>
          <Upload size={14} />
          <span>{importingFile ? "Importing..." : "Browse File..."}</span>
        </button>
        <button className="btn" type="button" disabled={browsingServer} onClick={() => void handleBrowseServer()}>
          <Server size={14} />
          <span>{browsingServer ? "Browsing..." : "Browse Server..."}</span>
        </button>
        <input
          ref={fileInputRef}
          type="file"
          accept=".code-workspace,.json"
          className="sr-only"
          aria-label="Choose .code-workspace file"
          onChange={(e) => void handleFileImport(e)}
        />
      </form>
      {browseOpen ? (
        <div className="ws-browse-panel" aria-label="Discovered server workspaces">
          <div className="ws-browse-head">
            <strong className="small">Discovered Workspaces &amp; Directories ({discovered.length})</strong>
            <button className="btn small ghost" type="button" onClick={() => setBrowseOpen(false)}>Close</button>
          </div>
          {discovered.length === 0 ? (
            <EmptyState
              title="No workspaces found on server"
              how="Place a .code-workspace file or repository folder in the server workspace root."
            />
          ) : (
            <ul className="ws-browse-list">
              {discovered.map((item) => (
                <li key={item.path} className="ws-browse-row">
                  <button type="button" className="ws-browse-select" onClick={() => onChangeWsPath(item.path)}>
                    <FolderOpen size={14} aria-hidden="true" />
                    <span>{item.name}</span>
                    <Badge tone={item.kind === "code-workspace" ? "violet" : "info"}>{item.kind}</Badge>
                    {typeof item.folders_count === "number" ? (
                      <span className="muted small">{item.folders_count} folder(s)</span>
                    ) : null}
                    <span className="path">{item.path}</span>
                  </button>
                  <button className="btn small" type="button" onClick={() => void handleDirectImport(item)}>
                    Import
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      ) : null}
    </Card>
  );
}

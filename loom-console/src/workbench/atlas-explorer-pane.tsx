import { useCallback, useEffect, useMemo, useState } from "react";
import { FileCode2, RefreshCw, Search } from "lucide-react";
import { api } from "../core/api-client.ts";
import {
  atlasScanWorkspace,
  isDesktopApp,
  type AtlasFileEntry,
  type AtlasSymbolEntry,
} from "../core/desktop-bridge.ts";
import { pushToast, useConsoleStore } from "../core/store.ts";
import { openFileTab } from "../core/workbench-store.ts";
import { Badge, EmptyState } from "../ui/shared.tsx";

export function AtlasExplorerPane({ projectId, rootPath }: { projectId: string; rootPath?: string }) {
  const { token, desktopSessionActive } = useConsoleStore();
  const [files, setFiles] = useState<AtlasFileEntry[]>([]);
  const [symbols, setSymbols] = useState<AtlasSymbolEntry[]>([]);
  const [cacheHit, setCacheHit] = useState<boolean | null>(null);
  const [source, setSource] = useState<"atlas-rust" | "api-valkey" | null>(null);
  const [filter, setFilter] = useState("");
  const [loading, setLoading] = useState(false);

  const scan = useCallback(async (refresh = false) => {
    if (!projectId || (!token && !desktopSessionActive)) {
      setFiles([]);
      setSymbols([]);
      return;
    }
    setLoading(true);
    try {
      if (isDesktopApp() && rootPath) {
        try {
          const native = await atlasScanWorkspace(rootPath, 1000);
          setFiles(native.files);
          setSymbols(native.symbols);
          setCacheHit(native.cache_hit);
          setSource("atlas-rust");
          return;
        } catch {
          // Fall back to API Valkey RepoMap when native command is unavailable.
        }
      }
      const qs = refresh ? "?refresh=true" : "";
      const res = await api.get<{
        cache_hit?: boolean;
        files?: AtlasFileEntry[];
        symbols?: AtlasSymbolEntry[];
      }>(`/api/projects/${encodeURIComponent(projectId)}/files/map${qs}`);
      setFiles(Array.isArray(res?.files) ? res.files : []);
      setSymbols(Array.isArray(res?.symbols) ? res.symbols : []);
      setCacheHit(Boolean(res?.cache_hit));
      setSource("api-valkey");
    } catch {
      setFiles([]);
      setSymbols([]);
      setCacheHit(null);
      setSource(null);
    } finally {
      setLoading(false);
    }
  }, [projectId, rootPath, token, desktopSessionActive]);

  useEffect(() => {
    void scan(false);
  }, [scan]);

  const openFile = async (entry: AtlasFileEntry) => {
    try {
      const res = await api.get<{ content?: string }>(
        `/api/projects/${encodeURIComponent(projectId)}/files/content?path=${encodeURIComponent(entry.path)}`,
      );
      openFileTab(entry.path, entry.name, res?.content ?? "", true, source || "api-valkey");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to open file", "bad");
    }
  };

  const q = filter.trim().toLowerCase();
  const visibleFiles = useMemo(
    () => (q ? files.filter((f) => f.path.toLowerCase().includes(q)) : files).slice(0, 120),
    [files, q],
  );
  const visibleSymbols = useMemo(
    () => (q ? symbols.filter((s) => s.symbol.toLowerCase().includes(q)) : symbols).slice(0, 12),
    [symbols, q],
  );

  if (!projectId) {
    return <EmptyState title="Select a project" how="Choose a workspace to browse Atlas RepoMap." />;
  }

  return (
    <div className="wb-side-section" aria-label="Atlas Fast Explorer">
      <div className="wb-side-head">
        <span>Atlas Explorer</span>
        <div className="row gap-sm">
          {source ? (
            <Badge tone={cacheHit ? "good" : "info"}>
              {source === "atlas-rust" ? "Rust" : cacheHit ? "Valkey Hit" : "Indexed"}
            </Badge>
          ) : null}
          <button
            type="button"
            className="btn ghost small"
            aria-label="Refresh Atlas Explorer"
            onClick={() => void scan(true)}
          >
            <RefreshCw size={12} />
          </button>
        </div>
      </div>
      <div className="wb-side-search">
        <Search size={13} aria-hidden="true" />
        <input
          type="search"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          placeholder="Filter files or symbols..."
          aria-label="Filter Atlas files"
        />
      </div>
      {loading ? <div className="muted small">Scanning workspace...</div> : null}
      <div className="wb-tree-list" role="list" aria-label="Indexed workspace files">
        {visibleFiles.length === 0 ? (
          <div className="muted small">No indexed files match.</div>
        ) : (
          visibleFiles.map((entry) => (
            <button
              key={entry.path}
              type="button"
              className="wb-tree-item"
              title={entry.path}
              onClick={() => void openFile(entry)}
            >
              <FileCode2 size={13} aria-hidden="true" />
              <span className="wb-tree-name">{entry.name}</span>
              <span className="wb-tree-path">{entry.path}</span>
            </button>
          ))
        )}
      </div>
      {visibleSymbols.length > 0 ? (
        <div className="wb-symbol-list">
          <div className="nav-group-label">Symbols ({symbols.length})</div>
          {visibleSymbols.map((sym) => (
            <button
              key={`${sym.file_path}:${sym.lineno}:${sym.symbol}`}
              type="button"
              className="wb-symbol-item"
              onClick={() =>
                void openFile({
                  path: sym.file_path,
                  name: sym.file_path.split("/").pop() || sym.file_path,
                  ext: "",
                  size: 0,
                })
              }
            >
              <span className="mono">{sym.name}</span>
              <span className="muted small">{sym.kind} L{sym.lineno}</span>
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}

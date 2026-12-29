import { ChevronRight, Search, X } from "lucide-react";

import type { SearchHit } from "../core/desktop-search.ts";
import { Badge } from "../ui/shared.tsx";

function folderBasename(rootPath: string): string {
  const cleaned = rootPath.replace(/[\\/]+$/, "");
  const parts = cleaned.split(/[\\/]/);
  return parts[parts.length - 1] || rootPath || "workspace";
}

export function LocalBreadcrumbs({
  rootPath,
  filePath,
  onSelectDir,
}: {
  rootPath: string;
  filePath: string;
  onSelectDir: (relDir: string) => void;
}) {
  if (!filePath) return null;
  const normalized = filePath.replace(/\\/g, "/").replace(/^\/+/, "");
  const segments = normalized.split("/").filter(Boolean);
  if (segments.length === 0) return null;

  const rootLabel = folderBasename(rootPath);
  const dirs = segments.slice(0, -1);
  const fileName = segments[segments.length - 1];

  return (
    <nav className="row wrap ide-pane-head" aria-label="File breadcrumbs">
      <button type="button" className="btn ghost small path" onClick={() => onSelectDir(".")}>
        {rootLabel}
      </button>
      {dirs.map((segment, index) => {
        const relDir = dirs.slice(0, index + 1).join("/");
        return (
          <span key={relDir} className="row">
            <ChevronRight size={11} aria-hidden="true" />
            <button type="button" className="btn ghost small path" onClick={() => onSelectDir(relDir)}>
              {segment}
            </button>
          </span>
        );
      })}
      <span className="row">
        <ChevronRight size={11} aria-hidden="true" />
        <strong className="path">{fileName}</strong>
      </span>
    </nav>
  );
}

export function LocalSearchResults({
  query,
  results,
  busy,
  onSelectHit,
  onClear,
}: {
  query: string;
  results: SearchHit[];
  busy: boolean;
  onSelectHit: (hit: SearchHit) => void;
  onClear: () => void;
}) {
  if (!query.trim()) return null;

  return (
    <section className="ide-pane" aria-label="Workspace Search Results">
      <div className="ide-pane-head">
        <Search size={13} aria-hidden="true" />
        <strong>Search</strong>
        <span className="path">{query}</span>
        <Badge tone={results.length > 0 ? "info" : "muted"}>
          {busy ? "Searching..." : `${results.length} hit${results.length === 1 ? "" : "s"}`}
        </Badge>
        <span className="spacer" />
        <button type="button" className="btn ghost small" aria-label="Clear search results" onClick={onClear}>
          <X size={12} aria-hidden="true" />
        </button>
      </div>
      {!busy && results.length === 0 ? (
        <div className="muted small">No matches found for &quot;{query}&quot;.</div>
      ) : (
        <div className="list">
          {results.map((hit, idx) => (
            <button
              key={`${hit.path}:${hit.line}:${hit.col}:${idx}`}
              type="button"
              className="item btn ghost small"
              onClick={() => onSelectHit(hit)}
            >
              <strong className="path">
                {hit.path}:{hit.line}
              </strong>
              <span className="muted grow">{hit.preview}</span>
            </button>
          ))}
        </div>
      )}
    </section>
  );
}

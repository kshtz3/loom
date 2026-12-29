/** Local offline text search IPC helpers for Loom Desktop (zero Docker, read-only). */

export interface SearchHit {
  path: string;
  line: number;
  col: number;
  preview: string;
}

export interface SearchOptions {
  maxResults?: number;
  caseSensitive?: boolean;
}

interface TauriInternals {
  invoke: <T>(cmd: string, args?: Record<string, unknown>) => Promise<T>;
}

function getTauri(): TauriInternals | null {
  if (typeof window === "undefined") return null;
  const internals = (window as unknown as { __TAURI_INTERNALS__?: TauriInternals }).__TAURI_INTERNALS__;
  return internals && typeof internals.invoke === "function" ? internals : null;
}

export async function workspaceSearchText(
  root: string,
  query: string,
  options?: SearchOptions,
): Promise<SearchHit[]> {
  const tauri = getTauri();
  const trimmed = query.trim();
  if (!tauri || !root || !trimmed) return [];
  const requested = options?.maxResults;
  const maxResults =
    typeof requested === "number" && Number.isFinite(requested)
      ? Math.min(250, Math.max(1, Math.floor(requested)))
      : 100;
  try {
    const hits = await tauri.invoke<SearchHit[]>("workspace_search_text", {
      root,
      query: trimmed,
      max_results: maxResults,
      case_sensitive: Boolean(options?.caseSensitive),
    });
    return Array.isArray(hits) ? hits : [];
  } catch {
    return [];
  }
}

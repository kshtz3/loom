/** Local offline Git IPC helpers for Loom Desktop (zero Docker, read-only). */

export interface LocalGitFileChange {
  status: string;
  path: string;
}

export interface LocalGitStatus {
  is_repo: boolean;
  branch: string;
  changes: LocalGitFileChange[];
}

interface TauriInternals {
  invoke: <T>(cmd: string, args?: Record<string, unknown>) => Promise<T>;
}

function getTauri(): TauriInternals | null {
  if (typeof window === "undefined") return null;
  const internals = (window as unknown as { __TAURI_INTERNALS__?: TauriInternals }).__TAURI_INTERNALS__;
  return internals && typeof internals.invoke === "function" ? internals : null;
}

export async function workspaceGitStatus(root: string): Promise<LocalGitStatus> {
  const tauri = getTauri();
  if (!tauri || !root) return { is_repo: false, branch: "", changes: [] };
  try {
    return await tauri.invoke<LocalGitStatus>("workspace_git_status", { root });
  } catch {
    return { is_repo: false, branch: "", changes: [] };
  }
}

export interface LocalOllamaStatus {
  reachable: boolean;
  endpoint: string;
}

export async function workspaceGitDiff(root: string, relPath?: string): Promise<string> {
  const tauri = getTauri();
  if (!tauri || !root) return "";
  try {
    return await tauri.invoke<string>("workspace_git_diff", {
      root,
      rel_path: relPath ?? null,
    });
  } catch {
    return "";
  }
}

export async function probeLocalOllama(): Promise<LocalOllamaStatus | null> {
  const tauri = getTauri();
  if (!tauri) return null;
  try {
    return await tauri.invoke<LocalOllamaStatus>("probe_local_ollama");
  } catch {
    return null;
  }
}

/** Runtime bridge between AIDE Console (React) and Tauri v2 Desktop host (ADR-013). */

export interface DesktopInfo {
  runtime: "tauri-v2" | "web";
  os: string;
  arch: string;
  admin_elevation_supported: boolean;
}

export interface DesktopSessionInfo {
  authenticated: boolean;
  server_url: string;
}

export interface ElevationResult {
  launched: boolean;
  os: string;
  method: string;
}

export interface ApiProxyResponse {
  status: number;
  body: string;
}

export interface PtyChunk {
  session_id: string;
  data: number[];
}

export interface DesktopSseFrame {
  id?: string;
  event?: string;
  data: string;
}

export interface AtlasFileEntry {
  path: string;
  name: string;
  ext: string;
  size: number;
}

export interface AtlasSymbolEntry {
  symbol: string;
  name: string;
  kind: string;
  file_path: string;
  lineno: number;
}

export interface AtlasScanResult {
  project_id?: string;
  path: string;
  cache_hit: boolean;
  cache_key?: string;
  source: "atlas-rust" | "api-valkey";
  file_count: number;
  symbol_count: number;
  files: AtlasFileEntry[];
  symbols: AtlasSymbolEntry[];
}

export interface WorkspaceDirEntry {
  name: string;
  path: string;
  is_dir: boolean;
  size?: number;
}

export interface WorkspaceFileContent {
  path: string;
  content: string;
  size?: number;
}

interface TauriInternals {
  invoke: <T>(cmd: string, args?: Record<string, unknown>) => Promise<T>;
  transformCallback?: (callback: (msg: unknown) => void, once?: boolean) => number;
}

interface TauriChannelEnvelope<T> {
  message: T;
  index: number;
}

export class DesktopChannel<T> {
  public id: number | null = null;
  private nextIndex = 0;
  private readonly pending = new Map<number, T>();

  constructor(private readonly onMessage: (msg: T) => void) {
    const tauri = getTauri();
    if (tauri?.transformCallback) {
      this.id = tauri.transformCallback((raw: unknown) => this.handleRaw(raw), false);
    }
  }

  private handleRaw(raw: unknown): void {
    if (
      raw &&
      typeof raw === "object" &&
      "message" in raw &&
      "index" in raw &&
      typeof (raw as TauriChannelEnvelope<T>).index === "number"
    ) {
      const env = raw as TauriChannelEnvelope<T>;
      this.pending.set(env.index, env.message);
      while (this.pending.has(this.nextIndex)) {
        const nextMsg = this.pending.get(this.nextIndex) as T;
        this.pending.delete(this.nextIndex);
        this.nextIndex += 1;
        this.onMessage(nextMsg);
      }
      return;
    }
    this.onMessage(raw as T);
  }

  toJSON(): string {
    return this.id !== null ? `__CHANNEL__:${this.id}` : "";
  }
  emitForTest(msg: T): void {
    this.handleRaw(msg);
  }
}

function getTauri(): TauriInternals | null {
  if (typeof window === "undefined") return null;
  const internals = (window as unknown as { __TAURI_INTERNALS__?: TauriInternals }).__TAURI_INTERNALS__;
  return internals && typeof internals.invoke === "function" ? internals : null;
}

export function isDesktopApp(): boolean {
  return getTauri() !== null;
}

export async function getDesktopInfo(): Promise<DesktopInfo> {
  const tauri = getTauri();
  if (!tauri) {
    return { runtime: "web", os: "browser", arch: "web", admin_elevation_supported: false };
  }
  return tauri.invoke<DesktopInfo>("desktop_info");
}

export async function windowMinimize(): Promise<void> {
  const tauri = getTauri();
  if (!tauri) return;
  try {
    await tauri.invoke<void>("plugin:window|minimize");
  } catch {
    // Window plugin unavailable in non-framed host environments.
  }
}

export async function windowToggleMaximize(): Promise<void> {
  const tauri = getTauri();
  if (!tauri) return;
  try {
    await tauri.invoke<void>("plugin:window|toggle_maximize");
  } catch {
    // Window plugin unavailable in non-framed host environments.
  }
}

export async function windowClose(): Promise<void> {
  const tauri = getTauri();
  if (!tauri) return;
  try {
    await tauri.invoke<void>("plugin:window|close");
  } catch {
    // Window plugin unavailable in non-framed host environments.
  }
}

export async function windowStartDragging(): Promise<void> {
  const tauri = getTauri();
  if (!tauri) return;
  try {
    await tauri.invoke<void>("plugin:window|start_dragging");
  } catch {
    // Ignore when dragging is unsupported.
  }
}

export async function windowIsMaximized(): Promise<boolean> {
  const tauri = getTauri();
  if (!tauri) return false;
  try {
    return Boolean(await tauri.invoke<boolean>("plugin:window|is_maximized"));
  } catch {
    return false;
  }
}

export async function workspacePickFolder(): Promise<string | null> {
  const tauri = getTauri();
  if (!tauri) return null;
  const picked = await tauri.invoke<string | null>("workspace_pick_folder");
  return typeof picked === "string" && picked.trim() ? picked.trim() : null;
}

export async function workspaceListDir(root: string, relPath?: string): Promise<WorkspaceDirEntry[]> {
  const tauri = getTauri();
  if (!tauri) return [];
  const raw = await tauri.invoke<WorkspaceDirEntry[] | { entries?: WorkspaceDirEntry[] }>(
    "workspace_list_dir",
    { root, rel_path: relPath ?? null },
  );
  if (Array.isArray(raw)) return raw;
  if (raw && Array.isArray(raw.entries)) return raw.entries;
  return [];
}

export async function workspaceReadFile(root: string, relPath: string): Promise<WorkspaceFileContent> {
  const tauri = getTauri();
  if (!tauri) throw new Error("Local file read requires the AIDE Desktop app.");
  const raw = await tauri.invoke<string | WorkspaceFileContent>("workspace_read_file", {
    root,
    rel_path: relPath,
  });
  if (typeof raw === "string") {
    return { path: relPath, content: raw, size: raw.length };
  }
  return {
    path: raw?.path || relPath,
    content: typeof raw?.content === "string" ? raw.content : "",
    size: typeof raw?.size === "number" ? raw.size : undefined,
  };
}

export async function workspaceWriteFile(root: string, relPath: string, content: string): Promise<void> {
  const tauri = getTauri();
  if (!tauri) throw new Error("Local file write requires the AIDE Desktop app.");
  await tauri.invoke<void>("workspace_write_file", { root, rel_path: relPath, content });
}

export async function workspaceCreateEntry(root: string, relPath: string, isDir: boolean): Promise<void> {
  const tauri = getTauri();
  if (!tauri) throw new Error("Local workspace creation requires the AIDE Desktop app.");
  await tauri.invoke<void>("workspace_create_entry", { root, rel_path: relPath, is_dir: isDir });
}

export async function workspaceRenameEntry(
  root: string,
  oldRelPath: string,
  newRelPath: string,
): Promise<void> {
  const tauri = getTauri();
  if (!tauri) throw new Error("Local workspace rename requires the AIDE Desktop app.");
  await tauri.invoke<void>("workspace_rename_entry", {
    root,
    old_rel_path: oldRelPath,
    new_rel_path: newRelPath,
  });
}

export async function workspaceDeleteEntry(root: string, relPath: string): Promise<void> {
  const tauri = getTauri();
  if (!tauri) throw new Error("Local workspace delete requires the AIDE Desktop app.");
  await tauri.invoke<void>("workspace_delete_entry", { root, rel_path: relPath });
}

export async function spawnLocalPty(
  cwd?: string,
  cols = 110,
  rows = 28,
  onChunk?: (chunk: PtyChunk) => void,
): Promise<string> {
  const tauri = getTauri();
  if (!tauri) throw new Error("Local PTY requires the AIDE Desktop app.");
  const payload: Record<string, unknown> = {
    cwd,
    cols,
    rows,
    on_data: new DesktopChannel<PtyChunk>(onChunk ?? (() => {})),
  };
  return tauri.invoke<string>("pty_spawn", payload);
}

export async function writeLocalPty(sessionId: string, data: string): Promise<void> {
  const tauri = getTauri();
  if (!tauri) throw new Error("Local PTY requires the AIDE Desktop app.");
  await tauri.invoke<void>("pty_write", { session_id: sessionId, data });
}

export async function resizeLocalPty(sessionId: string, cols: number, rows: number): Promise<void> {
  const tauri = getTauri();
  if (!tauri) return;
  await tauri.invoke<void>("pty_resize", { session_id: sessionId, cols, rows });
}

export async function closeLocalPty(sessionId: string): Promise<void> {
  const tauri = getTauri();
  if (!tauri) return;
  await tauri.invoke<void>("pty_close", { session_id: sessionId });
}

export async function launchAdminTerminal(cwd: string | undefined, confirmed: boolean): Promise<ElevationResult> {
  if (!confirmed) {
    throw new Error("Explicit operator confirmation is required for admin terminal elevation.");
  }
  const tauri = getTauri();
  if (!tauri) throw new Error("Admin terminal elevation requires the AIDE Desktop app.");
  return tauri.invoke<ElevationResult>("launch_admin_terminal", { cwd, confirmed });
}

export async function desktopApiFetch(method: string, path: string, body?: string): Promise<ApiProxyResponse> {
  const tauri = getTauri();
  if (!tauri) throw new Error("Desktop API proxy requires the AIDE Desktop app.");
  return tauri.invoke<ApiProxyResponse>("api_fetch", { method, path, body });
}

export async function desktopSseSubscribe(
  path: string,
  lastEventId: string | undefined,
  onFrame: (frame: DesktopSseFrame) => void,
): Promise<string> {
  const tauri = getTauri();
  if (!tauri) throw new Error("Desktop SSE proxy requires the AIDE Desktop app.");
  return tauri.invoke<string>("api_sse_subscribe", {
    path,
    last_event_id: lastEventId,
    on_event: new DesktopChannel<DesktopSseFrame>(onFrame),
  });
}

export async function desktopSseClose(subscriptionId: string): Promise<void> {
  const tauri = getTauri();
  if (!tauri) return;
  await tauri.invoke<void>("api_sse_close", { subscription_id: subscriptionId });
}

export async function desktopLoginSession(serverUrl: string, secret: string): Promise<DesktopSessionInfo> {
  const tauri = getTauri();
  if (!tauri) throw new Error("Desktop login requires the AIDE Desktop app.");
  return tauri.invoke<DesktopSessionInfo>("session_login", { server_url: serverUrl, secret });
}

export async function desktopRestoreSession(): Promise<DesktopSessionInfo> {
  const tauri = getTauri();
  if (!tauri) return { authenticated: false, server_url: "http://127.0.0.1:7060" };
  return tauri.invoke<DesktopSessionInfo>("session_restore");
}

export async function desktopSetSession(serverUrl: string, token: string): Promise<void> {
  const tauri = getTauri();
  if (!tauri) return;
  await tauri.invoke<void>("session_set", { server_url: serverUrl, token });
}

export async function desktopClearSession(): Promise<void> {
  const tauri = getTauri();
  if (!tauri) return;
  await tauri.invoke<void>("session_clear");
}

interface RustAtlasEntry {
  path: string;
  is_dir: boolean;
  size: number;
}

interface RustAtlasScanResponse {
  root?: string;
  entries?: RustAtlasEntry[];
  total_files?: number;
  files?: AtlasFileEntry[];
  symbols?: AtlasSymbolEntry[];
  cache_hit?: boolean;
  cache_key?: string;
  file_count?: number;
  symbol_count?: number;
}

export async function atlasScanWorkspace(rootPath: string, maxFiles = 1000): Promise<AtlasScanResult> {
  const tauri = getTauri();
  if (!tauri) throw new Error("Native Atlas scanner requires the AIDE Desktop app.");
  const raw = await tauri.invoke<RustAtlasScanResponse>("atlas_scan_workspace", {
    root: rootPath,
    max_entries: maxFiles,
  });
  let files: AtlasFileEntry[] = Array.isArray(raw?.files) ? raw.files : [];
  if (files.length === 0 && Array.isArray(raw?.entries)) {
    files = raw.entries
      .filter((entry) => !entry.is_dir)
      .map((entry) => {
        const cleanPath = entry.path;
        const slash = cleanPath.lastIndexOf("/");
        const name = slash >= 0 ? cleanPath.slice(slash + 1) : cleanPath;
        const dot = name.lastIndexOf(".");
        const ext = dot > 0 ? name.slice(dot + 1) : "";
        return { path: cleanPath, name, ext, size: entry.size };
      });
  }
  const symbols = Array.isArray(raw?.symbols) ? raw.symbols : [];
  return {
    path: raw?.root || rootPath,
    cache_hit: Boolean(raw?.cache_hit),
    cache_key: raw?.cache_key,
    source: "atlas-rust",
    file_count:
      typeof raw?.file_count === "number"
        ? raw.file_count
        : typeof raw?.total_files === "number"
          ? raw.total_files
          : files.length,
    symbol_count: typeof raw?.symbol_count === "number" ? raw.symbol_count : symbols.length,
    files,
    symbols,
  };
}

export async function keychainGet(key: string): Promise<string | null> {
  const tauri = getTauri();
  if (!tauri) return null;
  return tauri.invoke<string | null>("keychain_get", { key });
}

export async function keychainSet(key: string, value: string): Promise<void> {
  const tauri = getTauri();
  if (!tauri) return;
  await tauri.invoke<void>("keychain_set", { key, value });
}

export interface LocalLayoutState {
  left_width: number;
  right_width: number;
  bottom_height: number;
}

export interface LocalAppState {
  recent_workspaces: string[];
  open_tabs: Record<string, string[]>;
  active_theme: string;
  layout: LocalLayoutState;
  preferences: Record<string, unknown>;
}

const LOCAL_STATE_FALLBACK_KEY = "loom_local_app_state";

const DEFAULT_LOCAL_STATE: LocalAppState = {
  recent_workspaces: [],
  open_tabs: {},
  active_theme: "",
  layout: { left_width: 260, right_width: 380, bottom_height: 240 },
  preferences: {},
};

export async function localStateLoad(): Promise<LocalAppState> {
  const tauri = getTauri();
  if (tauri) {
    return tauri.invoke<LocalAppState>("local_state_load");
  }
  try {
    const raw = window.localStorage.getItem(LOCAL_STATE_FALLBACK_KEY);
    if (!raw) return { ...DEFAULT_LOCAL_STATE };
    return { ...DEFAULT_LOCAL_STATE, ...(JSON.parse(raw) as Partial<LocalAppState>) };
  } catch {
    return { ...DEFAULT_LOCAL_STATE };
  }
}

export async function localStateSave(state: LocalAppState): Promise<LocalAppState> {
  const tauri = getTauri();
  if (tauri) {
    return tauri.invoke<LocalAppState>("local_state_save", { state });
  }
  window.localStorage.setItem(LOCAL_STATE_FALLBACK_KEY, JSON.stringify(state));
  return state;
}

export async function localWorkspaceAddRecent(workspacePath: string): Promise<string[]> {
  const tauri = getTauri();
  if (tauri) {
    return tauri.invoke<string[]>("local_workspace_add_recent", { workspace_path: workspacePath });
  }
  const current = await localStateLoad();
  const trimmed = workspacePath.trim();
  const next = trimmed
    ? [trimmed, ...current.recent_workspaces.filter((p) => p !== trimmed)].slice(0, 20)
    : current.recent_workspaces;
  await localStateSave({ ...current, recent_workspaces: next });
  return next;
}

export interface LocalCliStatus {
  binary: string;
  detected: boolean;
  path?: string | null;
}

export async function detectLocalClis(): Promise<Record<string, LocalCliStatus>> {
  const tauri = getTauri();
  if (!tauri) return {};
  try { return await tauri.invoke<Record<string, LocalCliStatus>>("detect_local_clis"); } catch { return {}; }
}

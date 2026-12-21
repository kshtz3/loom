/** Frozen Wave 1.5 runtime bridge between Loom Console (React) and Tauri v2 Desktop host (ADR-013). */

export interface DesktopInfo {
  runtime: "tauri-v2" | "web";
  os: string;
  arch: string;
  admin_elevation_supported: boolean;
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

interface TauriInternals {
  invoke: <T>(cmd: string, args?: Record<string, unknown>) => Promise<T>;
  transformCallback?: (callback: (msg: unknown) => void, once?: boolean) => number;
}

export class DesktopChannel<T> {
  public id: number | null = null;
  constructor(private readonly onMessage: (msg: T) => void) {
    const tauri = getTauri();
    if (tauri?.transformCallback) {
      this.id = tauri.transformCallback(onMessage as (msg: unknown) => void, false);
    }
  }
  toJSON(): string {
    return this.id !== null ? `__CHANNEL__:${this.id}` : "";
  }
  emitForTest(msg: T): void {
    this.onMessage(msg);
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

export async function spawnLocalPty(
  cwd?: string,
  cols = 110,
  rows = 28,
  onChunk?: (chunk: PtyChunk) => void,
): Promise<string> {
  const tauri = getTauri();
  if (!tauri) throw new Error("Local PTY requires the Loom Desktop app.");
  const payload: Record<string, unknown> = { cwd, cols, rows };
  if (onChunk) {
    payload.on_data = new DesktopChannel<PtyChunk>(onChunk);
  }
  return tauri.invoke<string>("pty_spawn", payload);
}

export async function writeLocalPty(sessionId: string, data: string): Promise<void> {
  const tauri = getTauri();
  if (!tauri) throw new Error("Local PTY requires the Loom Desktop app.");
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
  if (!tauri) throw new Error("Admin terminal elevation requires the Loom Desktop app.");
  return tauri.invoke<ElevationResult>("launch_admin_terminal", { cwd, confirmed });
}

export async function desktopApiFetch(method: string, path: string, body?: string): Promise<ApiProxyResponse> {
  const tauri = getTauri();
  if (!tauri) throw new Error("Desktop API proxy requires the Loom Desktop app.");
  return tauri.invoke<ApiProxyResponse>("api_fetch", { method, path, body });
}

export async function desktopSseSubscribe(
  path: string,
  lastEventId: string | undefined,
  onFrame: (frame: DesktopSseFrame) => void,
): Promise<string> {
  const tauri = getTauri();
  if (!tauri) throw new Error("Desktop SSE proxy requires the Loom Desktop app.");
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

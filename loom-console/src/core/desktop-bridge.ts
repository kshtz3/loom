/** Runtime bridge between Loom Console (React) and the Tauri v2 Desktop host (ADR-013). */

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

interface TauriInternals {
  invoke: <T>(cmd: string, args?: Record<string, unknown>) => Promise<T>;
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

export async function spawnLocalPty(cwd?: string, cols = 110, rows = 28): Promise<string> {
  const tauri = getTauri();
  if (!tauri) throw new Error("Local PTY requires the Loom Desktop app.");
  return tauri.invoke<string>("pty_spawn", { cwd, cols, rows });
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

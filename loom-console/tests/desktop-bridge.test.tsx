// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  DesktopChannel,
  atlasScanWorkspace,
  desktopLoginSession,
  desktopRestoreSession,
  getDesktopInfo,
  isDesktopApp,
  launchAdminTerminal,
  spawnLocalPty,
} from "../src/core/desktop-bridge.ts";

describe("desktop-bridge (ADR-013)", () => {
  afterEach(() => {
    delete (window as unknown as { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__;
  });

  it("falls back cleanly to web mode when Tauri internals are absent", async () => {
    expect(isDesktopApp()).toBe(false);
    const info = await getDesktopInfo();
    expect(info).toEqual({
      runtime: "web",
      os: "browser",
      arch: "web",
      admin_elevation_supported: false,
    });
    await expect(spawnLocalPty()).rejects.toThrow("Local PTY requires the AIDE Desktop app.");
  });

  it("refuses admin terminal elevation without explicit operator confirmation", async () => {
    const invoke = vi.fn();
    (window as unknown as { __TAURI_INTERNALS__: { invoke: typeof invoke } }).__TAURI_INTERNALS__ = { invoke };
    await expect(launchAdminTerminal("/work", false)).rejects.toThrow("Explicit operator confirmation");
    expect(invoke).not.toHaveBeenCalled();
  });

  it("invokes Tauri IPC commands when running inside Loom Desktop", async () => {
    const invoke = vi.fn(async (cmd: string) => {
      if (cmd === "desktop_info") {
        return { runtime: "tauri-v2", os: "windows", arch: "x86_64", admin_elevation_supported: true };
      }
      if (cmd === "launch_admin_terminal") {
        return { launched: true, os: "windows", method: "uac_runas" };
      }
      return "pty-1";
    });
    (window as unknown as { __TAURI_INTERNALS__: { invoke: typeof invoke } }).__TAURI_INTERNALS__ = { invoke };

    expect(isDesktopApp()).toBe(true);
    const info = await getDesktopInfo();
    expect(info.runtime).toBe("tauri-v2");

    const ptyId = await spawnLocalPty("d:/work");
    expect(ptyId).toBe("pty-1");

    const elevated = await launchAdminTerminal("d:/work", true);
    expect(elevated).toEqual({ launched: true, os: "windows", method: "uac_runas" });
    expect(invoke).toHaveBeenCalledWith("launch_admin_terminal", { cwd: "d:/work", confirmed: true });
  });

  it("proxies desktop login and keychain restore without holding secrets in JS", async () => {
    const invoke = vi.fn(async (cmd: string) => {
      if (cmd === "session_login") {
        return { authenticated: true, server_url: "http://127.0.0.1:7060" };
      }
      if (cmd === "session_restore") {
        return { authenticated: true, server_url: "http://127.0.0.1:7060" };
      }
      return null;
    });
    (window as unknown as { __TAURI_INTERNALS__: { invoke: typeof invoke } }).__TAURI_INTERNALS__ = { invoke };

    const logged = await desktopLoginSession("http://127.0.0.1:7060", "operator-pass");
    expect(logged).toEqual({ authenticated: true, server_url: "http://127.0.0.1:7060" });
    expect(invoke).toHaveBeenCalledWith("session_login", {
      server_url: "http://127.0.0.1:7060",
      secret: "operator-pass",
    });

    const restored = await desktopRestoreSession();
    expect(restored).toEqual({ authenticated: true, server_url: "http://127.0.0.1:7060" });
    expect(invoke).toHaveBeenCalledWith("session_restore");
  });

  it("invokes atlas_scan_workspace with root/max_entries and maps Rust entries", async () => {
    const invoke = vi.fn(async () => ({
      root: "d:/work",
      total_files: 1,
      entries: [
        { path: "src", is_dir: true, size: 0 },
        { path: "src/main.rs", is_dir: false, size: 42 },
      ],
    }));
    (window as unknown as { __TAURI_INTERNALS__: { invoke: typeof invoke } }).__TAURI_INTERNALS__ = { invoke };

    const scan = await atlasScanWorkspace("d:/work", 500);
    expect(invoke).toHaveBeenCalledWith("atlas_scan_workspace", { root: "d:/work", max_entries: 500 });
    expect(scan.file_count).toBe(1);
    expect(scan.files).toEqual([{ path: "src/main.rs", name: "main.rs", ext: "rs", size: 42 }]);
  });

  it("unwraps Tauri v2 ordered Channel { message, index } envelopes cleanly", () => {
    const seen: number[] = [];
    let registeredCb: ((msg: unknown) => void) | null = null;
    (window as unknown as { __TAURI_INTERNALS__: unknown }).__TAURI_INTERNALS__ = {
      invoke: vi.fn(),
      transformCallback: (cb: (msg: unknown) => void) => {
        registeredCb = cb;
        return 7;
      },
    };
    const ch = new DesktopChannel<{ seq: number }>((m) => seen.push(m.seq));
    expect(ch.toJSON()).toBe("__CHANNEL__:7");
    registeredCb?.({ index: 1, message: { seq: 20 } });
    expect(seen).toEqual([]);
    registeredCb?.({ index: 0, message: { seq: 10 } });
    expect(seen).toEqual([10, 20]);
  });
});

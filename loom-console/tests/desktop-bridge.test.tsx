// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import {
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
    await expect(spawnLocalPty()).rejects.toThrow("Local PTY requires the Loom Desktop app.");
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
});

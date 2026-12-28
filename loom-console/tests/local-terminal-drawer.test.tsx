// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

import { LocalTerminalDrawer } from "../src/views/local-terminal-drawer.tsx";

afterEach(() => {
  cleanup();
  delete (window as unknown as { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__;
  vi.restoreAllMocks();
});

describe("LocalTerminalDrawer (offline PTY)", () => {
  it("starts a shell, sends a command on Enter, stops, and cleans up via Tauri IPC", async () => {
    const calls: Array<{ cmd: string; args?: Record<string, unknown> }> = [];
    (window as unknown as { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__ = {
      transformCallback: () => 42,
      invoke: async (cmd: string, args?: Record<string, unknown>) => {
        calls.push({ cmd, args });
        if (cmd === "pty_spawn") return "pty_test_1";
        return null;
      },
    };

    render(<LocalTerminalDrawer cwd="D:/repos/demo" />);
    fireEvent.click(screen.getByRole("button", { name: /Start Shell/i }));

    const input = await screen.findByLabelText("Local terminal command");
    expect(calls.some((c) => c.cmd === "pty_spawn" && c.args?.cwd === "D:/repos/demo")).toBe(true);

    fireEvent.change(input, { target: { value: "git status" } });
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() =>
      expect(
        calls.some(
          (c) =>
            c.cmd === "pty_write" &&
            c.args?.session_id === "pty_test_1" &&
            c.args?.data === "git status\r\n",
        ),
      ).toBe(true),
    );

    fireEvent.click(screen.getByRole("button", { name: /Stop Shell/i }));
    await waitFor(() =>
      expect(calls.some((c) => c.cmd === "pty_close" && c.args?.session_id === "pty_test_1")).toBe(true),
    );
  });
});

// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

import { LocalTerminalDrawer } from "../src/views/local-terminal-drawer.tsx";
import { OPEN_LOCAL_FILE_EVENT, parseTerminalLineSegments } from "../src/workbench/terminal-themes.ts";

interface MockCall {
  cmd: string;
  args?: Record<string, unknown>;
}

function setupMockDesktop() {
  const calls: MockCall[] = [];
  const callbacks = new Map<number, (msg: unknown) => void>();
  let nextCbId = 1;
  let nextSessionId = 1;

  (window as unknown as { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__ = {
    transformCallback: (cb: (msg: unknown) => void) => {
      const id = nextCbId++;
      callbacks.set(id, cb);
      return id;
    },
    invoke: async (cmd: string, args?: Record<string, unknown>) => {
      calls.push({ cmd, args });
      if (cmd === "pty_spawn") {
        return `pty_test_${nextSessionId++}`;
      }
      return null;
    },
  };

  const emitChunk = (callbackId: number, sessionId: string, text: string) => {
    const cb = callbacks.get(callbackId);
    if (!cb) throw new Error(`Missing callback ${callbackId}`);
    const bytes = Array.from(new TextEncoder().encode(text));
    cb({ session_id: sessionId, data: bytes });
  };

  return { calls, emitChunk };
}

afterEach(() => {
  cleanup();
  window.localStorage.clear();
  delete (window as unknown as { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__;
  vi.restoreAllMocks();
});

describe("LocalTerminalDrawer v2", () => {
  it("starts a shell, sends a command on Enter, stops, and cleans up via Tauri IPC", async () => {
    const { calls } = setupMockDesktop();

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

  it("supports multiple shell tabs rooted to cwd and closes individual shells cleanly", async () => {
    const { calls } = setupMockDesktop();

    const { unmount } = render(<LocalTerminalDrawer cwd="D:/repos/demo" />);
    fireEvent.click(screen.getByRole("button", { name: /Start Shell/i }));
    await screen.findByLabelText("Local terminal command");

    fireEvent.click(screen.getByRole("button", { name: "New shell tab" }));
    await waitFor(() =>
      expect(calls.filter((c) => c.cmd === "pty_spawn").length).toBe(2),
    );
    expect(
      calls.filter((c) => c.cmd === "pty_spawn").every((c) => c.args?.cwd === "D:/repos/demo"),
    ).toBe(true);

    expect(screen.getByRole("tab", { name: "Shell 1" })).toBeTruthy();
    expect(screen.getByRole("tab", { name: "Shell 2" }).getAttribute("aria-selected")).toBe("true");

    const input = await screen.findByLabelText("Local terminal command");
    fireEvent.change(input, { target: { value: "ls" } });
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() =>
      expect(
        calls.some(
          (c) => c.cmd === "pty_write" && c.args?.session_id === "pty_test_2" && c.args?.data === "ls\r\n",
        ),
      ).toBe(true),
    );

    fireEvent.click(screen.getByRole("button", { name: "Close Shell 2" }));
    await waitFor(() =>
      expect(calls.some((c) => c.cmd === "pty_close" && c.args?.session_id === "pty_test_2")).toBe(true),
    );
    expect(screen.queryByRole("tab", { name: "Shell 2" })).toBeNull();
    expect(screen.getByRole("tab", { name: "Shell 1" }).getAttribute("aria-selected")).toBe("true");

    unmount();
    await waitFor(() =>
      expect(calls.some((c) => c.cmd === "pty_close" && c.args?.session_id === "pty_test_1")).toBe(true),
    );
  });

  it("renders safe clickable file:line references and dispatches loom:open-local-file", async () => {
    const { emitChunk } = setupMockDesktop();
    const events: Array<{ path: string; line?: number }> = [];
    const listener = (ev: Event) => {
      events.push((ev as CustomEvent<{ path: string; line?: number }>).detail);
    };
    window.addEventListener(OPEN_LOCAL_FILE_EVENT, listener);

    try {
      render(<LocalTerminalDrawer cwd="D:/repos/demo" />);
      fireEvent.click(screen.getByRole("button", { name: /Start Shell/i }));
      await screen.findByLabelText("Local terminal command");

      act(() => {
        emitChunk(1, "pty_test_1", "Error in src/app.tsx:42\nAlso see foo.py:12:5\n");
      });

      const firstBtn = await screen.findByRole("button", { name: "Open src/app.tsx at line 42" });
      const secondBtn = await screen.findByRole("button", { name: "Open foo.py at line 12" });

      fireEvent.click(firstBtn);
      fireEvent.click(secondBtn);

      expect(events).toEqual([
        { path: "src/app.tsx", line: 42 },
        { path: "foo.py", line: 12 },
      ]);
    } finally {
      window.removeEventListener(OPEN_LOCAL_FILE_EVENT, listener);
    }
  });

  it("ignores unsafe paths, URLs, and non-file timestamps when parsing references", () => {
    const samples = [
      "Visit https://example.com/app.tsx:42 for docs",
      "Blocked ../secret.py:4 and /etc/passwd:1",
      "Listening on localhost:8080 at 12:34:56",
      "Zero line src/app.tsx:0 is ignored",
    ];
    for (const sample of samples) {
      const segments = parseTerminalLineSegments(sample);
      expect(segments.some((s) => s.kind === "file-ref")).toBe(false);
    }
  });

  it("keeps theme selector, font size controls, clear, and copy output working", async () => {
    const { emitChunk } = setupMockDesktop();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
    });

    render(<LocalTerminalDrawer cwd="D:/repos/demo" />);

    const themeSelect = screen.getByLabelText("Select terminal theme") as HTMLSelectElement;
    expect(themeSelect.options.length).toBe(5);
    fireEvent.change(themeSelect, { target: { value: "dracula" } });
    expect(themeSelect.value).toBe("dracula");

    fireEvent.click(screen.getByRole("button", { name: "Increase terminal font size" }));
    expect(screen.getByText("14px")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Decrease terminal font size" }));
    expect(screen.getByText("13px")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /Start Shell/i }));
    await screen.findByLabelText("Local terminal command");

    act(() => {
      emitChunk(1, "pty_test_1", "hello terminal\n");
    });

    await screen.findByText(/hello terminal/);
    fireEvent.click(screen.getByRole("button", { name: "Copy terminal output" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith("hello terminal\n"));

    fireEvent.click(screen.getByRole("button", { name: "Clear terminal output" }));
    await screen.findByText("Shell ready. Type a command below.");
  });
});

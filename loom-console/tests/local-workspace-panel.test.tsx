// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

vi.mock("@monaco-editor/react", () => ({
  default: ({ path, value, onChange }: { path?: string; value?: string; onChange?: (v: string) => void }) => (
    <textarea
      aria-label={`Monaco ${path || "editor"}`}
      value={value}
      onChange={(e) => onChange?.(e.target.value)}
    />
  ),
  DiffEditor: () => null,
  loader: { config: vi.fn() },
}));

import { LocalWorkspacePanel } from "../src/views/local-workspace-panel.tsx";

afterEach(() => {
  cleanup();
  delete (window as unknown as { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__;
  vi.restoreAllMocks();
});

describe("LocalWorkspacePanel (zero-Docker offline IDE)", () => {
  it("opens a local folder, lists entries, reads a file, edits, and saves via Tauri IPC", async () => {
    const calls: Array<{ cmd: string; args?: Record<string, unknown> }> = [];
    (window as unknown as { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__ = {
      invoke: async (cmd: string, args?: Record<string, unknown>) => {
        calls.push({ cmd, args });
        if (cmd === "local_state_load") return { recent_workspaces: [], open_tabs: {}, active_theme: "", layout: { left_width: 260, right_width: 380, bottom_height: 240 }, preferences: {} };
        if (cmd === "workspace_pick_folder") return "D:/repos/demo";
        if (cmd === "local_workspace_add_recent") return ["D:/repos/demo"];
        if (cmd === "workspace_list_dir") return [{ name: "README.md", path: "README.md", is_dir: false }];
        if (cmd === "workspace_read_file") return { path: "README.md", content: "# Hello" };
        if (cmd === "workspace_write_file") return null;
        return null;
      },
    };

    render(<LocalWorkspacePanel onRegisterProject={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /Open Local Folder/i }));

    await waitFor(() => expect(screen.getByText("README.md")).toBeTruthy());
    fireEvent.click(screen.getByText("README.md"));

    const editor = await screen.findByLabelText("Monaco README.md");
    expect((editor as HTMLTextAreaElement).value).toBe("# Hello");

    fireEvent.change(editor, { target: { value: "# Updated" } });
    fireEvent.click(screen.getByRole("button", { name: /^Save$/i }));

    await waitFor(() =>
      expect(calls.some((c) => c.cmd === "workspace_write_file" && c.args?.content === "# Updated")).toBe(true),
    );
  });
});

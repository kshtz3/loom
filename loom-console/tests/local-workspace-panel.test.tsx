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

  it("creates a file, creates a folder, and deletes an entry via Tauri IPC", async () => {
    const calls: Array<{ cmd: string; args?: Record<string, unknown> }> = [];
    (window as unknown as { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__ = {
      invoke: async (cmd: string, args?: Record<string, unknown>) => {
        calls.push({ cmd, args });
        if (cmd === "local_state_load") return { recent_workspaces: ["D:/repos/demo"], open_tabs: {}, active_theme: "", layout: { left_width: 260, right_width: 380, bottom_height: 240 }, preferences: {} };
        if (cmd === "local_workspace_add_recent") return ["D:/repos/demo"];
        if (cmd === "workspace_list_dir") return [{ name: "notes.txt", path: "notes.txt", is_dir: false }];
        if (cmd === "workspace_create_entry") return null;
        if (cmd === "workspace_rename_entry") return null;
        if (cmd === "workspace_delete_entry") return null;
        return null;
      },
    };

    render(<LocalWorkspacePanel onRegisterProject={vi.fn()} />);
    await waitFor(() => expect(screen.getByText("D:/repos/demo")).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: /^Open$/i }));

    await waitFor(() => expect(screen.getByText("notes.txt")).toBeTruthy());

    const input = screen.getByLabelText("New file or folder name");
    fireEvent.change(input, { target: { value: "todo.md" } });
    fireEvent.click(screen.getByRole("button", { name: /^File$/i }));
    await waitFor(() =>
      expect(calls.some((c) => c.cmd === "workspace_create_entry" && c.args?.rel_path === "todo.md" && c.args?.is_dir === false)).toBe(true),
    );

    fireEvent.change(input, { target: { value: "docs" } });
    fireEvent.click(screen.getByRole("button", { name: /^Folder$/i }));
    await waitFor(() =>
      expect(calls.some((c) => c.cmd === "workspace_create_entry" && c.args?.rel_path === "docs" && c.args?.is_dir === true)).toBe(true),
    );

    fireEvent.change(input, { target: { value: "renamed.txt" } });
    fireEvent.click(screen.getByRole("button", { name: "Rename notes.txt" }));
    await waitFor(() =>
      expect(calls.some((c) => c.cmd === "workspace_rename_entry" && c.args?.old_rel_path === "notes.txt" && c.args?.new_rel_path === "renamed.txt")).toBe(true),
    );

    fireEvent.click(screen.getByRole("button", { name: "Delete notes.txt" }));
    await waitFor(() =>
      expect(calls.some((c) => c.cmd === "workspace_delete_entry" && c.args?.rel_path === "notes.txt")).toBe(true),
    );
  });
});

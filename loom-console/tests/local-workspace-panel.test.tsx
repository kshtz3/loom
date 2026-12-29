// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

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

  it("supports multiple open tabs, switching, closing, and Ctrl+S saving", async () => {
    const calls: Array<{ cmd: string; args?: Record<string, unknown> }> = [];
    (window as unknown as { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__ = {
      invoke: async (cmd: string, args?: Record<string, unknown>) => {
        calls.push({ cmd, args });
        if (cmd === "local_state_load") return { recent_workspaces: ["D:/repos/demo"], open_tabs: {}, active_theme: "", layout: { left_width: 260, right_width: 380, bottom_height: 240 }, preferences: {} };
        if (cmd === "local_workspace_add_recent") return ["D:/repos/demo"];
        if (cmd === "workspace_list_dir") return [
          { name: "a.ts", path: "a.ts", is_dir: false },
          { name: "b.ts", path: "b.ts", is_dir: false },
        ];
        if (cmd === "workspace_read_file") {
          return { path: String(args?.rel_path), content: args?.rel_path === "a.ts" ? "const a = 1;" : "const b = 2;" };
        }
        if (cmd === "workspace_write_file") return null;
        return null;
      },
    };

    render(<LocalWorkspacePanel onRegisterProject={vi.fn()} />);
    await waitFor(() => expect(screen.getByText("D:/repos/demo")).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: /^Open$/i }));
    await waitFor(() => expect(screen.getByText("a.ts")).toBeTruthy());

    fireEvent.click(screen.getByText("a.ts"));
    const editorA = await screen.findByLabelText("Monaco a.ts");
    expect((editorA as HTMLTextAreaElement).value).toBe("const a = 1;");

    fireEvent.click(screen.getByText("b.ts"));
    const editorB = await screen.findByLabelText("Monaco b.ts");
    expect((editorB as HTMLTextAreaElement).value).toBe("const b = 2;");

    fireEvent.change(editorB, { target: { value: "const b = 99;" } });
    fireEvent.keyDown(window, { key: "s", ctrlKey: true });
    await waitFor(() =>
      expect(calls.some((c) => c.cmd === "workspace_write_file" && c.args?.rel_path === "b.ts" && c.args?.content === "const b = 99;")).toBe(true),
    );

    fireEvent.click(screen.getByRole("button", { name: "Close b.ts" }));
    expect(await screen.findByLabelText("Monaco a.ts")).toBeTruthy();
  });

  it("restores saved open_tabs per workspace and persists changes plus Ctrl+W close", async () => {
    const calls: Array<{ cmd: string; args?: Record<string, unknown> }> = [];
    (window as unknown as { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__ = {
      invoke: async (cmd: string, args?: Record<string, unknown>) => {
        calls.push({ cmd, args });
        if (cmd === "local_state_load") {
          return {
            recent_workspaces: ["D:/repos/demo"],
            open_tabs: { "D:/repos/demo": ["restored.ts"] },
            active_theme: "",
            layout: { left_width: 260, right_width: 380, bottom_height: 240 },
            preferences: {},
          };
        }
        if (cmd === "local_state_save") return args?.state ?? null;
        if (cmd === "local_workspace_add_recent") return ["D:/repos/demo"];
        if (cmd === "workspace_list_dir") return [{ name: "restored.ts", path: "restored.ts", is_dir: false }];
        if (cmd === "workspace_read_file") return { path: "restored.ts", content: "export const ok = true;" };
        return null;
      },
    };

    render(<LocalWorkspacePanel onRegisterProject={vi.fn()} />);
    await waitFor(() => expect(screen.getByText("D:/repos/demo")).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: /^Open$/i }));

    const restored = await screen.findByLabelText("Monaco restored.ts");
    expect((restored as HTMLTextAreaElement).value).toBe("export const ok = true;");

    fireEvent.keyDown(window, { key: "w", ctrlKey: true });
    await waitFor(() =>
      expect(
        calls.some((c) => {
          if (c.cmd !== "local_state_save") return false;
          const st = c.args?.state as { open_tabs?: Record<string, string[]> } | undefined;
          return Array.isArray(st?.open_tabs?.["D:/repos/demo"]) && st.open_tabs["D:/repos/demo"].length === 0;
        }),
      ).toBe(true),
    );
  });

  it("displays local Git branch badge and filters explorer entries", async () => {
    (window as unknown as { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__ = {
      invoke: async (cmd: string) => {
        if (cmd === "local_state_load") {
          return {
            recent_workspaces: ["D:/repos/demo"],
            open_tabs: {},
            active_theme: "",
            layout: { left_width: 260, right_width: 380, bottom_height: 240 },
            preferences: {},
          };
        }
        if (cmd === "local_workspace_add_recent") return ["D:/repos/demo"];
        if (cmd === "workspace_git_status") {
          return { is_repo: true, branch: "master", changes: [{ status: "M", path: "alpha.ts" }] };
        }
        if (cmd === "workspace_git_diff") {
          return "diff --git a/alpha.ts b/alpha.ts\n+export const changed = 1;";
        }
        if (cmd === "workspace_list_dir") {
          return [
            { name: "alpha.ts", path: "alpha.ts", is_dir: false },
            { name: "beta.md", path: "beta.md", is_dir: false },
          ];
        }
        return null;
      },
    };

    render(<LocalWorkspacePanel onRegisterProject={vi.fn()} />);
    await waitFor(() => expect(screen.getByText("D:/repos/demo")).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: /^Open$/i }));

    await waitFor(() => expect(screen.getByText(/master \(1\)/i)).toBeTruthy());
    expect(screen.getByText("alpha.ts")).toBeTruthy();
    expect(screen.getByText("beta.md")).toBeTruthy();

    fireEvent.change(screen.getByLabelText("Filter files"), { target: { value: "alpha" } });
    expect(screen.getByText("alpha.ts")).toBeTruthy();
    expect(screen.queryByText("beta.md")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: /^Diff$/i }));
    const diffPane = await screen.findByLabelText("Local Git Diff");
    expect(diffPane.textContent).toContain("export const changed = 1;");
  });

  it("opens right-click context menu, shortcuts panel, and persisted IDE settings", async () => {
    const calls: Array<{ cmd: string; args?: Record<string, unknown> }> = [];
    (window as unknown as { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__ = {
      invoke: async (cmd: string, args?: Record<string, unknown>) => {
        calls.push({ cmd, args });
        if (cmd === "local_state_load") {
          return {
            recent_workspaces: ["D:/repos/demo"],
            open_tabs: {},
            active_theme: "",
            layout: { left_width: 260, right_width: 380, bottom_height: 240 },
            preferences: {},
          };
        }
        if (cmd === "local_state_save") return args?.state ?? null;
        if (cmd === "local_workspace_add_recent") return ["D:/repos/demo"];
        if (cmd === "workspace_list_dir") return [{ name: "main.ts", path: "main.ts", is_dir: false }];
        if (cmd === "workspace_git_status") return { is_repo: false, branch: "", changes: [] };
        return null;
      },
    };

    render(<LocalWorkspacePanel onRegisterProject={vi.fn()} />);
    await waitFor(() => expect(screen.getByText("D:/repos/demo")).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: /^Open$/i }));
    const fileRow = await screen.findByText("main.ts");

    fireEvent.contextMenu(fileRow);
    expect(await screen.findByRole("menu", { name: "Explorer context menu" })).toBeTruthy();
    expect(screen.getByRole("menuitem", { name: "Copy Relative Path" })).toBeTruthy();
    fireEvent.click(screen.getByRole("menuitem", { name: "Refresh Explorer" }));

    fireEvent.keyDown(window, { key: "/", ctrlKey: true });
    expect(await screen.findByLabelText("Keyboard Shortcuts")).toBeTruthy();

    let settingsEventDetail: unknown = null;
    const onOpenSettings = (e: Event) => {
      settingsEventDetail = (e as CustomEvent).detail;
    };
    window.addEventListener("loom:open-settings", onOpenSettings);
    fireEvent.click(screen.getByRole("button", { name: "IDE Settings" }));
    window.removeEventListener("loom:open-settings", onOpenSettings);
    expect(settingsEventDetail).toEqual({ category: "workspace" });
    expect(calls.some((c) => c.cmd === "local_state_load")).toBe(true);
  });

  it("opens tab context menu to close other tabs and empty-explorer menu", async () => {
    (window as unknown as { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__ = {
      invoke: async (cmd: string, args?: Record<string, unknown>) => {
        if (cmd === "local_state_load") {
          return {
            recent_workspaces: ["D:/repos/demo"],
            open_tabs: {},
            active_theme: "",
            layout: { left_width: 260, right_width: 380, bottom_height: 240 },
            preferences: {},
          };
        }
        if (cmd === "local_workspace_add_recent") return ["D:/repos/demo"];
        if (cmd === "workspace_list_dir") {
          return [
            { name: "one.ts", path: "one.ts", is_dir: false },
            { name: "two.ts", path: "two.ts", is_dir: false },
          ];
        }
        if (cmd === "workspace_read_file") return { path: String(args?.rel_path), content: "export {};" };
        if (cmd === "workspace_git_status") return { is_repo: false, branch: "", changes: [] };
        return null;
      },
    };

    render(<LocalWorkspacePanel onRegisterProject={vi.fn()} />);
    await waitFor(() => expect(screen.getByText("D:/repos/demo")).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: /^Open$/i }));

    fireEvent.click(await screen.findByText("one.ts"));
    fireEvent.click(screen.getByText("two.ts"));

    const editorPane = screen.getByLabelText("Local File Editor");
    const tabOne = await within(editorPane).findByRole("button", { name: "one.ts" });
    fireEvent.contextMenu(tabOne);
    expect(await screen.findByRole("menuitem", { name: "Close Other Tabs" })).toBeTruthy();
    fireEvent.click(screen.getByRole("menuitem", { name: "Close Other Tabs" }));

    await waitFor(() => expect(screen.queryByRole("button", { name: "Close two.ts" })).toBeNull());
    expect(screen.getByRole("button", { name: "Close one.ts" })).toBeTruthy();
  });
});

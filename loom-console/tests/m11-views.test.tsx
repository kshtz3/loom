// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

const monacoMock = vi.hoisted(() => ({
  loaderConfig: vi.fn(),
  monacoObj: { editor: { create: vi.fn() }, __localBundle: true },
}));

vi.mock("monaco-editor", () => monacoMock.monacoObj);
vi.mock("@monaco-editor/react", () => ({
  default: ({ path, value, language }: { path?: string; value?: string; language?: string }) => (
    <div data-testid="monaco-editor" data-path={path} data-language={language}>
      {value}
    </div>
  ),
  DiffEditor: ({ original, modified, language }: { original?: string; modified?: string; language?: string }) => (
    <div data-testid="monaco-diff" data-language={language}>
      <span>{original}</span>
      <span>{modified}</span>
    </div>
  ),
  loader: { config: monacoMock.loaderConfig },
}));

import { setState } from "../src/core/store.ts";
import { AgentsView } from "../src/views/agents-view.tsx";
import { IdeWorkbenchView } from "../src/views/ide-workbench.tsx";
import { ProjectsView } from "../src/views/projects-view.tsx";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  setState({
    token: "",
    needsLogin: false,
    health: null,
    projects: [],
    projectId: "",
  });
});

function jsonResponse(data: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    text: async () => JSON.stringify({ ok: status < 400, data }),
  } as Response;
}

describe("M11 Console Views", () => {
  it("IdeWorkbenchView renders Conflicts tab, preserves read-only preview, and resolves conflicts", async () => {
    setState({
      projects: [{ id: "proj-1", name: "Loom", root_path: "/projects/loom" }],
      projectId: "proj-1",
    });

    const posts: { url: string; body: unknown }[] = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (init?.method === "POST") {
        posts.push({ url, body: init.body ? JSON.parse(String(init.body)) : null });
        return jsonResponse({ resolved: true });
      }
      if (url.includes("/git/conflicts")) {
        return jsonResponse({ conflicts: [{ path: "src/app.ts", status: "both modified" }] });
      }
      if (url.includes("/files?path=.")) {
        return jsonResponse({ entries: [{ name: "README.md", path: "README.md", is_dir: false }] });
      }
      if (url.includes("/git/diff")) {
        return jsonResponse({ diff: "" });
      }
      return jsonResponse([]);
    });
    vi.stubGlobal("fetch", fetchMock);

    const { container } = render(<IdeWorkbenchView />);

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Conflicts \(1\)/i })).toBeTruthy();
    });

    expect(screen.getByLabelText("Read-only file preview")).toBeTruthy();
    expect(container.innerHTML).not.toContain("style=");

    fireEvent.click(screen.getByRole("button", { name: /Conflicts \(1\)/i }));

    await waitFor(() => {
      expect(screen.getByText("src/app.ts")).toBeTruthy();
    });

    fireEvent.click(screen.getByRole("button", { name: "Accept Ours" }));
    await waitFor(() => {
      expect(posts).toHaveLength(1);
      expect((screen.getByRole("button", { name: "Accept Theirs" }) as HTMLButtonElement).disabled).toBe(false);
    });

    fireEvent.click(screen.getByRole("button", { name: "Accept Theirs" }));
    await waitFor(() => {
      expect(posts).toHaveLength(2);
      expect((screen.getByRole("button", { name: "Accept Both" }) as HTMLButtonElement).disabled).toBe(false);
    });

    fireEvent.click(screen.getByRole("button", { name: "Accept Both" }));
    await waitFor(() => {
      expect(posts).toHaveLength(3);
    });

    expect(posts[0]).toEqual({
      url: "/api/projects/proj-1/git/conflicts/resolve",
      body: { path: "src/app.ts", strategy: "ours" },
    });
    expect(posts[1]).toEqual({
      url: "/api/projects/proj-1/git/conflicts/resolve",
      body: { path: "src/app.ts", strategy: "theirs" },
    });
    expect(posts[2]).toEqual({
      url: "/api/projects/proj-1/git/conflicts/resolve",
      body: { path: "src/app.ts", strategy: "both" },
    });
  });

  it("ProjectsView triggers Sync .code-workspace and renders status feedback", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === "/api/projects/sync-workspace" && init?.method === "POST") {
        return jsonResponse({ synced: 2, message: "Synced 2 workspace folder(s)" });
      }
      if (url === "/api/projects") {
        return jsonResponse([{ id: "proj-1", name: "Loom", root_path: "/projects/loom" }]);
      }
      return jsonResponse([]);
    });
    vi.stubGlobal("fetch", fetchMock);

    const { container } = render(<ProjectsView />);

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Sync \.code-workspace/i })).toBeTruthy();
    });

    fireEvent.click(screen.getByRole("button", { name: /Sync \.code-workspace/i }));

    await waitFor(() => {
      expect(screen.getByRole("status").textContent).toContain("Synced 2 workspace folder(s)");
    });
    expect(container.innerHTML).not.toContain("style=");
  });

  it("AgentsView renders Swarm Topology & Workspace Throttle card with Pause/Resume toggles", async () => {
    const posts: { url: string; body: unknown }[] = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === "/api/swarms/throttle" && init?.method === "POST") {
        posts.push({ url, body: init.body ? JSON.parse(String(init.body)) : null });
        return jsonResponse({ ok: true });
      }
      if (url === "/api/swarms/topology") {
        return jsonResponse({
          workspaces: [
            { workspace_id: "ws-alpha", name: "Alpha", paused: false, active_agents: 3, max_concurrency: 4 },
            { workspace_id: "ws-beta", name: "Beta", paused: true, active_agents: 0, max_concurrency: 2 },
          ],
        });
      }
      if (url.startsWith("/api/agents")) {
        return jsonResponse([]);
      }
      return jsonResponse([]);
    });
    vi.stubGlobal("fetch", fetchMock);

    const { container } = render(<AgentsView />);

    await waitFor(() => {
      expect(screen.getByText("Swarm Topology & Workspace Throttle")).toBeTruthy();
      expect(screen.getByText("Alpha")).toBeTruthy();
      expect(screen.getByText("Beta")).toBeTruthy();
    });

    expect(container.innerHTML).not.toContain("style=");

    const pauseBtn = screen.getByRole("button", { name: "Pause" });
    const resumeBtn = screen.getByRole("button", { name: "Resume" });
    fireEvent.click(pauseBtn);
    fireEvent.click(resumeBtn);

    await waitFor(() => {
      expect(posts).toHaveLength(2);
    });

    expect(posts[0]).toEqual({
      url: "/api/swarms/throttle",
      body: { workspace_id: "ws-alpha", project_id: "ws-alpha", paused: true, action: "pause" },
    });
    expect(posts[1]).toEqual({
      url: "/api/swarms/throttle",
      body: { workspace_id: "ws-beta", project_id: "ws-beta", paused: false, action: "resume" },
    });
  });
});

// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getState, setState } from "../src/core/store.ts";
import { resetWorkbenchState, setLocalWorkspace } from "../src/core/workbench-store.ts";
import { CommandCenterView } from "../src/views/command-center.tsx";

function reply(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function makeSummary(overrides: Record<string, unknown> = {}) {
  return {
    generated_at: "2026-12-23T12:00:00Z",
    projects: { count: 0 },
    active_runs: { count: 0, items: [] },
    agent_map: [],
    pending_approvals: 0,
    failed_executions: { count: 0, items: [] },
    container_health: { by_status: {}, unreachable_projects: 0 },
    usage: { calls: 0, input_tokens: 0, output_tokens: 0, cost_cents: 0 },
    recent_commits: [],
    recent_screenshots: [],
    daily_brief: { closed: 0, stalled_agents: 0, pending_approvals: 0 },
    ...overrides,
  };
}

beforeEach(() => {
  window.location.hash = "#/command";
  resetWorkbenchState();
  setState({
    token: "tok",
    needsLogin: false,
    projectId: "",
    projects: [],
    health: null,
    sseConnected: false,
    liveEvents: [],
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("IDE Welcome Home (CommandCenterView)", () => {
  it("renders hero start actions and dispatches aide:open-folder and route navigations", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => reply({ ok: true, data: makeSummary() })));
    const onOpenFolder = vi.fn();
    window.addEventListener("aide:open-folder", onOpenFolder);

    render(<CommandCenterView />);
    await waitFor(() => expect(screen.getByText("Welcome to AIDE IDE")).toBeTruthy());

    const startActions = within(screen.getByRole("group", { name: "Start actions" }));
    fireEvent.click(startActions.getByRole("button", { name: /Open Local Folder/i }));
    await waitFor(() => expect(onOpenFolder).toHaveBeenCalledTimes(1));

    fireEvent.click(startActions.getByRole("button", { name: /New Workspace/i }));
    expect(window.location.hash).toBe("#/projects");

    fireEvent.click(startActions.getByRole("button", { name: /Connect AI Provider/i }));
    expect(window.location.hash).toBe("#/governance?tab=cells");

    fireEvent.click(startActions.getByRole("button", { name: /Launch Mission/i }));
    expect(window.location.hash).toBe("#/projects");

    window.removeEventListener("aide:open-folder", onOpenFolder);
  });

  it("shows pending setup items dynamically when workspace and runtime are missing", async () => {
    setState({ health: { status: "ok", db: true, ollama: false, runners_online: 0 } });
    vi.stubGlobal("fetch", vi.fn(async () => reply({ ok: true, data: makeSummary() })));

    const { container } = render(<CommandCenterView />);
    await waitFor(() => expect(screen.getByText("No workspace opened yet")).toBeTruthy());

    expect(screen.getByText("No local runner or provider ready")).toBeTruthy();
    expect(screen.getByText("No agents registered yet")).toBeTruthy();
    expect(screen.getByText("2 / 5 ready")).toBeTruthy();
    expect(container.innerHTML).not.toContain("style=");

    fireEvent.click(screen.getByRole("button", { name: "Connect Provider" }));
    expect(window.location.hash).toBe("#/governance?tab=cells");
  });

  it("flags pending approvals and degraded containers in setup checks and notices", async () => {
    setState({
      projectId: "p1",
      projects: [{ id: "p1", name: "Alpha", root_path: "/work/alpha" }],
      health: { status: "ok", db: true, ollama: true, runners_online: 1 },
    });
    const summary = makeSummary({
      pending_approvals: 3,
      container_health: { by_status: { running: 1, exited: 2 }, unreachable_projects: 1 },
    });
    vi.stubGlobal("fetch", vi.fn(async () => reply({ ok: true, data: summary })));

    render(<CommandCenterView />);
    await waitFor(() => expect(screen.getByText(/3 pending approval/)).toBeTruthy());
    expect(screen.getByText("Supervisor sign-offs waiting")).toBeTruthy();
    expect(screen.getByText("Sandbox containers need attention")).toBeTruthy();
    expect(screen.getByText(/Container health degraded/)).toBeTruthy();
    expect(screen.getByText("Attention needed")).toBeTruthy();
  });

  it("shows all ready when workspace, runtime, agent, approvals, and containers are healthy", async () => {
    setState({
      projectId: "proj-1",
      projects: [{ id: "proj-1", name: "Core Engine", root_path: "/srv/core" }],
      health: { status: "ok", db: true, ollama: true, runners_online: 2 },
      sseConnected: true,
    });
    const summary = makeSummary({
      projects: { count: 1 },
      agent_map: [{ agent_id: "a1", name: "worker-1", role_id: "dev", project_id: "proj-1", state: "connected", worktree: null }],
      container_health: { by_status: { running: 2 }, unreachable_projects: 0 },
    });
    vi.stubGlobal("fetch", vi.fn(async () => reply({ ok: true, data: summary })));

    render(<CommandCenterView />);
    await waitFor(() => expect(screen.getByText("All ready")).toBeTruthy());
    expect(screen.getByText("Workspace ready")).toBeTruthy();
    expect(screen.getByText("Runtime connected")).toBeTruthy();
    expect(screen.getByText("Agent fleet registered")).toBeTruthy();
    expect(screen.getByText("Live stream connected")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /Launch Mission/i }));
    expect(window.location.hash).toBe("#/projects/proj-1");
  });

  it("switches active workspace and navigates when clicking a recent workspace", async () => {
    setLocalWorkspace("/local/notes", "notes");
    setState({
      projectId: "p1",
      projects: [
        { id: "p1", name: "Alpha", root_path: "/work/alpha" },
        { id: "p2", name: "Beta Workspace", root_path: "/work/beta" },
      ],
    });
    vi.stubGlobal("fetch", vi.fn(async () => reply({ ok: true, data: makeSummary({ projects: { count: 2 } }) })));

    render(<CommandCenterView />);
    await waitFor(() => expect(screen.getByText("Beta Workspace")).toBeTruthy());
    expect(screen.getByText("notes")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /Beta Workspace/i }));
    expect(getState().projectId).toBe("p2");
    expect(window.location.hash).toBe("#/projects/p2");
  });

  it("toggles the full telemetry section cleanly without inline styles", async () => {
    setState({
      projectId: "p1",
      projects: [{ id: "p1", name: "Alpha", root_path: "/work/alpha" }],
    });
    const summary = makeSummary({
      projects: { count: 1 },
      active_runs: { count: 1, items: [{ id: "run-123456", task_id: "t1", project_id: "p1", status: "running" }] },
      agent_map: [{ agent_id: "a1", name: "worker-alpha", role_id: "backend", project_id: "p1", state: "running", worktree: { task_id: "t1", branch: "task/t1" } }],
      failed_executions: { count: 1, items: [{ id: "fail-9", project_id: "p1", error: "timeout" }] },
      recent_commits: [{ sha: "abcdef123456", subject: "Polish home screen", author: "dev", timestamp: "2026-12-23T11:55:00Z", project_id: "p1" }],
      recent_screenshots: [{ id: "shot-1", project_id: "p1", source: "verify", created_at: "2026-12-23T11:58:00Z" }],
      daily_brief: { closed: 3, stalled_agents: 0, pending_approvals: 0 },
    });
    vi.stubGlobal("fetch", vi.fn(async () => reply({ ok: true, data: summary })));

    const { container } = render(<CommandCenterView />);
    await waitFor(() => expect(screen.getByText("worker-alpha")).toBeTruthy());

    const toggle = screen.getByRole("button", { name: /Show Full Telemetry/i });
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(container.querySelector("#ide-full-telemetry")).toBeNull();
    expect(container.innerHTML).not.toContain("style=");

    fireEvent.click(toggle);
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    expect(screen.getByRole("button", { name: /Hide Full Telemetry/i })).toBeTruthy();
    expect(container.querySelector("#ide-full-telemetry")).toBeTruthy();
    expect(screen.getByText("Parallel Agent Map")).toBeTruthy();
    expect(screen.getByText("Daily Brief")).toBeTruthy();
    expect(screen.getByText("Polish home screen", { selector: ".feed-text" })).toBeTruthy();
    expect(container.innerHTML).not.toContain("style=");

    fireEvent.click(screen.getByRole("button", { name: /Hide Full Telemetry/i }));
    expect(container.querySelector("#ide-full-telemetry")).toBeNull();
  });
});

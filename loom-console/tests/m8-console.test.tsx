// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api } from "../src/core/api-client.ts";
import { setState } from "../src/core/store.ts";
import { CommandCenterView, normalizeSummary } from "../src/views/command-center.tsx";
import { GitWorkbenchView } from "../src/views/git-workbench.tsx";
import { TasksBoardView } from "../src/views/tasks-board.tsx";
import { DiffViewer, parseUnifiedDiff, toSplitRows } from "../src/ui/diff-viewer.tsx";

function reply(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

const SAMPLE = [
  "diff --git a/a.txt b/a.txt",
  "index 111..222 100644",
  "--- a/a.txt",
  "+++ b/a.txt",
  "@@ -1,3 +1,3 @@",
  " keep",
  "-old line",
  "+new line",
  " tail",
].join("\n");

beforeEach(() => {
  setState({ token: "tok", needsLogin: false, projectId: "p1", projects: [{ id: "p1", name: "Alpha", root_path: "/a" }], liveEvents: [] });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("api-client structured errors", () => {
  it("keeps the code of a refused request", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => reply({ data: null, error: { code: "missing_evidence", message: "no proof" } }, 409)));
    const err = await api.patch("/api/tasks/t/transition", { status: "done" }).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).code).toBe("missing_evidence");
    expect((err as ApiError).status).toBe(409);
  });

  it("returns the payload of a success envelope", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => reply({ ok: true, data: { n: 1 } })));
    expect(await api.get("/x")).toEqual({ n: 1 });
  });
});

describe("diff viewer", () => {
  it("numbers lines on both sides", () => {
    const rows = parseUnifiedDiff(SAMPLE);
    const del = rows.find((r) => r.kind === "del");
    const add = rows.find((r) => r.kind === "add");
    expect(del).toMatchObject({ oldNo: 2, newNo: null, text: "old line" });
    expect(add).toMatchObject({ oldNo: null, newNo: 2, text: "new line" });
  });

  it("pairs a deletion with the addition that follows it in split mode", () => {
    const split = toSplitRows(parseUnifiedDiff(SAMPLE));
    const pair = split.find((s) => s.left?.kind === "del");
    expect(pair?.right?.text).toBe("new line");
  });

  it("shows the empty label and switches layout without inline styles", () => {
    const { container, rerender } = render(<DiffViewer diff="" emptyLabel="Nothing here" />);
    expect(screen.getByText("Nothing here")).toBeTruthy();
    rerender(<DiffViewer diff={SAMPLE} />);
    fireEvent.click(screen.getByRole("button", { name: "Split" }));
    expect(container.querySelector(".diff-split-row")).toBeTruthy();
    expect(container.innerHTML).not.toContain("style=");
  });
});

describe("Command Center", () => {
  it("normalizes missing sections", () => {
    expect(normalizeSummary(undefined).agent_map).toEqual([]);
    expect(normalizeSummary([] as never).active_runs.count).toBe(0);
  });

  it("renders the aggregated summary", async () => {
    const summary = {
      generated_at: "2025-01-01T00:00:00Z",
      projects: { count: 1 },
      active_runs: { count: 1, items: [{ id: "run-1", task_id: "t1", project_id: "p1", status: "running" }] },
      agent_map: [{ agent_id: "a1", name: "backend-1", role_id: "backend", project_id: "p1", state: "connected", worktree: { task_id: "t1", branch: "task/t1" } }],
      pending_approvals: 2,
      failed_executions: { count: 1, items: [{ id: "run-9", project_id: "p1", error: "boom" }] },
      container_health: { by_status: { running: 1, exited: 1 }, unreachable_projects: 0 },
      usage: { calls: 3, input_tokens: 100, output_tokens: 50, cost_cents: 125 },
      recent_commits: [{ sha: "abcdef123456", subject: "Add feature", author: "x", timestamp: "2025-01-01T00:00:00Z", project_id: "p1" }],
      recent_screenshots: [],
      daily_brief: { closed: 4, stalled_agents: 0, pending_approvals: 2 },
    };
    vi.stubGlobal("fetch", vi.fn(async () => reply({ ok: true, data: summary })));
    const { container } = render(<CommandCenterView />);
    await waitFor(() => expect(screen.getByText("backend-1")).toBeTruthy());
    expect(screen.getByText(/2 pending approval/)).toBeTruthy();
    expect(screen.getByText("$1.25")).toBeTruthy();
    expect(screen.getByText("Add feature")).toBeTruthy();
    expect(screen.getByText(/Container health degraded/)).toBeTruthy();
    expect(container.innerHTML).not.toContain("style=");
  });
});

describe("Kanban board", () => {
  it("shows the structured refusal code when a transition is rejected", async () => {
    const task = { id: "t1", project_id: "p1", title: "Ship it", status: "verifying" };
    const detail = { ...task, dependencies: [], subtasks: [], parent: null, mission: null, evidence: [], gates: [], missing_criteria: ["ac-1"], git: { branch: "task/t1", head_commit: null, base_commit: null }, screenshots: [], messages: [] };
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (init?.method === "PATCH") return reply({ data: null, error: { code: "missing_evidence", message: "criteria open" } }, 409);
      if (url === "/api/tasks/t1") return reply({ ok: true, data: detail });
      return reply({ ok: true, data: [task] });
    }));
    render(<TasksBoardView />);
    fireEvent.click(await screen.findByText("Ship it"));
    await waitFor(() => expect(screen.getByText(/Missing: ac-1/)).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: "done" }));
    const banner = await screen.findByRole("alert");
    expect(banner.textContent).toContain("missing_evidence");
  });
});

describe("Git workbench", () => {
  it("stages the selected file", async () => {
    const calls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      calls.push(`${init?.method || "GET"} ${url}`);
      if (url.endsWith("/git/status")) return reply({ ok: true, data: { branch: "main", staged: [], unstaged: ["a.txt"], untracked: [] } });
      if (url.endsWith("/git/branches")) return reply({ ok: true, data: { current: "main", branches: [{ name: "main", current: true }] } });
      if (url.includes("/git/commits")) return reply({ ok: true, data: [] });
      if (url.endsWith("/git/diff")) return reply({ ok: true, data: { diff: SAMPLE } });
      if (url.endsWith("/git/conflicts")) return reply({ ok: true, data: { conflicts: [] } });
      return reply({ ok: true, data: {} });
    }));
    render(<GitWorkbenchView />);
    fireEvent.click(await screen.findByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: "Stage selected" }));
    await waitFor(() => expect(calls).toContain("POST /api/projects/p1/git/stage"));
    expect(screen.getByText("+new line")).toBeTruthy();
  });
});

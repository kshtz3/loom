// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import * as apiClient from "../src/core/api-client.ts";
import { setState, stopEventStream } from "../src/core/store.ts";
import { parseHash, ROUTES } from "../src/routes.ts";
import { App } from "../src/app.tsx";
import { TrajectoryPanel } from "../src/ui/trajectory-panel.tsx";
import { ApprovalsView } from "../src/views/approvals-view.tsx";
import { GovernanceView } from "../src/views/governance-view.tsx";
import { OrchestratorView } from "../src/views/orchestrator-view.tsx";
import { ProjectsView } from "../src/views/projects-view.tsx";

afterEach(() => {
  cleanup();
  stopEventStream();
  vi.restoreAllMocks();
  setState({
    token: "",
    needsLogin: false,
    health: null,
    projects: [],
    projectId: "",
    sseConnected: false,
    liveEvents: [],
  });
});

function jsonOk(data: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    text: async () => JSON.stringify(data),
  } as Response;
}

describe("4-Surface Blueprint Navigation & Project Autopilot", () => {
  it("parses /projects/:id param and retires /ide from primary nav", () => {
    expect(parseHash("#/projects/proj-alpha")).toEqual({
      path: "/projects",
      param: "proj-alpha",
      query: new URLSearchParams(),
    });
    const ideRoute = ROUTES.find((r) => r.path === "/ide");
    expect(ideRoute?.nav).toBe(false);
  });

  it("renders ProjectAutopilotView when ProjectsView receives projectId param", async () => {
    setState({
      projects: [{ id: "proj-alpha", name: "Alpha Service", root_path: "/projects/alpha" }],
      projectId: "proj-alpha",
    });

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/api/projects/proj-alpha") {
        return jsonOk({
          id: "proj-alpha",
          name: "Alpha Service",
          root_path: "/projects/alpha",
          status: "active",
          autonomy_mode: "supervised_autonomous",
        });
      }
      if (url.includes("/git/diff")) {
        return jsonOk({ diff: "+ added autopilot cockpit" });
      }
      if (url.includes("/git/conflicts")) {
        return jsonOk({ conflicts: [] });
      }
      if (url.includes("/files?")) {
        return jsonOk({ entries: [{ name: "README.md", path: "README.md", is_dir: false }] });
      }
      if (url.includes("/loop/status")) {
        return jsonOk({ status: "running", phase: "execute", phases_completed: ["understand", "plan"] });
      }
      return jsonOk([]);
    });
    vi.stubGlobal("fetch", fetchMock);

    const { container } = render(<ProjectsView projectId="proj-alpha" />);

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Alpha Service" })).toBeTruthy();
      expect(screen.getByRole("button", { name: /Artifact & Diff Inspector/i })).toBeTruthy();
    });
    expect(container.innerHTML).not.toContain("style=");
  });
});

describe("ApprovalsView Risk-Tiered Inbox", () => {
  it("renders pending approval, diff context, and submits Approve / Request Changes / Reject", async () => {
    const posts: { url: string; body: unknown }[] = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (init?.method === "POST") {
        posts.push({ url, body: init.body ? JSON.parse(String(init.body)) : null });
        return jsonOk({ decision: "granted" });
      }
      if (url.startsWith("/api/approvals")) {
        return jsonOk([
          {
            id: "ap-1",
            project_id: "proj-1",
            task_id: "tk-1",
            operation: "migration_apply",
            target: "alembic/versions/004_cells.py",
            risk_class: "high",
            status: "pending",
            requested_by: "database-engineer",
            reason: "Add credential_cells table",
            requested_at: new Date().toISOString(),
          },
        ]);
      }
      if (url.includes("/git/diff")) {
        return jsonOk({ diff: "--- a/004.py\n+++ b/004.py\n+CREATE TABLE cells" });
      }
      if (url.includes("/evidence")) {
        return jsonOk([
          {
            id: "ev-1",
            acceptance_criterion_id: "AC-1",
            evidence_type: "pytest",
            checksum: "abcdef1234567890",
            creator: "test-engineer",
          },
        ]);
      }
      return jsonOk([]);
    });
    vi.stubGlobal("fetch", fetchMock);

    const { container } = render(<ApprovalsView />);

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /migration_apply -> alembic\/versions\/004_cells\.py/i })).toBeTruthy();
      expect(screen.getByText(/\+CREATE TABLE cells/i)).toBeTruthy();
      expect(screen.getByText(/AC-1 \(pytest\)/i)).toBeTruthy();
    });
    expect(container.innerHTML).not.toContain("style=");

    const noteInput = screen.getByLabelText(/Supervisor Decision Note/i);
    fireEvent.change(noteInput, { target: { value: "Verified linear migration head" } });

    fireEvent.click(screen.getByRole("button", { name: /^Approve$/i }));
    await waitFor(() => {
      expect(posts[0]).toEqual({
        url: "/api/approvals/ap-1/decide",
        body: { decision: "grant", reason: "Verified linear migration head" },
      });
    });

    fireEvent.click(screen.getByRole("button", { name: /^Request Changes$/i }));
    await waitFor(() => {
      expect(posts[1]).toEqual({
        url: "/api/approvals/ap-1/decide",
        body: { decision: "deny", reason: "Changes requested by supervisor" },
      });
    });

    fireEvent.click(screen.getByRole("button", { name: /^Reject$/i }));
    await waitFor(() => {
      expect(posts[2]).toEqual({
        url: "/api/approvals/ap-1/decide",
        body: { decision: "deny", reason: "Rejected by supervisor" },
      });
    });
  });
});

describe("GovernanceView Tabbed Hub", () => {
  it("renders Credential Cells, Skills & Rulebooks, 13 SDLC Roles, Scheduler, and Settings without inline CSS", async () => {
    setState({ projects: [{ id: "proj-1", name: "Loom", root_path: "/projects/loom" }], projectId: "proj-1" });

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/api/credentials") {
        return jsonOk([{ id: "cred-1", provider: "anthropic", masked: "...9f2a", budget_cents: 5000 }]);
      }
      if (url.includes("/usage")) {
        return jsonOk({ credential_id: "cred-1", requests: 12, tokens: 4200, cost_cents: 125 });
      }
      if (url.includes("/credential-pools")) {
        return jsonOk([{ id: "pool-1", project_id: "proj-1", name: "core-pool", credential_ids: ["cred-1"] }]);
      }
      if (url === "/api/skills") {
        return jsonOk([
          { id: "sk-1", name: "fastapi-standards", description: "Typed FastAPI patterns", license: "MIT", in_house: true, enabled: true, latest_version: 2 },
        ]);
      }
      if (url === "/api/scheduler/jobs") {
        return jsonOk({
          jobs: [{ name: "watchdog", description: "Reaps stale leases", interval_seconds: 15, enabled: true, paused: false }],
          last_tick_age_seconds: 3,
        });
      }
      if (url === "/api/settings") {
        return jsonOk({ values: { max_parallel_runs: 4 }, ranges: { max_parallel_runs: [1, 16] } });
      }
      if (url === "/api/orchestrator/status") {
        return jsonOk({ model: "qwen2.5:7b", policy_version: "2026.1" });
      }
      return jsonOk([]);
    });
    vi.stubGlobal("fetch", fetchMock);

    const { container } = render(<GovernanceView />);

    await waitFor(() => {
      expect(screen.getByText("Encrypted API Key Cells")).toBeTruthy();
      expect(screen.getByText("...9f2a")).toBeTruthy();
    });
    expect(container.querySelectorAll("select")).toHaveLength(0);
    expect(container.innerHTML).not.toContain("style=");

    fireEvent.click(screen.getByRole("tab", { name: /Skills & Rulebooks/i }));
    await waitFor(() => {
      expect(screen.getByText("fastapi-standards")).toBeTruthy();
      expect(screen.getByText("Non-Overridable Platform Invariants")).toBeTruthy();
    });

    fireEvent.click(screen.getByRole("tab", { name: /13 SDLC Roles/i }));
    await waitFor(() => {
      expect(screen.getByText("13-Role Virtual Engineering Company Matrix")).toBeTruthy();
      expect(screen.getByText("Global Orchestrator (Sentinel)")).toBeTruthy();
      expect(screen.getByText("Integrity & Success Auditor")).toBeTruthy();
    });

    fireEvent.click(screen.getByRole("tab", { name: /Scheduler/i }));
    await waitFor(() => {
      expect(screen.getByText("watchdog")).toBeTruthy();
      expect(screen.getByText(/Last scheduler tick: 3s ago/i)).toBeTruthy();
    });

    fireEvent.click(screen.getByRole("tab", { name: /Settings/i }));
    await waitFor(() => {
      expect(screen.getByText("Appearance & Themes")).toBeTruthy();
    });
  });

  it("renders External MCP Keys tab, issues key showing one-time token, and revokes key", async () => {
    setState({ projects: [{ id: "proj-1", name: "Loom", root_path: "/projects/loom" }], projectId: "proj-1" });

    let mcpKeys = [
      {
        id: "mk-1",
        name: "ci-reader",
        project_ids: ["proj-1"],
        allowed_tools: ["tasks", "board"],
        masked: "lmcp_...12ab",
        rate_limit: 60,
        created_at: new Date().toISOString(),
      },
    ];
    const requests: { method: string; url: string; body?: unknown }[] = [];

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method || "GET";
      if (url === "/api/mcp-keys" && method === "GET") {
        requests.push({ method, url });
        return jsonOk(mcpKeys);
      }
      if (url === "/api/mcp-keys" && method === "POST") {
        const body = init?.body ? JSON.parse(String(init.body)) : {};
        requests.push({ method, url, body });
        const created = {
          id: "mk-2",
          name: body.name,
          project_ids: body.project_ids,
          allowed_tools: body.allowed_tools,
          masked: "lmcp_...99zz",
          token: "lmcp_secret_once_99zz",
          created_at: new Date().toISOString(),
        };
        mcpKeys = [...mcpKeys, created];
        return jsonOk(created, 201);
      }
      if (url === "/api/mcp-keys/mk-1" && method === "DELETE") {
        requests.push({ method, url });
        mcpKeys = mcpKeys.filter((k) => k.id !== "mk-1");
        return jsonOk({ ok: true });
      }
      if (url === "/api/scheduler/jobs") {
        return jsonOk({ jobs: [], last_tick_age_seconds: null });
      }
      if (url === "/api/settings") {
        return jsonOk({ values: {}, ranges: {} });
      }
      return jsonOk([]);
    });
    vi.stubGlobal("fetch", fetchMock);

    const { container } = render(<GovernanceView />);

    await waitFor(() => {
      expect(screen.getByRole("tab", { name: /External MCP Keys/i })).toBeTruthy();
    });

    fireEvent.click(screen.getByRole("tab", { name: /External MCP Keys/i }));

    await waitFor(() => {
      expect(screen.getByText("ci-reader")).toBeTruthy();
      expect(screen.getByText("lmcp_...12ab")).toBeTruthy();
    });

    fireEvent.change(screen.getByLabelText(/Key Name/i), { target: { value: "cursor-client" } });
    fireEvent.change(screen.getByLabelText(/Allowed Tools/i), { target: { value: "tasks, files, git" } });
    fireEvent.click(screen.getByRole("button", { name: /Issue MCP Key/i }));

    await waitFor(() => {
      expect(screen.getByLabelText("Created MCP API token").textContent).toBe("lmcp_secret_once_99zz");
      expect(screen.getByRole("button", { name: /Copy Token/i })).toBeTruthy();
      expect(screen.getByText("cursor-client")).toBeTruthy();
    });

    expect(requests.find((r) => r.method === "POST" && r.url === "/api/mcp-keys")?.body).toEqual({
      name: "cursor-client",
      project_ids: ["proj-1"],
      allowed_tools: ["tasks", "files", "git"],
    });

    fireEvent.click(screen.getByRole("button", { name: /Delete MCP key ci-reader/i }));
    await waitFor(() => {
      expect(requests.some((r) => r.method === "DELETE" && r.url === "/api/mcp-keys/mk-1")).toBe(true);
      expect(screen.queryByText("ci-reader")).toBeNull();
    });

    expect(container.querySelectorAll("select")).toHaveLength(0);
    expect(container.innerHTML).not.toContain("style=");
  });
});

describe("App SSE Lifecycle & Status Pill", () => {
  it("starts SSE on auth, restarts on projectId change, and stops on cleanup", async () => {
    const closeMocks: ReturnType<typeof vi.fn>[] = [];
    const sseCalls: { path: string; opts: apiClient.SseOptions }[] = [];
    vi.spyOn(apiClient, "subscribeSse").mockImplementation((path, opts) => {
      const close = vi.fn();
      closeMocks.push(close);
      sseCalls.push({ path, opts });
      return close;
    });
    vi.stubGlobal("fetch", vi.fn(async () => jsonOk([])));

    setState({ token: "tok-live", needsLogin: false, projectId: "proj-1" });
    const { unmount } = render(<App />);

    await waitFor(() => {
      expect(sseCalls).toHaveLength(1);
    });
    expect(sseCalls[0].path).toBe("/api/v1/events?project_id=proj-1");
    expect(screen.getByText("SSE: Polling")).toBeTruthy();

    act(() => {
      sseCalls[0].opts.onOpen?.();
    });
    expect(screen.getByText("SSE: Live")).toBeTruthy();

    act(() => {
      setState({ projectId: "proj-2" });
    });
    await waitFor(() => {
      expect(sseCalls).toHaveLength(2);
    });
    expect(closeMocks[0]).toHaveBeenCalledTimes(1);
    expect(sseCalls[1].path).toBe("/api/v1/events?project_id=proj-2");

    unmount();
    expect(closeMocks[1]).toHaveBeenCalledTimes(1);
  });
});

describe("TrajectoryPanel & OrchestratorView Supervisor Chat", () => {
  it("renders checklist, collapsible steps, swarm roster, handoff board, timeline scrubber, and steering chat", async () => {
    setState({ projects: [{ id: "proj-1", name: "Loom", root_path: "/projects/loom" }], projectId: "proj-1" });

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === "/api/orchestrator/chat" && init?.method === "POST") {
        return jsonOk({ reply: "Swarm prioritized test repair.", model: "qwen2.5:7b", latency_ms: 140 });
      }
      if (url.startsWith("/api/orchestrator/chat")) {
        return jsonOk([]);
      }
      if (url.includes("/loop/status")) {
        return jsonOk({
          status: "running",
          mode: "supervised_autonomous",
          iteration: 2,
          phase: "execute",
          phases_completed: ["understand", "research", "requirements", "plan"],
        });
      }
      if (url.includes("/decisions")) {
        return jsonOk([
          {
            id: "dec-1",
            kind: "dispatch",
            model: "qwen2.5:7b",
            latency_ms: 88,
            summary: "Assigned backend task to backend-engineer",
            accepted: ["tk-1"],
            created_at: new Date().toISOString(),
          },
        ]);
      }
      if (url.startsWith("/api/tasks")) {
        return jsonOk([{ id: "tk-1", title: "Add approvals inbox", status: "running", assigned_agent_name: "fe-1" }]);
      }
      if (url.startsWith("/api/agents")) {
        return jsonOk([{ id: "ag-1", display_name: "fe-1", runtime: "loom_agent", model: "qwen2.5:7b", state: "connected", role_id: "frontend-engineer" }]);
      }
      if (url.startsWith("/api/v1/agent-messages")) {
        return jsonOk({
          data: [
            {
              id: "msg-1",
              sender_agent_id: "architect",
              recipient_agent_id: "fe-1",
              message_type: "handoff",
              payload: { contract: "4-surface routes frozen" },
              status: "sent",
              created_at: new Date().toISOString(),
            },
          ],
          error: null,
        });
      }
      return jsonOk([]);
    });
    vi.stubGlobal("fetch", fetchMock);

    const { container } = render(<OrchestratorView />);

    await waitFor(() => {
      expect(screen.getByText("Autonomous Loop Phases")).toBeTruthy();
      expect(screen.getByText(/Decision: dispatch/i)).toBeTruthy();
    });
    expect(container.innerHTML).not.toContain("style=");

    // Switch to Swarm Roster & Handoff Board
    fireEvent.click(screen.getByRole("tab", { name: /Swarm Roster/i }));
    await waitFor(() => {
      expect(screen.getAllByText("fe-1").length).toBeGreaterThanOrEqual(1);
      expect(screen.getByLabelText("AI-to-AI Handoff Message Board")).toBeTruthy();
      expect(screen.getByText(/4-surface routes frozen/i)).toBeTruthy();
    });

    // Switch to Timeline Scrubber
    fireEvent.click(screen.getByRole("tab", { name: /Timeline/i }));
    await waitFor(() => {
      expect(screen.getByLabelText("Trajectory timeline scrubber")).toBeTruthy();
    });

    // Send Natural-language Supervisor Steering input
    const steerInput = screen.getByLabelText(/Natural-language supervisor steering/i);
    fireEvent.change(steerInput, { target: { value: "Prioritize failing tests" } });
    fireEvent.click(screen.getByRole("button", { name: /^Steer$/i }));

    await waitFor(() => {
      expect(screen.getByText("Swarm prioritized test repair.")).toBeTruthy();
      expect(screen.getByText("Supervisor Grounded Synthesis")).toBeTruthy();
    });
  });

  it("TrajectoryPanel renders cleanly standalone without inline styles", async () => {
    const fetchMock = vi.fn(async () => jsonOk([]));
    vi.stubGlobal("fetch", fetchMock);
    const { container } = render(<TrajectoryPanel projectId="proj-1" />);
    await waitFor(() => {
      expect(screen.getByText("Autonomous Loop Phases")).toBeTruthy();
    });
    expect(container.innerHTML).not.toContain("style=");
  });
});

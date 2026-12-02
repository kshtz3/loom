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

describe("Browse Workspace, Specs Drawer & Antigravity Quick Chips", () => {
  it("ProjectsView supports Browse File... and Browse Server... workspace discovery", async () => {
    const posts: { url: string; body: unknown }[] = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === "/api/projects/import-workspace" && init?.method === "POST") {
        const body = init.body ? JSON.parse(String(init.body)) : {};
        posts.push({ url, body });
        return jsonOk({ created: [{ id: "demo" }], total: 1 });
      }
      if (url === "/api/projects/browse-workspaces") {
        return jsonOk({
          workspaces: [
            { name: "dev", path: "/projects/dev.code-workspace", kind: "code-workspace", folders_count: 2 },
            { name: "sample-app", path: "/projects/sample-app", kind: "directory", folders_count: 1 },
          ],
        });
      }
      if (url === "/api/projects") {
        return jsonOk([{ id: "proj-1", name: "Loom", root_path: "/projects/loom" }]);
      }
      return jsonOk([]);
    });
    vi.stubGlobal("fetch", fetchMock);

    const { container } = render(<ProjectsView />);
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Browse File\.\.\./i })).toBeTruthy();
      expect(screen.getByRole("button", { name: /Browse Server\.\.\./i })).toBeTruthy();
    });

    // Browse File... reads .code-workspace JSON and posts { workspace_json }
    const fileInput = container.querySelector('input[type="file"].sr-only') as HTMLInputElement;
    expect(fileInput).toBeTruthy();
    const wsObj = { folders: [{ path: "/projects/demo", name: "Demo" }] };
    const wsPayload = JSON.stringify(wsObj);
    const file = new File([wsPayload], "demo.code-workspace", { type: "application/json" });
    Object.defineProperty(file, "text", { value: async () => wsPayload });
    fireEvent.change(fileInput, { target: { files: [file] } });

    await waitFor(() => {
      expect(posts[0]).toEqual({
        url: "/api/projects/import-workspace",
        body: { workspace_json: wsObj },
      });
    });

    // Browse Server... lists discovered workspaces and directories
    fireEvent.click(screen.getByRole("button", { name: /Browse Server\.\.\./i }));
    await waitFor(() => {
      expect(screen.getByText("/projects/dev.code-workspace")).toBeTruthy();
      expect(screen.getByText("sample-app")).toBeTruthy();
    });

    // 1-click fills wsPath
    fireEvent.click(screen.getByRole("button", { name: /sample-app/i }));
    const wsInput = screen.getByPlaceholderText(/Path to \*\.code-workspace/i) as HTMLInputElement;
    expect(wsInput.value).toBe("/projects/sample-app");

    // Direct Import button on workspace row
    fireEvent.click(screen.getAllByRole("button", { name: /^Import$/i })[0]);
    await waitFor(() => {
      expect(posts[1]).toEqual({
        url: "/api/projects/import-workspace",
        body: { workspace_path: "/projects/dev.code-workspace" },
      });
    });
    expect(container.innerHTML).not.toContain("style=");
  });

  it("ProjectAutopilotView shows Live Focus Pill, Filter files..., and Specs (BRD / SRS / SVS) tab", async () => {
    setState({ projects: [{ id: "proj-alpha", name: "Alpha Service", root_path: "/projects/alpha" }], projectId: "proj-alpha" });
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/api/projects/proj-alpha") {
        return jsonOk({ id: "proj-alpha", name: "Alpha Service", root_path: "/projects/alpha", status: "active" });
      }
      if (url.startsWith("/api/missions?")) {
        return jsonOk([
          {
            id: "m-spec",
            objective: "Build billing microservice",
            status: "running",
            plan: {
              brd: {
                problem_statement: "Deliver automated invoicing pipeline",
                functional_requirements: ["FR-1: Generate PDF invoices"],
              },
              srs: {
                recommended_tech_stack: { language: "Python 3.12", framework: "FastAPI", database: "PostgreSQL 16" },
                system_requirements: ["SR-1: Idempotent billing ledger"],
              },
              svs: {
                architecture_boundaries: ["Zero-credential worker isolation"],
                verification_matrix: [
                  { requirement: "FR-1", verification_method: "pytest", expected_evidence: "exit 0" },
                ],
                four_gate_criteria: { critic: "Approve modular router split" },
              },
            },
          },
        ]);
      }
      if (url.includes("/loop/status")) {
        return jsonOk({ status: "running", phase: "verify", iteration: 1 });
      }
      if (url.includes("/files?")) {
        return jsonOk({
          entries: [
            { name: "billing.py", path: "src/billing.py", is_dir: false },
            { name: "README.md", path: "README.md", is_dir: false },
          ],
        });
      }
      if (url.includes("/git/diff")) return jsonOk({ diff: "+ billing" });
      if (url.includes("/git/conflicts")) return jsonOk({ conflicts: [] });
      return jsonOk([]);
    });
    vi.stubGlobal("fetch", fetchMock);

    const { container } = render(<ProjectsView projectId="proj-alpha" />);
    await waitFor(() => {
      const focusPill = screen.getByLabelText("Live focus");
      expect(focusPill.textContent).toContain("Focus: verify");
      expect(focusPill.textContent).toContain("Build billing microservice");
    });

    fireEvent.click(screen.getByRole("button", { name: /Artifact & Diff Inspector/i }));

    // Filter files... in Files tab
    fireEvent.click(screen.getByRole("button", { name: /^Files$/i }));
    const filterInput = screen.getByPlaceholderText("Filter files...");
    fireEvent.change(filterInput, { target: { value: "billing" } });
    expect(screen.getByRole("button", { name: "billing.py" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "README.md" })).toBeNull();

    // Specs (BRD / SRS / SVS) tab
    fireEvent.click(screen.getByRole("button", { name: /Specs \(BRD \/ SRS \/ SVS\)/i }));
    expect(screen.getByText("Deliver automated invoicing pipeline")).toBeTruthy();
    expect(screen.getByText("Python 3.12")).toBeTruthy();
    expect(screen.getByText("FastAPI")).toBeTruthy();
    expect(screen.getByText("Zero-credential worker isolation")).toBeTruthy();
    expect(screen.getByText("Approve modular router split")).toBeTruthy();
    expect(container.innerHTML).not.toContain("style=");
  });

  it("OrchestratorView inserts Antigravity slash commands and @role chips into steering prompt", async () => {
    setState({ projects: [{ id: "proj-1", name: "Loom", root_path: "/projects/loom" }], projectId: "proj-1" });
    const posts: unknown[] = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === "/api/orchestrator/chat" && init?.method === "POST") {
        posts.push(init.body ? JSON.parse(String(init.body)) : null);
        return jsonOk({ reply: "BRD drafted.", model: "qwen2.5:7b" });
      }
      return jsonOk([]);
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<OrchestratorView />);

    for (const token of ["/brd", "/srs", "/svs", "/swarm", "/verify", "@architect", "@backend", "@frontend", "@challenger", "@auditor"]) {
      expect(screen.getByRole("button", { name: token })).toBeTruthy();
    }

    fireEvent.click(screen.getByRole("button", { name: "/brd" }));
    fireEvent.click(screen.getByRole("button", { name: "@architect" }));
    const steerInput = screen.getByLabelText(/Natural-language supervisor steering/i) as HTMLTextAreaElement;
    expect(steerInput.value).toBe("/brd @architect ");

    fireEvent.click(screen.getByRole("button", { name: /^Steer$/i }));
    await waitFor(() => {
      expect(posts[0]).toEqual({ project_id: "proj-1", message: "/brd @architect" });
    });
  });
});

// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setState } from "../src/core/store.ts";
import { AgentsView } from "../src/views/agents-view.tsx";
import { fail, lastToast, ok, stubFetch } from "./support/fetch-stub.ts";

const AGENTS = [
  { id: "a1", display_name: "backend-1", runtime: "sandbox", state: "connected", project_id: "p1", role_id: "backend", model: "m-large", max_concurrency: 2 },
  { id: "a2", display_name: "idle-1", runtime: "sandbox" },
];

beforeEach(() => {
  setState({ token: "tok", needsLogin: false, projectId: "p1", toasts: [], liveEvents: [] });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("AgentsView", () => {
  it("renders agents and every topology shape, and pauses an active workspace", async () => {
    const topology = {
      workspaces: [
        { workspace_id: "p1", name: "Alpha", state: "running", active_agents: 2, max_concurrency: 4 },
        { project_id: "p2", throttled: true, agent_count: 1 },
        { id: "p3", status: "paused", running: "x" },
        { name: "no id" },
        null,
      ],
    };
    const calls = stubFetch((url, init) => {
      if (url === "/api/agents?project_id=p1") return ok(AGENTS);
      if (url === "/api/swarms/topology") return ok(topology);
      if (url === "/api/swarms/throttle" && init?.method === "POST") return ok({});
      return undefined;
    });
    render(<AgentsView />);
    expect(await screen.findByText("backend-1")).toBeTruthy();
    expect(screen.getByText("3 workspace(s)")).toBeTruthy();
    expect(screen.getByText("Active agents: 2 | Max concurrency: 4")).toBeTruthy();
    expect(screen.getByText("Active agents: 0 | Max concurrency: auto")).toBeTruthy();
    expect(screen.getAllByText("Paused")).toHaveLength(2);
    expect(screen.getByText("idle")).toBeTruthy();
    expect(screen.getByText("global")).toBeTruthy();
    fireEvent.click(screen.getAllByRole("button", { name: "Pause" })[0]);
    await waitFor(() => expect(lastToast()).toBe("Workspace Alpha paused"));
    expect(calls).toContain("POST /api/swarms/throttle");
  });

  it("runs agent lifecycle actions and reports a refused one", async () => {
    const calls = stubFetch((url, init) => {
      if (url.startsWith("/api/agents?")) return ok(AGENTS);
      if (url === "/api/swarms/topology") return ok([{ id: "p1", paused: true }]);
      if (url === "/api/agents/a1/stop") return fail("Agent is busy", 409);
      if (url === "/api/swarms/throttle") return fail("Throttle refused", 403);
      if (init?.method === "POST") return ok({});
      return undefined;
    });
    render(<AgentsView />);
    await screen.findByText("backend-1");
    fireEvent.click(screen.getAllByRole("button", { name: /^Pause$/ })[0]);
    await waitFor(() => expect(lastToast()).toBe("Agent a1 paused"));
    fireEvent.click(screen.getAllByRole("button", { name: /^Resume$/ })[1]);
    await waitFor(() => expect(calls).toContain("POST /api/agents/a1/resume"));
    fireEvent.click(screen.getAllByRole("button", { name: /Stop/ })[0]);
    await waitFor(() => expect(lastToast()).toBe("Agent is busy"));
    fireEvent.click(screen.getAllByRole("button", { name: /^Resume$/ })[0]);
    await waitFor(() => expect(lastToast()).toBe("Throttle refused"));
  });

  it("shows the error state with retry and the empty states", async () => {
    let offline = true;
    stubFetch((url) => {
      if (url.startsWith("/api/agents")) return offline ? fail("Agents offline", 503) : ok([]);
      if (url === "/api/swarms/topology") return fail("no topology", 500);
      return undefined;
    });
    render(<AgentsView />);
    expect(await screen.findByText("Agents offline")).toBeTruthy();
    offline = false;
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("No agents registered")).toBeTruthy();
    expect(screen.getByText("No active swarm workspaces")).toBeTruthy();
  });
});

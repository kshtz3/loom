// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setState } from "../src/core/store.ts";
import { AgentsView } from "../src/views/agents-view.tsx";
import { fail, lastToast, ok, stubFetch } from "./support/fetch-stub.ts";

const AGENTS = [
  { id: "a1", display_name: "backend-1", runtime: "loom_agent", state: "connected", project_id: "p1", role_id: "backend", model_preset: "fast", skills: ["review"], budget_cents: 500, max_children: 2, max_concurrency: 2 },
  { id: "a2", display_name: "old-one", runtime: "loom_agent", retired_at: "2026-01-01T00:00:00Z" },
];

function routes(extra?: (url: string, init?: RequestInit) => Response | undefined) {
  return stubFetch((url, init) => {
    const custom = extra?.(url, init);
    if (custom) return custom;
    if (url.startsWith("/api/agents?")) return ok(AGENTS);
    if (url === "/api/projects") return ok([{ id: "p1", name: "Alpha" }]);
    if (url === "/api/swarms/topology") return ok({ workspaces: [] });
    if (url.startsWith("/api/agent-roles")) return ok([{ id: "backend", name: "Backend" }]);
    if (url.startsWith("/api/presets")) return ok([{ id: "fast", name: "fast" }]);
    if (url === "/api/skills") return ok([{ id: "review", name: "Review", enabled: true }, { id: "off", name: "Off", enabled: false }]);
    if (url === "/api/system/kill-switch") return ok({ platform: null, projects: [], agents: [] });
    return undefined;
  });
}

beforeEach(() => {
  setState({ token: "tok", needsLogin: false, projectId: "p1", toasts: [], liveEvents: [] });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("agent management", () => {
  it("hides retired agents and retires an active one", async () => {
    const calls = routes((url, init) => (url === "/api/agents/a1/retire" && init?.method === "POST" ? ok({}) : undefined));
    render(<AgentsView />);
    expect(await screen.findByText("backend-1")).toBeTruthy();
    expect(screen.queryByText("old-one")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Retire/ }));
    await waitFor(() => expect(lastToast()).toBe("Agent backend-1 retired"));
    expect(calls).toContain("POST /api/agents/a1/retire");
  });

  it("shows the refusal when an agent with active work cannot retire", async () => {
    routes((url, init) => (url === "/api/agents/a1/retire" && init?.method === "POST" ? fail("agent a1 has active work", 409) : undefined));
    render(<AgentsView />);
    await screen.findByText("backend-1");
    fireEvent.click(screen.getByRole("button", { name: /Retire/ }));
    await waitFor(() => expect(lastToast()).toBe("agent a1 has active work"));
  });

  it("creates an agent with a profile and only offers enabled skills", async () => {
    let body: Record<string, unknown> = {};
    const calls = routes((url, init) => {
      if (url === "/api/agents" && init?.method === "POST") {
        body = JSON.parse(String(init.body));
        return ok({});
      }
      return undefined;
    });
    render(<AgentsView />);
    await screen.findByText("backend-1");
    fireEvent.click(screen.getByRole("button", { name: /New agent/ }));
    expect(await screen.findByRole("dialog", { name: "New agent" })).toBeTruthy();
    const save = screen.getByRole("button", { name: "Save agent" }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Agent id"), { target: { value: "new-agent" } });
    fireEvent.change(screen.getByLabelText("Display name"), { target: { value: "New agent one" } });
    fireEvent.change(screen.getByLabelText("Budget in dollars"), { target: { value: "12.5" } });
    fireEvent.change(screen.getByLabelText("Max sub-agents"), { target: { value: "3" } });
    await screen.findByText("Review");
    expect(screen.queryByText("Off")).toBeNull();
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(save);
    await waitFor(() => expect(calls).toContain("POST /api/agents"));
    expect(body).toMatchObject({ id: "new-agent", display_name: "New agent one", budget_cents: 1250, max_children: 3, skills: ["review"] });
  });

  it("edits through PATCH and clones through the clone route", async () => {
    let patch: Record<string, unknown> = {};
    const calls = routes((url, init) => {
      if (url === "/api/agents/a1" && init?.method === "PATCH") {
        patch = JSON.parse(String(init.body));
        return ok({});
      }
      if (url === "/api/agents/a1/clone" && init?.method === "POST") return ok({});
      return undefined;
    });
    render(<AgentsView />);
    await screen.findByText("backend-1");
    fireEvent.click(screen.getByRole("button", { name: /Edit/ }));
    fireEvent.change(await screen.findByLabelText("Max sub-agents"), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: "Save agent" }));
    await waitFor(() => expect(calls).toContain("PATCH /api/agents/a1"));
    expect(patch.max_children).toBeNull();
    expect(patch.budget_cents).toBe(500);

    fireEvent.click(await screen.findByRole("button", { name: /Clone/ }));
    fireEvent.change(await screen.findByLabelText("Agent id"), { target: { value: "a1-copy" } });
    fireEvent.change(screen.getByLabelText("Display name"), { target: { value: "backend-copy" } });
    fireEvent.click(screen.getByRole("button", { name: "Save agent" }));
    await waitFor(() => expect(calls).toContain("POST /api/agents/a1/clone"));
  });

  it("shows a save error inside the editor", async () => {
    routes((url, init) => (url === "/api/agents" && init?.method === "POST" ? fail("role x not found", 404) : undefined));
    render(<AgentsView />);
    await screen.findByText("backend-1");
    fireEvent.click(screen.getByRole("button", { name: /New agent/ }));
    fireEvent.change(await screen.findByLabelText("Agent id"), { target: { value: "bad-agent" } });
    fireEvent.change(screen.getByLabelText("Display name"), { target: { value: "Bad" } });
    fireEvent.click(screen.getByRole("button", { name: "Save agent" }));
    expect((await screen.findByRole("alert")).textContent).toBe("role x not found");
  });

  it("launches a mission from a goal and drives the kill switch", async () => {
    let mission: Record<string, unknown> = {};
    const calls = routes((url, init) => {
      if (url === "/api/missions" && init?.method === "POST") {
        mission = JSON.parse(String(init.body));
        return ok({ id: "m1" });
      }
      if (url.startsWith("/api/system/kill-switch/") && init?.method === "POST") return ok({});
      return undefined;
    });
    render(<AgentsView />);
    await screen.findByText("backend-1");
    const start = screen.getByRole("button", { name: /Start mission/ }) as HTMLButtonElement;
    expect(start.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Mission goal"), { target: { value: "Ship the billing export" } });
    fireEvent.click(start);
    await waitFor(() => expect(lastToast()).toBe("Mission started"));
    expect(mission).toEqual({ project_id: "p1", goal: "Ship the billing export", autostart: true });
    fireEvent.click(screen.getByRole("button", { name: "Pause project" }));
    await waitFor(() => expect(calls).toContain("POST /api/system/kill-switch/activate"));
    fireEvent.click(screen.getByRole("button", { name: /Stop platform/ }));
    await waitFor(() => expect(lastToast()).toBe("Kill switch set (platform)"));
  });

  it("hides the kill switch panel when the caller is not an administrator", async () => {
    routes((url) => (url === "/api/system/kill-switch" ? fail("forbidden", 403) : undefined));
    render(<AgentsView />);
    await screen.findByText("backend-1");
    await waitFor(() => expect(screen.queryByText("Kill switch")).toBeNull());
  });
});

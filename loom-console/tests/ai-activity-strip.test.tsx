// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { api } from "../src/core/api-client.ts";
import { resetStreamTopics, setState, stopEventStream } from "../src/core/store.ts";
import { getWorkbenchState, resetWorkbenchState } from "../src/core/workbench-store.ts";
import { AiActivityStrip, type RunItem } from "../src/workbench/ai-activity-strip.tsx";

const NOW_ISO = new Date(Date.now() - 15_000).toISOString();

beforeEach(() => {
  localStorage.clear();
  stopEventStream();
  resetStreamTopics();
  resetWorkbenchState();
  setState({
    token: "",
    desktopSessionActive: false,
    needsLogin: true,
    projectId: "proj-1",
    liveEvents: [],
    sseConnected: false,
  });
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("AiActivityStrip", () => {
  it("renders clean idle state when unauthenticated without inline styles or em-dashes", () => {
    const getSpy = vi.spyOn(api, "get");
    const { container } = render(<AiActivityStrip projectId="proj-1" />);

    expect(getSpy).not.toHaveBeenCalled();
    expect(screen.getByText("Agents idle")).toBeTruthy();
    expect(screen.getByText("Offline")).toBeTruthy();
    expect(screen.getByText("No active agent runs yet.")).toBeTruthy();

    const dot = container.querySelector(".ai-act-dot");
    expect(dot?.getAttribute("data-status")).toBe("idle");

    for (const phase of ["plan", "execute", "verify", "integrate"]) {
      const step = container.querySelector(`[data-phase="${phase}"]`);
      expect(step?.getAttribute("data-phase-state")).toBe("idle");
    }

    expect(container.innerHTML).not.toContain("style=");
    expect(container.textContent).not.toMatch(/[\u2013\u2014]/);
  });

  it("shows live dot when SSE is connected and no jobs are active", async () => {
    setState({ token: "tok-live", sseConnected: true, projectId: "proj-1", liveEvents: [] });
    vi.spyOn(api, "get").mockResolvedValue([]);

    const { container } = render(<AiActivityStrip projectId="proj-1" />);
    await waitFor(() => {
      expect(api.get).toHaveBeenCalledWith("/api/runs?project_id=proj-1&limit=6");
    });

    expect(screen.getByText("Agents idle")).toBeTruthy();
    expect(screen.getByText("Live")).toBeTruthy();
    expect(container.querySelector(".ai-act-dot")?.getAttribute("data-status")).toBe("live");
    expect(container.innerHTML).not.toContain("style=");
  });

  it("highlights active phase rail stage and renders agent lane cards from runs and liveEvents", async () => {
    const mockRuns: RunItem[] = [
      {
        id: "run-verify-1",
        kind: "verify-suite",
        agent_id: "agent-auditor-01",
        status: "running",
        result_text: "Running vitest verification",
        created_at: NOW_ISO,
      },
      {
        id: "run-queue-2",
        kind: "backend-worker",
        agent_id: "agent-be-02",
        status: "queued",
        result_text: "Waiting for sandbox slot",
        created_at: NOW_ISO,
      },
      {
        id: "run-done-3",
        kind: "plan-draft",
        status: "completed",
        result_text: "Plan locked",
        created_at: NOW_ISO,
      },
      {
        id: "run-fail-4",
        kind: "lint-check",
        status: "failed",
        error: "Exit code 1",
        created_at: NOW_ISO,
      },
      {
        id: "run-extra-5",
        kind: "doc-sync",
        status: "completed",
        result_text: "Docs updated",
        created_at: NOW_ISO,
      },
    ];

    setState({
      token: "tok-active",
      sseConnected: true,
      projectId: "proj-1",
      liveEvents: [
        {
          id: "ev-1",
          event: "loop.phase",
          kind: "loop.phase",
          topic: "trajectory",
          summary: "Verifying patch integrity",
          actor: "auditor",
          project_id: "proj-1",
          ts: NOW_ISO,
          created_at: NOW_ISO,
          data: { phase: "verify" },
        },
      ],
    });
    vi.spyOn(api, "get").mockResolvedValue(mockRuns);

    const { container, rerender } = render(<AiActivityStrip projectId="proj-1" />);
    await waitFor(() => {
      expect(screen.getByText("2 active jobs")).toBeTruthy();
    });

    expect(container.querySelector(".ai-act-dot")?.getAttribute("data-status")).toBe("working");
    expect(container.querySelector('[data-phase="plan"]')?.getAttribute("data-phase-state")).toBe("done");
    expect(container.querySelector('[data-phase="execute"]')?.getAttribute("data-phase-state")).toBe("done");
    expect(container.querySelector('[data-phase="verify"]')?.getAttribute("data-phase-state")).toBe("active");
    expect(container.querySelector('[data-phase="integrate"]')?.getAttribute("data-phase-state")).toBe("idle");

    expect(screen.getByText("verify-suite")).toBeTruthy();
    expect(screen.getByText("Running vitest verification")).toBeTruthy();
    expect(screen.getByText("running")).toBeTruthy();
    expect(screen.getByText("queued")).toBeTruthy();
    expect(screen.getAllByText("completed").length).toBe(2);
    expect(screen.getByText("failed")).toBeTruthy();
    expect(screen.getByText("Exit code 1")).toBeTruthy();
    expect(within(screen.getByRole("list", { name: "Agent activity lanes" })).getAllByRole("listitem")).toHaveLength(5);
    expect(container.textContent).toMatch(/\d+s ago/);

    rerender(<AiActivityStrip projectId="proj-1" compact />);
    await waitFor(() => {
      expect(within(screen.getByRole("list", { name: "Agent activity lanes" })).getAllByRole("listitem")).toHaveLength(4);
    });
    expect(screen.queryByText("doc-sync")).toBeNull();
    expect(container.innerHTML).not.toContain("style=");
    expect(container.textContent).not.toMatch(/[\u2013\u2014]/);
  });

  it("switches right and bottom dock tabs via quick inspect buttons", () => {
    render(<AiActivityStrip projectId="proj-1" />);

    fireEvent.click(screen.getByRole("button", { name: "Trajectory" }));
    expect(getWorkbenchState().rightTab).toBe("trajectory");
    expect(getWorkbenchState().rightOpen).toBe(true);

    fireEvent.click(screen.getByRole("button", { name: "Threads" }));
    expect(getWorkbenchState().rightTab).toBe("threads");
    expect(getWorkbenchState().rightOpen).toBe(true);

    fireEvent.click(screen.getByRole("button", { name: "Sandbox Logs" }));
    expect(getWorkbenchState().bottomTab).toBe("sandbox");
    expect(getWorkbenchState().bottomOpen).toBe(true);
  });

  it("falls back gracefully on API failure and derives lanes from liveEvents when runs are empty", async () => {
    setState({
      token: "tok-err",
      sseConnected: false,
      projectId: "proj-1",
      liveEvents: [],
    });
    vi.spyOn(api, "get").mockRejectedValue(new Error("Network error"));

    const { container, rerender } = render(<AiActivityStrip projectId="proj-1" />);
    await waitFor(() => {
      expect(api.get).toHaveBeenCalledTimes(1);
    });
    expect(screen.getByText("Agents idle")).toBeTruthy();
    expect(screen.getByText("No active agent runs yet.")).toBeTruthy();

    act(() => {
      setState({
        liveEvents: [
          {
            id: "ev-int",
            event: "merge",
            kind: "merge.completed",
            topic: "done",
            summary: "Branch integrated cleanly",
            actor: "integrator",
            project_id: "proj-1",
            ts: NOW_ISO,
            created_at: NOW_ISO,
          },
        ],
      });
    });
    rerender(<AiActivityStrip projectId="proj-1" />);
    await waitFor(() => {
      expect(screen.getByText("integrator")).toBeTruthy();
    });
    expect(screen.getByText("Branch integrated cleanly")).toBeTruthy();
    expect(container.querySelector('[data-phase="integrate"]')?.getAttribute("data-phase-state")).toBe("done");
    expect(container.innerHTML).not.toContain("style=");
  });
});

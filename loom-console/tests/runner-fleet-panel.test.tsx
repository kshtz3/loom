// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { RunnerFleetPanel } from "../src/views/runner-fleet-panel.tsx";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("RunnerFleetPanel", () => {
  it("renders federated nodes with CPU/RAM/GPU telemetry and triggers drain/uncordon", async () => {
    const calls: string[] = [];
    let nodeStatus: "ready" | "draining" = "ready";

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = (init?.method || "GET").toUpperCase();
        calls.push(`${method} ${url}`);

        if (url.endsWith("/api/runners/fleet")) {
          return jsonResponse({
            total_nodes: 1,
            ready_nodes: nodeStatus === "ready" ? 1 : 0,
            draining_nodes: nodeStatus === "draining" ? 1 : 0,
            offline_nodes: 0,
            total_capacity: 8,
            active_sandboxes: 2,
            nodes: [
              {
                node_id: "node-gpu-1",
                arch: "x86_64",
                gpu: true,
                tags: ["cuda", "linux"],
                max_sandboxes: 8,
                active_sandboxes: 2,
                status: nodeStatus,
                healthy: nodeStatus === "ready",
                has_capacity: true,
                load_ratio: 0.25,
                last_heartbeat: new Date().toISOString(),
                cpu_percent: 42,
                memory_percent: 61,
              },
            ],
          });
        }
        if (url.endsWith("/api/runners/node-gpu-1/drain")) {
          nodeStatus = "draining";
          return jsonResponse({ node_id: "node-gpu-1", status: "draining" });
        }
        if (url.endsWith("/api/runners/node-gpu-1/uncordon")) {
          nodeStatus = "ready";
          return jsonResponse({ node_id: "node-gpu-1", status: "ready" });
        }
        return jsonResponse({});
      }),
    );

    const { container } = render(<RunnerFleetPanel />);
    await waitFor(() => expect(screen.getByText("node-gpu-1")).toBeTruthy());

    expect(screen.getByText("GPU")).toBeTruthy();
    expect(screen.getByText("CPU 42%")).toBeTruthy();
    expect(screen.getByText("RAM 61%")).toBeTruthy();
    expect(screen.getByText("Sandboxes 2/8")).toBeTruthy();
    expect(container.innerHTML).not.toContain("style=");

    fireEvent.click(screen.getByRole("button", { name: "Drain" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Uncordon" })).toBeTruthy());
    expect(calls).toContain("POST /api/runners/node-gpu-1/drain");

    fireEvent.click(screen.getByRole("button", { name: "Uncordon" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Drain" })).toBeTruthy());
    expect(calls).toContain("POST /api/runners/node-gpu-1/uncordon");
  });

  it("renders empty state when no runners are registered", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        jsonResponse({
          total_nodes: 0,
          ready_nodes: 0,
          draining_nodes: 0,
          offline_nodes: 0,
          total_capacity: 0,
          active_sandboxes: 0,
          nodes: [],
        }),
      ),
    );

    render(<RunnerFleetPanel />);
    await waitFor(() => expect(screen.getByText("No federated runners registered")).toBeTruthy());
  });
});

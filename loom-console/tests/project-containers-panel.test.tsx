// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

import { ProjectContainersPanel } from "../src/views/project-containers-panel.tsx";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function okJson(data: unknown): Response {
  return new Response(JSON.stringify({ ok: true, data }), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

describe("ProjectContainersPanel (9.4)", () => {
  it("lists containers, loads stats and logs, and triggers restart", async () => {
    const posts: string[] = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (init?.method === "POST") {
        posts.push(url);
        return okJson({ id: "ctr-1", name: "loom-sbx-1", image: "loom-agent:local", status: "running" });
      }
      if (url.endsWith("/containers")) {
        return okJson([
          { id: "ctr-1", name: "loom-sbx-1", image: "loom-agent:local", status: "running", task_id: "t_1" },
        ]);
      }
      if (url.includes("/stats")) {
        return okJson({
          id: "ctr-1",
          cpu_percent: 12.5,
          memory_bytes: 128 * 1024 * 1024,
          memory_limit_bytes: 512 * 1024 * 1024,
          pids: 14,
        });
      }
      if (url.includes("/logs")) {
        return okJson({ logs: "sandbox started cleanly" });
      }
      return okJson({});
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<ProjectContainersPanel projectId="loom" />);
    await waitFor(() => expect(screen.getByText("loom-sbx-1")).toBeTruthy());
    await waitFor(() => expect(screen.getByText(/CPU: 12\.5%/)).toBeTruthy());
    expect(screen.getByText(/128 MiB \/ 512 MiB/)).toBeTruthy();
    expect(screen.getByText(/sandbox started cleanly/)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /restart/i }));
    await waitFor(() => expect(screen.getByText(/Container restart requested/i)).toBeTruthy());
    expect(posts.some((u) => u.includes("/containers/ctr-1/restart"))).toBe(true);
  });
});

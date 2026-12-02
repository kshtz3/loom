// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setState } from "../src/core/store.ts";
import { ProjectAutopilotView } from "../src/views/project-autopilot-view.tsx";
import { fail, lastToast, ok, stubFetch } from "./support/fetch-stub.ts";

const DIFF = ["@@ -1,2 +1,2 @@", "-old", "+new", " same"].join("\n");

function projectApi(conflicts: unknown, resolveFails = false) {
  return stubFetch((url, init) => {
    if (url === "/api/projects/p1") {
      return ok({ id: "p1", name: "Alpha", root_path: "/work/alpha", status: "active", autonomy_mode: "full_autopilot" });
    }
    if (url.startsWith("/api/missions?")) {
      return ok([
        { id: "m1", objective: "Ship login", status: "running" },
        { id: "m2", goal: "Old goal", status: "completed" },
        { id: "m3", status: "failed" },
      ]);
    }
    if (url.startsWith("/api/tasks?")) {
      return ok([
        { id: "t1", title: "Build form", status: "done", assigned_agent_name: "frontend-1", depends_on: ["t0"] },
        { id: "t2", title: "Wire API", status: "blocked" },
        { id: "t3", title: "Write docs", status: "ready" },
      ]);
    }
    if (url === "/api/projects/p1/files?path=.") {
      return ok({ entries: [{ name: "src", path: "src", is_dir: true }, { name: "README.md", path: "README.md", is_dir: false }] });
    }
    if (url === "/api/projects/p1/files?path=src") return ok({ entries: [{ name: "app.py", path: "src/app.py", is_dir: false }] });
    if (url.startsWith("/api/projects/p1/files/content?path=README.md")) return ok({ content: "# Alpha readme" });
    if (url.startsWith("/api/projects/p1/files/content")) return fail("File is binary", 422);
    if (url === "/api/projects/p1/git/diff") return ok({ diff: DIFF });
    if (url === "/api/projects/p1/git/conflicts") return ok(conflicts);
    if (url.endsWith("/git/conflicts/resolve") && init?.method === "POST") {
      return resolveFails ? fail("Resolve refused", 409) : ok({ resolved: true });
    }
    return undefined;
  });
}

beforeEach(() => {
  window.location.hash = "";
  setState({ token: "tok", needsLogin: false, projectId: "p1", toasts: [], liveEvents: [], projects: [] });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("ProjectAutopilotView", () => {
  it("renders the project header, missions and the task DAG", async () => {
    projectApi({ conflicts: [] });
    const { container } = render(<ProjectAutopilotView projectId="p1" />);
    expect(await screen.findByText("Ship login")).toBeTruthy();
    expect(screen.getByRole("heading", { level: 1, name: "Alpha" })).toBeTruthy();
    expect(screen.getByText("full autopilot")).toBeTruthy();
    expect(screen.getByText("/work/alpha")).toBeTruthy();
    expect(screen.getByText("Old goal")).toBeTruthy();
    expect(screen.getByText(/frontend-1 \| depends on 1/)).toBeTruthy();
    expect(screen.getAllByText("Unassigned").length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "Tasks (3)" })).toBeTruthy();
    expect(container.innerHTML).not.toContain("style=");
    fireEvent.click(screen.getByRole("button", { name: /All Projects/ }));
    expect(window.location.hash).toBe("#/projects");
  });

  it("shows the read-only diff, browses files and reports a failed preview", async () => {
    projectApi([]);
    const { container } = render(<ProjectAutopilotView projectId="p1" />);
    fireEvent.click(await screen.findByRole("button", { name: /Artifact & Diff Inspector/ }));
    expect(container.querySelector(".diff-line.add")?.textContent).toContain("+new");
    expect(container.querySelector(".diff-line.del")?.textContent).toContain("-old");
    fireEvent.click(screen.getByRole("button", { name: /Files/ }));
    fireEvent.click(screen.getByRole("button", { name: "README.md" }));
    await waitFor(() => expect(screen.getByLabelText("Read-only artifact preview").textContent).toBe("# Alpha readme"));
    fireEvent.click(screen.getByRole("button", { name: "src/" }));
    fireEvent.click(await screen.findByRole("button", { name: "app.py" }));
    await waitFor(() => expect(lastToast()).toBe("File is binary"));
    fireEvent.click(screen.getByRole("button", { name: /Conflicts \(0\)/ }));
    expect(screen.getByText("No merge conflicts")).toBeTruthy();
  });

  it("resolves a conflict and reloads, and reports a refused resolution", async () => {
    const calls = projectApi({ conflicts: [{ path: "src/app.py", status: "both modified" }, "README.md", { path: "" }, 7] });
    render(<ProjectAutopilotView projectId="p1" />);
    fireEvent.click(await screen.findByRole("button", { name: /Artifact & Diff Inspector/ }));
    fireEvent.click(screen.getByRole("button", { name: /Conflicts \(2\)/ }));
    expect(screen.getByText("both modified")).toBeTruthy();
    fireEvent.click(screen.getAllByRole("button", { name: "Accept Ours" })[0]);
    await waitFor(() => expect(lastToast()).toBe("Resolved src/app.py (ours)"));
    expect(calls).toContain("POST /api/projects/p1/git/conflicts/resolve");
    cleanup();
    projectApi({ files: ["README.md"] }, true);
    render(<ProjectAutopilotView projectId="p1" />);
    fireEvent.click(await screen.findByRole("button", { name: /Artifact & Diff Inspector/ }));
    fireEvent.click(screen.getByRole("button", { name: /Conflicts \(1\)/ }));
    fireEvent.click(screen.getByRole("button", { name: "Accept Both" }));
    await waitFor(() => expect(lastToast()).toBe("Resolve refused"));
  });

  it("falls back to empty panels when every request fails", async () => {
    stubFetch(() => fail("down", 503));
    setState({ projects: [{ id: "p1", name: "Cached Alpha", root_path: "/cached" }] });
    render(<ProjectAutopilotView projectId="p1" />);
    expect(await screen.findByText("No missions yet")).toBeTruthy();
    expect(screen.getByText("No tasks in DAG")).toBeTruthy();
    expect(screen.getByRole("heading", { level: 1, name: "Cached Alpha" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Artifact & Diff Inspector/ }));
    expect(screen.getByText("No uncommitted diff in active worktree.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Files/ }));
    expect(screen.getByText("No files mounted")).toBeTruthy();
  });
});

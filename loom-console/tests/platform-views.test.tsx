// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from "vitest";
import { setState } from "../src/core/store.ts";
import {
  ActivityView, CredentialsView, MessagesView, SchedulerView, ScreenshotsView, SkillsView, TerminalView,
} from "../src/views/platform-views.tsx";
import { SettingsView } from "../src/views/settings-view.tsx";
import { fail, lastToast, ok, stubFetch } from "./support/fetch-stub.ts";

beforeEach(() => {
  setState({
    token: "tok", needsLogin: false, projectId: "p1", toasts: [], liveEvents: [],
    projects: [{ id: "p1", name: "Alpha", root_path: "/a" }],
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("TerminalView", () => {
  it("loads containers/sessions and executes a command via real terminal APIs", async () => {
    let buffer = "$ ready\n";
    const calls = stubFetch((url, init) => {
      if (url === "/api/projects/p1/containers") {
        return ok([{ id: "ctr-1", name: "sandbox-1", status: "running" }]);
      }
      if (url === "/api/projects/p1/terminal/sessions") {
        return ok([{ id: "sess-1", project_id: "p1", container_id: "ctr-1", cwd: "/a", status: "active", buffer }]);
      }
      if (url === "/api/events?project_id=p1&limit=12") {
        return ok([{ id: "ev-1", kind: "terminal.exec", summary: "Ran ls -la" }]);
      }
      if (url === "/api/projects/p1/terminal/sessions/sess-1/exec" && init?.method === "POST") {
        buffer = "$ ready\n$ ls -la\nREADME.md\nsrc\n";
        return ok({ output: "README.md\nsrc\n", buffer, exit_code: 0 });
      }
      return undefined;
    });
    const { container } = render(<TerminalView />);
    expect(await screen.findByText("Alpha - Sandbox Shell")).toBeTruthy();
    await waitFor(() => expect(container.querySelector(".ide-terminal")?.textContent).toContain("$ ready"));
    const input = screen.getByPlaceholderText(/Enter command/);
    fireEvent.submit(input.closest("form") as HTMLFormElement);
    expect(calls.some((c) => c.startsWith("POST "))).toBe(false);
    fireEvent.change(input, { target: { value: "ls -la" } });
    fireEvent.submit(input.closest("form") as HTMLFormElement);
    await waitFor(() => expect(calls).toContain("POST /api/projects/p1/terminal/sessions/sess-1/exec"));
    await waitFor(() => expect(container.querySelector(".ide-terminal")?.textContent).toContain("README.md"));
    expect((input as HTMLInputElement).value).toBe("");
  });
});

describe("ScreenshotsView", () => {
  it("lists project screenshots and shows empty state fallback when none exist", async () => {
    const calls = stubFetch((url) => {
      if (url === "/api/projects/p1/screenshots") {
        return ok([{ id: "shot-1", project_id: "p1", source: "qa", storage_ref: "/a/.loom/screenshots/shot-1.png" }]);
      }
      return undefined;
    });
    const { unmount } = render(<ScreenshotsView />);
    expect(await screen.findByText("shot-1")).toBeTruthy();
    expect(calls).toContain("GET /api/projects/p1/screenshots");
    unmount();

    stubFetch(() => ok([]));
    render(<ScreenshotsView />);
    expect(await screen.findByText("No screenshots captured yet")).toBeTruthy();
  });
});

describe("CredentialsView", () => {
  it("lists masked credentials and pools", async () => {
    setState({ projectId: "p1" });
    stubFetch((url) => {
      if (url === "/api/credentials") return ok([{ id: "c1", provider: "openai", masked: "****abcd" }]);
      if (url === "/api/projects/p1/credential-pools") return ok([{ id: "pool1", name: "Team pool", project_id: "p1" }]);
      return undefined;
    });
    render(<CredentialsView />);
    expect(await screen.findByText("****abcd")).toBeTruthy();
    expect(screen.getByText("Team pool")).toBeTruthy();
    expect(screen.getByText("Encrypted")).toBeTruthy();
  });

  it("shows empty states when both lists fail", async () => {
    stubFetch(() => fail("down", 500));
    render(<CredentialsView />);
    expect(await screen.findByText("No credentials configured")).toBeTruthy();
    expect(screen.getByText("No pools defined")).toBeTruthy();
  });

  it("rotates a secret through the modal and reloads", async () => {
    const calls = stubFetch((url) => {
      if (url === "/api/credentials") return ok([{ id: "c1", provider: "openai", masked: "****abcd" }]);
      if (url.endsWith("/rotate")) return ok({ id: "c1" });
      return undefined;
    });
    render(<CredentialsView />);
    fireEvent.click(await screen.findByRole("button", { name: /Rotate/ }));
    const submit = screen.getByRole("button", { name: "Rotate secret" }) as HTMLButtonElement;
    expect(submit.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("New secret"), { target: { value: "fake-secret-value" } });
    fireEvent.click(submit);
    await waitFor(() => expect(calls).toContain("POST /api/credentials/c1/rotate"));
    await waitFor(() => expect(lastToast()).toMatch(/Secret rotated/));
    expect(calls.filter((c) => c === "GET /api/credentials").length).toBeGreaterThan(1);
  });

  it("reports a failed rotation", async () => {
    stubFetch((url) => {
      if (url === "/api/credentials") return ok([{ id: "c1", provider: "openai", masked: "****abcd" }]);
      if (url.endsWith("/rotate")) return fail("Rotation refused", 422);
      return undefined;
    });
    render(<CredentialsView />);
    fireEvent.click(await screen.findByRole("button", { name: /Rotate/ }));
    fireEvent.change(screen.getByLabelText("New secret"), { target: { value: "fake-secret-value" } });
    fireEvent.click(screen.getByRole("button", { name: "Rotate secret" }));
    await waitFor(() => expect(lastToast()).toBe("Rotation refused"));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByLabelText("New secret")).toBeNull();
  });
});

describe("SkillsView", () => {
  it("shows enabled and disabled skills", async () => {
    stubFetch((url) => {
      if (url === "/api/skills") {
        return ok([{ id: "s1", name: "frontend-design", description: "UI work", enabled: true }, { id: "s2", name: "legacy", enabled: false }]);
      }
      return undefined;
    });
    render(<SkillsView />);
    expect(await screen.findByText("frontend-design")).toBeTruthy();
    expect(screen.getByText("enabled")).toBeTruthy();
    expect(screen.getByText("disabled")).toBeTruthy();
  });

  it("shows the empty state when the request fails", async () => {
    stubFetch((url) => (url === "/api/skills" ? fail("x", 500) : undefined));
    render(<SkillsView />);
    expect(await screen.findByText("No skills imported yet")).toBeTruthy();
  });
});

describe("SchedulerView", () => {
  it("lists jobs from /api/scheduler/jobs, triggers cycle/dispatch, and shows empty state on failure", async () => {
    const calls = stubFetch((url, init) => {
      if (url === "/api/scheduler/jobs") {
        return ok({
          jobs: [{ id: "j1", name: "reaper", paused: true }, { id: "j2", status: "active" }],
          last_tick_age_seconds: 4,
        });
      }
      if (url === "/api/orchestrator/cycle" && init?.method === "POST") {
        return ok({ queued: true });
      }
      if (url === "/api/orchestrator/dispatch" && init?.method === "POST") {
        return ok({ dispatch: "runs=1 ide=0 sandbox=1" });
      }
      return undefined;
    });
    const { unmount } = render(<SchedulerView />);
    expect(await screen.findByText("reaper")).toBeTruthy();
    expect(screen.getByText("paused")).toBeTruthy();
    expect(screen.getByText("j2")).toBeTruthy();
    expect(screen.getByText("active")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Run Cycle" }));
    await waitFor(() => expect(calls).toContain("POST /api/orchestrator/cycle"));
    fireEvent.click(screen.getByRole("button", { name: "Dispatch Now" }));
    await waitFor(() => expect(calls).toContain("POST /api/orchestrator/dispatch"));
    unmount();
    stubFetch(() => fail("x", 500));
    render(<SchedulerView />);
    expect(await screen.findByText("No scheduled jobs")).toBeTruthy();
  });
});

describe("MessagesView", () => {
  it("requests messages for the selected project and renders the social feed", async () => {
    const calls = stubFetch((url) => (url.startsWith("/api/messages") ? ok([{ id: "m1", sender: "backend-1", kind: "handoff", body: "Ready for review" }, { id: "m2" }]) : undefined));
    render(<MessagesView />);
    expect(await screen.findByText("Ready for review")).toBeTruthy();
    expect(screen.getByText("backend-1")).toBeTruthy();
    expect(screen.getByText("Where Agents Are Stationed")).toBeTruthy();
    expect(calls).toContain("GET /api/messages?project_id=p1");
  });

  it("shows the empty state without a project", async () => {
    setState({ projectId: "" });
    const calls = stubFetch(() => undefined);
    render(<MessagesView />);
    expect(await screen.findByText("No feed posts yet")).toBeTruthy();
    expect(calls).toContain("GET /api/messages");
  });
});

describe("ActivityView", () => {
  it("renders the event feed and exports the evidence bundle", async () => {
    const bundle = { format: "jsonl", sha256: "abc", record_count: 2, hmac_sha256: null, content: "{}\n{}\n" };
    stubFetch((url) => {
      if (url === "/api/events") return ok([{ id: "e1", kind: "task.created", message: "Task t1 created" }, { kind: "note" }]);
      if (url.startsWith("/api/audit/export")) return ok(bundle);
      return undefined;
    });
    const created = vi.fn(() => "blob:fake");
    const revoked = vi.fn();
    const original = { create: URL.createObjectURL, revoke: URL.revokeObjectURL };
    URL.createObjectURL = created;
    URL.revokeObjectURL = revoked;
    const clicked = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
    onTestFinished(() => {
      URL.createObjectURL = original.create;
      URL.revokeObjectURL = original.revoke;
      clicked.mockRestore();
    });
    render(<ActivityView />);
    expect(await screen.findByText("Task t1 created")).toBeTruthy();
    expect(screen.getByText("2 events")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Export Evidence Bundle/ }));
    await waitFor(() => expect(lastToast()).toBe("Exported 2 audit records"));
    expect(created).toHaveBeenCalledTimes(2);
    expect(revoked).toHaveBeenCalledTimes(2);
  });

  it("reports a failed export and shows the empty feed", async () => {
    stubFetch((url) => (url.startsWith("/api/audit/export") ? fail("Export refused", 403) : undefined));
    render(<ActivityView />);
    expect(await screen.findByText("No events recorded")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Export Evidence Bundle/ }));
    await waitFor(() => expect(lastToast()).toBe("Export refused"));
  });
});

describe("SettingsView (from settings-view)", () => {
  it("renders settings values and handles fallback gracefully", async () => {
    stubFetch((url) => (url === "/api/settings" ? ok({ values: { max_parallel_runs: 4, orchestrator_model: "nvidia/nemotron" }, ranges: { max_parallel_runs: [1, 16] } }) : undefined));
    const { unmount } = render(<SettingsView />);
    expect(await screen.findByText(/max_parallel_runs/)).toBeTruthy();
    expect(screen.getByText("Platform Configuration")).toBeTruthy();
    unmount();
    stubFetch(() => fail("x", 500));
    render(<SettingsView />);
    expect(await screen.findByText("No matching settings")).toBeTruthy();
  });
});

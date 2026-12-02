// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setState } from "../src/core/store.ts";
import { MissionsView } from "../src/views/missions-view.tsx";
import { fail, lastToast, ok, stubFetch } from "./support/fetch-stub.ts";

beforeEach(() => {
  setState({ token: "tok", needsLogin: false, projectId: "p1", toasts: [], liveEvents: [] });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("MissionsView", () => {
  it("lists missions and cancels a running one", async () => {
    const calls = stubFetch((url) => {
      if (url.startsWith("/api/missions?")) {
        return ok([
          { id: "m1", project_id: "p1", objective: "Ship login", status: "running" },
          { id: "m2", project_id: "p1", objective: "Old work", status: "completed" },
          { id: "m3", project_id: "p1", objective: "Broken", status: "failed" },
        ]);
      }
      if (url.endsWith("/cancel")) return ok({ id: "m1" });
      return undefined;
    });
    render(<MissionsView />);
    expect(await screen.findByText("Ship login")).toBeTruthy();
    expect(screen.getAllByRole("button", { name: /Cancel/ })).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: /Cancel/ }));
    await waitFor(() => expect(calls).toContain("POST /api/missions/m1/cancel"));
    await waitFor(() => expect(lastToast()).toBe("Mission cancelled"));
    fireEvent.click(screen.getByRole("button", { name: /Refresh/ }));
    await waitFor(() => expect(calls.filter((c) => c.startsWith("GET /api/missions")).length).toBeGreaterThan(2));
  });

  it("reports a failed cancel", async () => {
    stubFetch((url, init) => {
      if (init?.method === "POST") return fail("Cancel refused", 409);
      return ok([{ id: "m1", project_id: "p1", objective: "Ship login", status: "planning" }]);
    });
    render(<MissionsView />);
    fireEvent.click(await screen.findByRole("button", { name: /Cancel/ }));
    await waitFor(() => expect(lastToast()).toBe("Cancel refused"));
  });

  it("shows the error state with retry, then the empty state", async () => {
    let offline = true;
    stubFetch(() => (offline ? fail("Missions offline", 500) : ok([])));
    render(<MissionsView />);
    expect(await screen.findByText("Missions offline")).toBeTruthy();
    offline = false;
    fireEvent.click(screen.getByRole("button", { name: /Retry/ }));
    expect(await screen.findByText("No missions yet")).toBeTruthy();
  });
});

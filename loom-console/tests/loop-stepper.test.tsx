// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { LOOP_PHASES, LoopStepper, stepState } from "../src/ui/loop-stepper.tsx";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("LoopStepper", () => {
  it("marks completed, current and upcoming phases from the loop status", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({
        ok: true,
        status: 200,
        text: async () =>
          JSON.stringify({ status: "paused", phase: "execute", iteration: 1, pause_reason: "approval_required", phases_completed: ["understand", "research"] }),
      })),
    );
    const { container } = render(<LoopStepper projectId="proj-a" />);
    await waitFor(() => expect(screen.getByText("paused")).toBeTruthy());
    expect(container.querySelectorAll(".loop-step")).toHaveLength(LOOP_PHASES.length);
    expect(container.querySelectorAll(".loop-step.done")).toHaveLength(2);
    expect(container.querySelector(".loop-step.current")?.textContent).toBe("execute");
    expect(screen.getByText("approval required")).toBeTruthy();
    expect(container.innerHTML).not.toContain("style=");
  });

  it("derives step state for every status", () => {
    expect(stepState("plan", { status: "completed" })).toBe("done");
    expect(stepState("plan", { status: "running", phase: "plan" })).toBe("current");
    expect(stepState("plan", { status: "running", phase: "execute", phases_completed: ["plan"] })).toBe("done");
    expect(stepState("verify", { status: "running", phase: "execute" })).toBe("todo");
  });
});

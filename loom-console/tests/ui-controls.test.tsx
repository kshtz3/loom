// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { SearchableSelect, type SelectOption } from "../src/ui/searchable-select.tsx";
import { OrchestratorView } from "../src/views/orchestrator-view.tsx";
import { SettingsView } from "../src/views/settings-view.tsx";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function makeOptions(count: number): SelectOption[] {
  return Array.from({ length: count }, (_, idx) => ({
    value: `opt-${idx + 1}`,
    label: `Option ${idx + 1}`,
    subtitle: `Sub ${idx + 1}`,
  }));
}

describe("SearchableSelect", () => {
  it("renders trigger, opens on click, omits search when options < 10, and calls onChange", () => {
    const onChange = vi.fn();
    render(
      <SearchableSelect
        ariaLabel="Test selector"
        value="opt-1"
        options={makeOptions(3)}
        onChange={onChange}
      />,
    );

    const trigger = screen.getByRole("button", { name: "Test selector" });
    expect(trigger.textContent).toContain("Option 1");
    expect(trigger.getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByRole("listbox")).toBeNull();

    fireEvent.click(trigger);

    expect(trigger.getAttribute("aria-expanded")).toBe("true");
    expect(screen.getByRole("listbox", { name: "Test selector" })).toBeTruthy();
    expect(screen.queryByRole("searchbox")).toBeNull();

    fireEvent.click(screen.getByRole("option", { name: /Option 2/ }));
    expect(onChange).toHaveBeenCalledWith("opt-2");
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("shows search input when options >= 10, filters options, and selects match", () => {
    const onChange = vi.fn();
    render(
      <SearchableSelect
        ariaLabel="Many options"
        value="opt-1"
        options={makeOptions(12)}
        onChange={onChange}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Many options" }));

    const search = screen.getByRole("searchbox", { name: "Filter Many options" });
    expect(search).toBeTruthy();

    fireEvent.change(search, { target: { value: "Option 11" } });
    const matches = screen.getAllByRole("option");
    expect(matches).toHaveLength(1);
    expect(matches[0].textContent).toContain("Option 11");

    fireEvent.click(matches[0]);
    expect(onChange).toHaveBeenCalledWith("opt-11");
  });
});

describe("SettingsView", () => {
  it("unpacks { values, ranges } without [object Object] and sends PATCH /api/settings on Save changes", async () => {
    const initialPayload = {
      ok: true,
      data: {
        values: {
          orchestrator_model: "qwen2.5:7b",
          max_parallel_runs: 4,
          review_enabled: true,
        },
        ranges: {
          max_parallel_runs: [1, 16],
        },
      },
    };
    const updatedPayload = {
      ok: true,
      data: {
        values: {
          orchestrator_model: "qwen2.5:7b",
          max_parallel_runs: 8,
          review_enabled: true,
        },
        ranges: {
          max_parallel_runs: [1, 16],
        },
      },
    };

    const fetchMock = vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      const method = (init?.method || "GET").toUpperCase();
      const body = method === "PATCH" ? updatedPayload : initialPayload;
      return {
        ok: true,
        status: 200,
        text: async () => JSON.stringify(body),
      } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<SettingsView />);

    await waitFor(() => {
      expect(screen.getByText("Platform Configuration")).toBeTruthy();
    });

    expect(document.body.textContent).not.toContain("[object Object]");
    expect(document.body.textContent).toContain("max_parallel_runs");
    expect(document.body.textContent).toContain("[1..16]");

    const saveBtn = screen.getByRole("button", { name: /Save changes/i }) as HTMLButtonElement;
    expect(saveBtn.disabled).toBe(true);

    const numInput = screen.getByDisplayValue("4") as HTMLInputElement;
    fireEvent.change(numInput, { target: { value: "8" } });

    expect(saveBtn.disabled).toBe(false);
    fireEvent.click(saveBtn);

    await waitFor(() => {
      const patchCall = fetchMock.mock.calls.find(
        ([url, init]) => url === "/api/settings" && (init?.method || "GET").toUpperCase() === "PATCH",
      );
      expect(patchCall).toBeDefined();
      expect(JSON.parse(String(patchCall?.[1]?.body))).toEqual({ max_parallel_runs: 8 });
    });

    await waitFor(() => {
      expect(saveBtn.disabled).toBe(true);
    });
  });
});

describe("OrchestratorView controls", () => {
  it("uses SearchableSelect instead of raw select and keeps one primary CTA per card", () => {
    const { container } = render(<OrchestratorView />);
    expect(container.querySelectorAll("select")).toHaveLength(0);
    expect(screen.getByRole("button", { name: "Mission workspace" })).toBeTruthy();
    const cards = container.querySelectorAll(".card");
    cards.forEach((card) => {
      expect(card.querySelectorAll(".btn.primary").length).toBeLessThanOrEqual(1);
    });
  });
});

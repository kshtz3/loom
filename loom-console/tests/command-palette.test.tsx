// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { getState, setState } from "../src/core/store.ts";
import { CommandPalette } from "../src/shell/command-palette.tsx";

function pressCtrlK(): void {
  act(() => {
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "k", ctrlKey: true }));
  });
}

beforeEach(() => {
  window.location.hash = "";
  setState({ paletteOpen: false, projectId: "", projects: [{ id: "p1", name: "Alpha", root_path: "/work/alpha" }] });
});

afterEach(() => {
  cleanup();
});

describe("CommandPalette", () => {
  it("opens with Ctrl+K, focuses the search box and closes with Escape", () => {
    render(<CommandPalette />);
    expect(screen.queryByRole("listbox")).toBeNull();
    pressCtrlK();
    const input = screen.getByPlaceholderText(/Jump to view/);
    expect(document.activeElement).toBe(input);
    expect(screen.getAllByRole("option")).toHaveLength(12);
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
    });
    expect(getState().paletteOpen).toBe(false);
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("filters entries, moves the selection with the arrows and runs the selection with Enter", () => {
    render(<CommandPalette />);
    pressCtrlK();
    const input = screen.getByPlaceholderText(/Jump to view/);
    fireEvent.change(input, { target: { value: "kanban" } });
    const options = screen.getAllByRole("option");
    expect(options).toHaveLength(1);
    expect(options[0].getAttribute("aria-selected")).toBe("true");
    fireEvent.keyDown(input, { key: "ArrowDown" });
    fireEvent.keyDown(input, { key: "ArrowUp" });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(window.location.hash).toBe("#/tasks");
    expect(getState().paletteOpen).toBe(false);
  });

  it("switches workspace from a project entry", () => {
    render(<CommandPalette />);
    pressCtrlK();
    fireEvent.change(screen.getByPlaceholderText(/Jump to view/), { target: { value: "alpha" } });
    fireEvent.click(screen.getByRole("option", { name: /Switch workspace: Alpha/ }));
    expect(getState().projectId).toBe("p1");
    expect(window.location.hash).toBe("#/projects/p1");
  });

  it("applies a theme and reports when nothing matches", () => {
    render(<CommandPalette />);
    pressCtrlK();
    const input = screen.getByPlaceholderText(/Jump to view/);
    fireEvent.change(input, { target: { value: "theme serenity" } });
    expect(screen.getByText("No matching commands")).toBeTruthy();
    fireEvent.change(input, { target: { value: "serenity" } });
    fireEvent.click(screen.getByRole("option", { name: /Theme: Serenity Sage/ }));
    expect(getState().theme).toBe("serenity");
    pressCtrlK();
    fireEvent.change(screen.getByPlaceholderText(/Jump to view/), { target: { value: "zzz-no-such-command" } });
    expect(screen.getByText("No matching commands")).toBeTruthy();
    fireEvent.keyDown(screen.getByPlaceholderText(/Jump to view/), { key: "Enter" });
    expect(getState().paletteOpen).toBe(true);
  });
});

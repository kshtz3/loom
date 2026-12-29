// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getState, setState } from "../src/core/store.ts";
import { getWorkbenchState, openFileTab, resetWorkbenchState } from "../src/core/workbench-store.ts";
import { CommandPalette } from "../src/shell/command-palette.tsx";

function pressCtrlK(): void {
  act(() => {
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "k", ctrlKey: true }));
  });
}

function pressCtrlShiftP(): void {
  act(() => {
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "P", ctrlKey: true, shiftKey: true }));
  });
}

function pressCtrlP(): void {
  act(() => {
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "p", ctrlKey: true }));
  });
}

function pressF1(): void {
  act(() => {
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "F1" }));
  });
}

beforeEach(() => {
  window.location.hash = "";
  resetWorkbenchState();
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

  it("opens in command mode with Ctrl+Shift+P and F1, hiding file candidates", () => {
    openFileTab("src/main.tsx", "main.tsx", "console.log(1);");
    render(<CommandPalette />);

    pressCtrlShiftP();
    const input = screen.getByPlaceholderText(/Jump to view/) as HTMLInputElement;
    expect(input.value).toBe(">");
    expect(screen.queryByRole("option", { name: /main\.tsx/ })).toBeNull();

    fireEvent.change(input, { target: { value: ">main.tsx" } });
    expect(screen.getByText("No matching commands")).toBeTruthy();

    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
    });
    expect(getState().paletteOpen).toBe(false);

    pressF1();
    const f1Input = screen.getByPlaceholderText(/Jump to view/) as HTMLInputElement;
    expect(f1Input.value).toBe(">");
  });

  it("opens in file quick-open mode with Ctrl+P and ranks files first", () => {
    openFileTab("src/app.tsx", "app.tsx", "export const App = () => null;");
    render(<CommandPalette />);

    pressCtrlP();
    const input = screen.getByPlaceholderText(/Jump to view/) as HTMLInputElement;
    expect(input.value).toBe("");
    const options = screen.getAllByRole("option");
    expect(options[0].textContent).toContain("app.tsx");
  });

  it("runs Browser, Extensions, and Terminal IDE commands", () => {
    const extSpy = vi.fn();
    window.addEventListener("loom:open-extensions-sidebar", extSpy);
    try {
      render(<CommandPalette />);

      pressCtrlShiftP();
      const input = screen.getByPlaceholderText(/Jump to view/);
      fireEvent.change(input, { target: { value: ">Browser: Open Integrated Preview" } });
      fireEvent.click(screen.getByRole("option", { name: /Browser: Open Integrated Preview/ }));
      expect(window.location.hash).toBe("#/browser");

      pressCtrlShiftP();
      fireEvent.change(screen.getByPlaceholderText(/Jump to view/), { target: { value: ">Extensions: Browse Marketplace" } });
      fireEvent.click(screen.getByRole("option", { name: /Extensions: Browse Marketplace/ }));
      expect(extSpy).toHaveBeenCalledTimes(1);

      const beforePtyCount = getWorkbenchState().ptyTabIds.length;
      pressCtrlShiftP();
      fireEvent.change(screen.getByPlaceholderText(/Jump to view/), { target: { value: ">Terminal: New Integrated Terminal" } });
      fireEvent.click(screen.getByRole("option", { name: /Terminal: New Integrated Terminal/ }));
      expect(getWorkbenchState().ptyTabIds.length).toBe(beforePtyCount + 1);
      expect(getWorkbenchState().bottomOpen).toBe(true);
      expect(getWorkbenchState().bottomTab).toBe("pty");
    } finally {
      window.removeEventListener("loom:open-extensions-sidebar", extSpy);
    }
  });

  it("runs AI, Settings, Governance, Explorer, Reset Layout, and Shortcuts IDE commands", () => {
    const refreshSpy = vi.fn();
    const resetSpy = vi.fn();
    const shortcutsSpy = vi.fn();
    const settingsSpy = vi.fn();
    window.addEventListener("aide:atlas-refresh", refreshSpy);
    window.addEventListener("aide:reset-layout", resetSpy);
    window.addEventListener("aide:open-shortcuts", shortcutsSpy);
    window.addEventListener("loom:open-settings", settingsSpy);

    try {
      render(<CommandPalette />);

      pressCtrlShiftP();
      fireEvent.change(screen.getByPlaceholderText(/Jump to view/), { target: { value: ">AI: Run Multi-Agent Team Roundtable" } });
      fireEvent.click(screen.getByRole("option", { name: /AI: Run Multi-Agent Team Roundtable/ }));
      expect(getWorkbenchState().rightOpen).toBe(true);
      expect(getWorkbenchState().rightTab).toBe("threads");

      pressCtrlShiftP();
      fireEvent.change(screen.getByPlaceholderText(/Jump to view/), { target: { value: ">AI: Switch Provider & Model" } });
      fireEvent.click(screen.getByRole("option", { name: /AI: Switch Provider & Model/ }));
      expect(getWorkbenchState().rightTab).toBe("chat");
      expect(getWorkbenchState().aiSettingsOpen).toBe(true);

      pressCtrlShiftP();
      fireEvent.change(screen.getByPlaceholderText(/Jump to view/), { target: { value: ">Terminal: Toggle Integrated Terminal" } });
      fireEvent.click(screen.getByRole("option", { name: /Terminal: Toggle Integrated Terminal/ }));
      expect(getWorkbenchState().bottomOpen).toBe(true);
      expect(getWorkbenchState().bottomTab).toBe("pty");

      pressCtrlShiftP();
      fireEvent.change(screen.getByPlaceholderText(/Jump to view/), { target: { value: ">Preferences: Open Settings" } });
      fireEvent.click(screen.getByRole("option", { name: /Preferences: Open Settings/ }));
      expect(settingsSpy).toHaveBeenCalledTimes(1);

      pressCtrlShiftP();
      fireEvent.change(screen.getByPlaceholderText(/Jump to view/), { target: { value: ">Governance: Open Governance & Cells" } });
      fireEvent.click(screen.getByRole("option", { name: /Governance: Open Governance & Cells/ }));
      expect(window.location.hash).toBe("#/governance");

      pressCtrlShiftP();
      fireEvent.change(screen.getByPlaceholderText(/Jump to view/), { target: { value: ">Explorer: Refresh Atlas Tree" } });
      fireEvent.click(screen.getByRole("option", { name: /Explorer: Refresh Atlas Tree/ }));
      expect(getWorkbenchState().activitySection).toBe("explorer");
      expect(refreshSpy).toHaveBeenCalledTimes(1);

      pressCtrlShiftP();
      fireEvent.change(screen.getByPlaceholderText(/Jump to view/), { target: { value: ">View: Reset Panel Layout Sizes" } });
      fireEvent.click(screen.getByRole("option", { name: /View: Reset Panel Layout Sizes/ }));
      expect(resetSpy).toHaveBeenCalledTimes(1);

      pressCtrlShiftP();
      fireEvent.change(screen.getByPlaceholderText(/Jump to view/), { target: { value: ">Help: Keyboard Shortcuts" } });
      fireEvent.click(screen.getByRole("option", { name: /Help: Keyboard Shortcuts/ }));
      expect(shortcutsSpy).toHaveBeenCalledTimes(1);
    } finally {
      window.removeEventListener("aide:atlas-refresh", refreshSpy);
      window.removeEventListener("aide:reset-layout", resetSpy);
      window.removeEventListener("aide:open-shortcuts", shortcutsSpy);
      window.removeEventListener("loom:open-settings", settingsSpy);
    }
  });

  it("switches mode pill for > commands, : go to line, and ? workspace search", () => {
    render(<CommandPalette />);
    pressCtrlK();
    const input = screen.getByPlaceholderText(/Jump to view/);
    expect(screen.getByTestId("palette-mode-pill").textContent).toBe("Commands");

    fireEvent.change(input, { target: { value: ">" } });
    expect(screen.getByTestId("palette-mode-pill").textContent).toBe("Commands");

    fireEvent.change(input, { target: { value: ":42" } });
    expect(screen.getByTestId("palette-mode-pill").textContent).toBe("Go to Line");

    fireEvent.change(input, { target: { value: "?TODO" } });
    expect(screen.getByTestId("palette-mode-pill").textContent).toBe("Search");
  });

  it("dispatches loom:goto-line on Enter for valid :number and guards invalid input", () => {
    const gotoSpy = vi.fn();
    window.addEventListener("loom:goto-line", gotoSpy);
    try {
      render(<CommandPalette />);
      pressCtrlP();
      const input = screen.getByPlaceholderText(/Jump to view/);

      fireEvent.change(input, { target: { value: ":" } });
      expect(screen.getByText(/Type a line number/)).toBeTruthy();
      fireEvent.keyDown(input, { key: "Enter" });
      expect(gotoSpy).not.toHaveBeenCalled();
      expect(getState().paletteOpen).toBe(true);

      fireEvent.change(input, { target: { value: ":0" } });
      expect(screen.getByText(/Enter a positive line number/)).toBeTruthy();
      fireEvent.keyDown(input, { key: "Enter" });
      expect(gotoSpy).not.toHaveBeenCalled();

      fireEvent.change(input, { target: { value: ":abc" } });
      expect(screen.getByText(/Enter a positive line number/)).toBeTruthy();
      fireEvent.keyDown(input, { key: "Enter" });
      expect(gotoSpy).not.toHaveBeenCalled();

      fireEvent.change(input, { target: { value: ":128" } });
      expect(screen.getByRole("option", { name: /Go to line 128/ })).toBeTruthy();
      fireEvent.keyDown(input, { key: "Enter" });
      expect(gotoSpy).toHaveBeenCalledTimes(1);
      expect((gotoSpy.mock.calls[0][0] as CustomEvent<{ line: number }>).detail).toEqual({ line: 128 });
      expect(getState().paletteOpen).toBe(false);
    } finally {
      window.removeEventListener("loom:goto-line", gotoSpy);
    }
  });

  it("dispatches loom:search-workspace on Enter for ?query and guards empty query", () => {
    const searchSpy = vi.fn();
    window.addEventListener("loom:search-workspace", searchSpy);
    try {
      render(<CommandPalette />);
      pressCtrlP();
      const input = screen.getByPlaceholderText(/Jump to view/);

      fireEvent.change(input, { target: { value: "?" } });
      expect(screen.getByText(/Type text to search across the workspace/)).toBeTruthy();
      fireEvent.keyDown(input, { key: "Enter" });
      expect(searchSpy).not.toHaveBeenCalled();
      expect(getState().paletteOpen).toBe(true);

      fireEvent.change(input, { target: { value: "?useEffect" } });
      expect(screen.getByRole("option", { name: /Search workspace for "useEffect"/ })).toBeTruthy();
      fireEvent.keyDown(input, { key: "Enter" });
      expect(searchSpy).toHaveBeenCalledTimes(1);
      expect((searchSpy.mock.calls[0][0] as CustomEvent<{ query: string }>).detail).toEqual({ query: "useEffect" });
      expect(getState().paletteOpen).toBe(false);
    } finally {
      window.removeEventListener("loom:search-workspace", searchSpy);
    }
  });
});

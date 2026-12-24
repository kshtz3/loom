// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import {
  DEFAULT_BOTTOM_HEIGHT,
  DEFAULT_LEFT_WIDTH,
  DEFAULT_RIGHT_WIDTH,
  MAX_BOTTOM_HEIGHT,
  MAX_LEFT_WIDTH,
  MAX_RIGHT_WIDTH,
  MIN_BOTTOM_HEIGHT,
  MIN_LEFT_WIDTH,
  MIN_RIGHT_WIDTH,
  getWorkbenchState,
  resetWorkbenchLayout,
  resetWorkbenchState,
  setBottomHeight,
  setLeftWidth,
  setRightWidth,
} from "../src/core/workbench-store.ts";
import { ResizeHandle } from "../src/workbench/resize-handle.tsx";

beforeEach(() => {
  localStorage.clear();
  resetWorkbenchState();
  document.body.classList.remove("wb-resizing");
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  document.body.classList.remove("wb-resizing");
});

describe("workbench-store resize dimensions", () => {
  it("exposes expected defaults and clamps left, right, and bottom sizes", () => {
    expect(getWorkbenchState().leftWidth).toBe(DEFAULT_LEFT_WIDTH);
    expect(getWorkbenchState().rightWidth).toBe(DEFAULT_RIGHT_WIDTH);
    expect(getWorkbenchState().bottomHeight).toBe(DEFAULT_BOTTOM_HEIGHT);

    setLeftWidth(90);
    expect(getWorkbenchState().leftWidth).toBe(MIN_LEFT_WIDTH);
    expect(localStorage.getItem("aide_wb_left_w")).toBe(String(MIN_LEFT_WIDTH));

    setLeftWidth(900);
    expect(getWorkbenchState().leftWidth).toBe(MAX_LEFT_WIDTH);
    expect(localStorage.getItem("aide_wb_left_w")).toBe(String(MAX_LEFT_WIDTH));

    setRightWidth(100);
    expect(getWorkbenchState().rightWidth).toBe(MIN_RIGHT_WIDTH);
    expect(localStorage.getItem("aide_wb_right_w")).toBe(String(MIN_RIGHT_WIDTH));

    setRightWidth(999);
    expect(getWorkbenchState().rightWidth).toBe(MAX_RIGHT_WIDTH);
    expect(localStorage.getItem("aide_wb_right_w")).toBe(String(MAX_RIGHT_WIDTH));

    setBottomHeight(40);
    expect(getWorkbenchState().bottomHeight).toBe(MIN_BOTTOM_HEIGHT);
    expect(localStorage.getItem("aide_wb_bottom_h")).toBe(String(MIN_BOTTOM_HEIGHT));

    setBottomHeight(800);
    expect(getWorkbenchState().bottomHeight).toBe(MAX_BOTTOM_HEIGHT);
    expect(localStorage.getItem("aide_wb_bottom_h")).toBe(String(MAX_BOTTOM_HEIGHT));
  });

  it("resets layout dimensions to defaults and persists them", () => {
    setLeftWidth(340);
    setRightWidth(420);
    setBottomHeight(310);

    resetWorkbenchLayout();

    const state = getWorkbenchState();
    expect(state.leftWidth).toBe(DEFAULT_LEFT_WIDTH);
    expect(state.rightWidth).toBe(DEFAULT_RIGHT_WIDTH);
    expect(state.bottomHeight).toBe(DEFAULT_BOTTOM_HEIGHT);
    expect(localStorage.getItem("aide_wb_left_w")).toBe(String(DEFAULT_LEFT_WIDTH));
    expect(localStorage.getItem("aide_wb_right_w")).toBe(String(DEFAULT_RIGHT_WIDTH));
    expect(localStorage.getItem("aide_wb_bottom_h")).toBe(String(DEFAULT_BOTTOM_HEIGHT));
  });

  it("loads persisted dimensions on store initialization and guards undefined localStorage", async () => {
    localStorage.setItem("aide_wb_left_w", "312");
    localStorage.setItem("aide_wb_right_w", "9999");
    localStorage.setItem("aide_wb_bottom_h", "not-a-number");

    vi.resetModules();
    const freshStore = await import("../src/core/workbench-store.ts");
    expect(freshStore.getWorkbenchState().leftWidth).toBe(312);
    expect(freshStore.getWorkbenchState().rightWidth).toBe(MAX_RIGHT_WIDTH);
    expect(freshStore.getWorkbenchState().bottomHeight).toBe(DEFAULT_BOTTOM_HEIGHT);

    vi.stubGlobal("localStorage", undefined);
    vi.resetModules();
    const noStorageStore = await import("../src/core/workbench-store.ts");
    expect(noStorageStore.getWorkbenchState().leftWidth).toBe(DEFAULT_LEFT_WIDTH);
    noStorageStore.setLeftWidth(300);
    expect(noStorageStore.getWorkbenchState().leftWidth).toBe(300);
    noStorageStore.resetWorkbenchLayout();
    expect(noStorageStore.getWorkbenchState().leftWidth).toBe(DEFAULT_LEFT_WIDTH);
  });
});

function dispatchPointer(target: EventTarget, type: string, clientX: number, extra?: Record<string, unknown>): void {
  const ev = new Event(type, { bubbles: true, cancelable: true });
  Object.defineProperty(ev, "clientX", { value: clientX });
  Object.defineProperty(ev, "button", { value: 0 });
  Object.defineProperty(ev, "pointerId", { value: extra?.pointerId ?? 1 });
  target.dispatchEvent(ev);
}

describe("ResizeHandle", () => {
  it("renders accessible separator attributes without inline styles", () => {
    render(
      <ResizeHandle
        orientation="vertical"
        ariaLabel="Resize left sidebar"
        value={272}
        min={180}
        max={520}
        onChange={vi.fn()}
        onReset={vi.fn()}
      />,
    );

    const sep = screen.getByRole("separator", { name: "Resize left sidebar" });
    expect(sep.getAttribute("aria-orientation")).toBe("vertical");
    expect(sep.getAttribute("aria-valuemin")).toBe("180");
    expect(sep.getAttribute("aria-valuemax")).toBe("520");
    expect(sep.getAttribute("aria-valuenow")).toBe("272");
    expect(sep.getAttribute("tabindex")).toBe("0");
    expect(sep.getAttribute("style")).toBeNull();
    expect(sep.classList.contains("wb-resize-handle")).toBe(true);
    expect(sep.classList.contains("vertical")).toBe(true);
  });

  it("handles keyboard arrows, Shift modifier, Home, End, and Enter", () => {
    const onChange = vi.fn();
    const onReset = vi.fn();
    render(
      <ResizeHandle
        orientation="vertical"
        ariaLabel="Resize left sidebar"
        value={272}
        min={180}
        max={520}
        onChange={onChange}
        onReset={onReset}
      />,
    );

    const sep = screen.getByRole("separator", { name: "Resize left sidebar" });
    fireEvent.keyDown(sep, { key: "ArrowRight" });
    expect(onChange).toHaveBeenLastCalledWith(288);

    fireEvent.keyDown(sep, { key: "ArrowLeft" });
    expect(onChange).toHaveBeenLastCalledWith(256);

    fireEvent.keyDown(sep, { key: "ArrowRight", shiftKey: true });
    expect(onChange).toHaveBeenLastCalledWith(320);

    fireEvent.keyDown(sep, { key: "ArrowLeft", shiftKey: true });
    expect(onChange).toHaveBeenLastCalledWith(224);

    fireEvent.keyDown(sep, { key: "Home" });
    expect(onChange).toHaveBeenLastCalledWith(180);

    fireEvent.keyDown(sep, { key: "End" });
    expect(onChange).toHaveBeenLastCalledWith(520);

    fireEvent.keyDown(sep, { key: "Enter" });
    expect(onReset).toHaveBeenCalledTimes(1);
  });

  it("supports inverted horizontal keyboard resize and double-click reset", () => {
    const onChange = vi.fn();
    const onReset = vi.fn();
    render(
      <ResizeHandle
        orientation="horizontal"
        ariaLabel="Resize bottom drawer"
        value={240}
        min={120}
        max={560}
        inverted
        onChange={onChange}
        onReset={onReset}
      />,
    );

    const sep = screen.getByRole("separator", { name: "Resize bottom drawer" });
    fireEvent.keyDown(sep, { key: "ArrowUp" });
    expect(onChange).toHaveBeenLastCalledWith(256);

    fireEvent.keyDown(sep, { key: "ArrowDown", shiftKey: true });
    expect(onChange).toHaveBeenLastCalledWith(192);

    fireEvent.doubleClick(sep);
    expect(onReset).toHaveBeenCalledTimes(1);
  });

  it("computes pointer drag deltas, clamps bounds, and toggles wb-resizing class", () => {
    const onChange = vi.fn();
    const { rerender, unmount } = render(
      <ResizeHandle
        orientation="vertical"
        ariaLabel="Resize left sidebar"
        value={272}
        min={180}
        max={520}
        onChange={onChange}
        onReset={vi.fn()}
      />,
    );

    const sep = screen.getByRole("separator", { name: "Resize left sidebar" });
    act(() => {
      dispatchPointer(sep, "pointerdown", 272, { pointerId: 1 });
    });
    expect(document.body.classList.contains("wb-resizing")).toBe(true);
    expect(sep.classList.contains("active")).toBe(true);

    act(() => {
      dispatchPointer(window, "pointermove", 330);
    });
    expect(onChange).toHaveBeenLastCalledWith(330);

    act(() => {
      dispatchPointer(window, "pointermove", 900);
    });
    expect(onChange).toHaveBeenLastCalledWith(520);

    act(() => {
      dispatchPointer(window, "pointerup", 900);
    });
    expect(document.body.classList.contains("wb-resizing")).toBe(false);
    expect(sep.classList.contains("active")).toBe(false);

    rerender(
      <ResizeHandle
        orientation="vertical"
        ariaLabel="Resize right dock"
        value={368}
        min={260}
        max={640}
        inverted
        onChange={onChange}
        onReset={vi.fn()}
      />,
    );

    const rightSep = screen.getByRole("separator", { name: "Resize right dock" });
    act(() => {
      dispatchPointer(rightSep, "pointerdown", 500, { pointerId: 2 });
    });
    act(() => {
      dispatchPointer(window, "pointermove", 455);
    });
    expect(onChange).toHaveBeenLastCalledWith(413);

    unmount();
    expect(document.body.classList.contains("wb-resizing")).toBe(false);
  });
});

// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getState, setState } from "../src/core/store.ts";
import { getWorkbenchState, resetWorkbenchState, setBottomTab } from "../src/core/workbench-store.ts";
import { AppShell } from "../src/shell/app-shell.tsx";
import { ActivityBar } from "../src/workbench/activity-bar.tsx";
import { BottomDrawer } from "../src/workbench/bottom-drawer.tsx";
import { StatusBar } from "../src/workbench/status-bar.tsx";
import { ok, stubFetch } from "./support/fetch-stub.ts";

beforeEach(() => {
  window.location.hash = "#/command";
  resetWorkbenchState();
  setState({
    token: "tok",
    desktopSessionActive: false,
    needsLogin: false,
    projectId: "proj-1",
    projects: [{ id: "proj-1", name: "Loom", root_path: "/work/loom" }],
    health: { status: "ok", db: true, ollama: true, runners_online: 1 },
    sseConnected: true,
    paletteOpen: false,
    estopActive: false,
    toasts: [],
    navOpen: false,
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("IDE Chrome Polish (Task 26.1)", () => {
  it("declutters the title bar with a search icon-only button and no duplicate SSE, Settings, or Autonomy controls", () => {
    stubFetch((url) => {
      if (url === "/api/projects/proj-1") return ok({ autonomy_mode: "assisted" });
      return ok([]);
    });

    const { container } = render(
      <AppShell activePath="/command">
        <div>Surface</div>
      </AppShell>,
    );

    const header = container.querySelector("header.wb-titlebar") as HTMLElement;
    expect(header).toBeTruthy();

    const searchBtn = screen.getByRole("button", { name: "Search or run command (Ctrl+Shift+P)" });
    expect(searchBtn.className).toContain("wb-tb-icon-btn");
    expect(searchBtn.className).toContain("wb-tb-search-icon");
    expect((searchBtn.textContent || "").trim()).toBe("");
    expect(header.textContent).not.toContain("Search or jump");
    expect(header.textContent).not.toContain("SSE: Live");
    expect(header.textContent).not.toContain("SSE: Polling");
    expect(header.querySelector('button[aria-label="Open governance settings"]')).toBeNull();
    expect(header.querySelector('select[aria-label="Autonomy mode"]')).toBeNull();
    expect(header.querySelector('button')?.closest("header")).toBe(header);

    const healthBtn = screen.getByRole("button", { name: /System:\s*Healthy/i });
    expect(header.contains(healthBtn)).toBe(true);

    fireEvent.click(searchBtn);
    expect(getState().paletteOpen).toBe(true);

    // Desktop-only IDE menubar is hidden in browser Command Dashboard mode.
    expect(screen.queryByRole("menuitem", { name: "View" })).toBeNull();

    expect(container.innerHTML).not.toContain("style=");
    expect(container.innerHTML).not.toMatch(/[\u2013\u2014]/);
  });

  it("places the Settings gear button in the bottom-right StatusBar group and opens Settings modal", async () => {
    const calls = stubFetch((url, init) => {
      if (init?.method === "PATCH" && url === "/api/projects/proj-1/autonomy-mode") {
        return ok({ autonomy_mode: "supervised_autonomous" });
      }
      if (url === "/api/projects/proj-1") {
        return ok({ autonomy_mode: "assisted" });
      }
      return ok([]);
    });

    const settingsSpy = vi.fn();
    window.addEventListener("loom:open-settings", settingsSpy);

    try {
      const { container } = render(<StatusBar />);
      const footer = screen.getByRole("contentinfo", { name: "IDE Status Bar" });
      const groups = footer.querySelectorAll(".wb-status-group");
      const rightGroup = groups[groups.length - 1];
      const settingsBtn = screen.getByRole("button", { name: "Settings" });
      expect(rightGroup.contains(settingsBtn)).toBe(true);
      expect(settingsBtn.getAttribute("title")).toBe("Open Settings");

      fireEvent.click(settingsBtn);
      expect(settingsSpy).toHaveBeenCalledTimes(1);

      const autonomySelect = screen.getByLabelText("Autonomy mode") as HTMLSelectElement;
      await waitFor(() => {
        expect(autonomySelect.value).toBe("assisted");
      });

      fireEvent.change(autonomySelect, { target: { value: "supervised_autonomous" } });
      await waitFor(() => {
        expect(calls).toContain("PATCH /api/projects/proj-1/autonomy-mode");
        expect(autonomySelect.value).toBe("supervised_autonomous");
      });

      expect(footer.textContent).toContain("Stream Live");
      expect(container.innerHTML).not.toContain("style=");
      expect(container.innerHTML).not.toMatch(/[\u2013\u2014]/);
    } finally {
      window.removeEventListener("loom:open-settings", settingsSpy);
    }
  });

  it("exposes Browser Preview and Extensions buttons in ActivityBar", () => {
    const extSpy = vi.fn();
    window.addEventListener("loom:open-extensions-sidebar", extSpy);

    try {
      const { container } = render(<ActivityBar />);

      const browserBtn = screen.getByRole("button", { name: "Browser Preview" });
      const extBtn = screen.getByRole("button", { name: "Extensions" });
      expect(browserBtn).toBeTruthy();
      expect(extBtn).toBeTruthy();

      fireEvent.click(browserBtn);
      expect(window.location.hash).toBe("#/browser");

      fireEvent.click(extBtn);
      expect(extSpy).toHaveBeenCalledTimes(1);

      expect(container.innerHTML).not.toContain("style=");
      expect(container.innerHTML).not.toMatch(/[\u2013\u2014]/);
    } finally {
      window.removeEventListener("loom:open-extensions-sidebar", extSpy);
    }
  });

  it("exposes New Terminal and Browser quick-launch actions in BottomDrawer", () => {
    stubFetch(() => ok([]));
    setBottomTab("logs", true);
    const beforePtyCount = getWorkbenchState().ptyTabIds.length;

    const { container } = render(<BottomDrawer />);

    const newTermBtn = screen.getByRole("button", { name: "New Terminal" });
    const browserBtn = screen.getByRole("button", { name: "Browser" });
    expect(newTermBtn).toBeTruthy();
    expect(browserBtn).toBeTruthy();

    fireEvent.click(newTermBtn);
    expect(getWorkbenchState().ptyTabIds.length).toBe(beforePtyCount + 1);
    expect(getWorkbenchState().bottomTab).toBe("pty");

    fireEvent.click(browserBtn);
    expect(window.location.hash).toBe("#/browser");

    expect(container.innerHTML).not.toContain("style=");
    expect(container.innerHTML).not.toMatch(/[\u2013\u2014]/);
  });
});

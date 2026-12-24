// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getState, setState } from "../src/core/store.ts";
import { AppShell } from "../src/shell/app-shell.tsx";
import { fail, lastToast, ok, stubFetch } from "./support/fetch-stub.ts";

function renderShell() {
  return render(
    <AppShell activePath="/command">
      <p>child view</p>
    </AppShell>,
  );
}

function signIn(value: string): void {
  const input = screen.getByPlaceholderText("Paste LOOM_API_TOKEN");
  expect(document.activeElement).toBe(input);
  fireEvent.change(input, { target: { value } });
  fireEvent.click(screen.getByRole("button", { name: "Connect" }));
}

beforeEach(() => {
  setState({ token: "", needsLogin: true, estopActive: false, projectId: "", projects: [], toasts: [], navOpen: false });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("AppShell sign-in", () => {
  it("exchanges a password for an access token", async () => {
    const calls = stubFetch((url) => {
      if (url === "/api/auth/login") return ok({ access_token: "issued-session-token" });
      if (url === "/api/projects") return ok([]);
      return undefined;
    });
    renderShell();
    expect(screen.getByText("child view")).toBeTruthy();
    signIn("operator-password");
    await waitFor(() => expect(lastToast()).toBe("Signed in to AIDE"));
    expect(getState().token).toBe("issued-session-token");
    expect(calls).toContain("POST /api/auth/login");
  });

  it("uses a pasted JWT when the password login is refused", async () => {
    stubFetch((url) => {
      if (url === "/api/auth/login") return fail("not a password", 401);
      if (url === "/api/projects") return ok([]);
      return undefined;
    });
    renderShell();
    signIn("eyJfake.token.value");
    await waitFor(() => expect(lastToast()).toBe("Signed in to AIDE"));
    expect(getState().token).toBe("eyJfake.token.value");
  });

  it("clears the token and reports a refused login", async () => {
    stubFetch((url) => (url === "/api/auth/login" ? fail("Invalid credentials", 403) : undefined));
    renderShell();
    signIn("wrong-password");
    await waitFor(() => expect(lastToast()).toBe("Invalid credentials"));
    expect(getState().token).toBe("");
  });

  it("ignores an empty submission", () => {
    const calls = stubFetch(() => undefined);
    renderShell();
    signIn("   ");
    expect(calls).toHaveLength(0);
  });
});

describe("AppShell emergency stop", () => {
  beforeEach(() => {
    setState({ token: "tok", needsLogin: false });
  });

  it("activates and then releases the platform kill switch", async () => {
    const calls = stubFetch((_url, init) => (init?.method === "POST" ? ok({}) : undefined));
    renderShell();
    fireEvent.click(screen.getByRole("button", { name: /Emergency stop/ }));
    fireEvent.click(screen.getByRole("button", { name: "Stop All" }));
    await waitFor(() => expect(getState().estopActive).toBe(true));
    expect(calls).toContain("POST /api/system/kill-switch/activate");
    expect(screen.getByText(/Emergency stop is active/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Release stop/ }));
    fireEvent.click(screen.getByRole("button", { name: "Release" }));
    await waitFor(() => expect(getState().estopActive).toBe(false));
    expect(calls).toContain("POST /api/system/kill-switch/release");
    expect(lastToast()).toBe("Emergency stop released");
  });

  it("keeps the modal open and reports a refused kill switch, and cancel closes it", async () => {
    stubFetch((_url, init) => (init?.method === "POST" ? fail("Kill switch offline", 503) : undefined));
    renderShell();
    fireEvent.click(screen.getByRole("button", { name: /Emergency stop/ }));
    fireEvent.click(screen.getByRole("button", { name: "Stop All" }));
    await waitFor(() => expect(lastToast()).toBe("Kill switch offline"));
    expect(getState().estopActive).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("button", { name: "Stop All" })).toBeNull();
  });

  it("opens the palette and the mobile drawer from the top bar", () => {
    stubFetch(() => undefined);
    renderShell();
    fireEvent.click(screen.getByRole("button", { name: /Search or run command/ }));
    expect(getState().paletteOpen).toBe(true);
    setState({ paletteOpen: false });
    const width = window.innerWidth;
    window.innerWidth = 500;
    fireEvent.click(screen.getByRole("button", { name: /navigation/ }));
    expect(getState().navOpen).toBe(true);
    window.innerWidth = width;
  });
});

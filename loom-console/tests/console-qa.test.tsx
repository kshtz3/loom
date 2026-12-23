// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

const monacoMock = vi.hoisted(() => ({
  loaderConfig: vi.fn(),
  monacoObj: { editor: { create: vi.fn() }, __localBundle: true },
}));

vi.mock("monaco-editor", () => monacoMock.monacoObj);
vi.mock("@monaco-editor/react", () => ({
  default: ({ path, value, language }: { path?: string; value?: string; language?: string }) => (
    <div data-testid="monaco-editor" data-path={path} data-language={language}>
      {value}
    </div>
  ),
  DiffEditor: ({ original, modified, language }: { original?: string; modified?: string; language?: string }) => (
    <div data-testid="monaco-diff" data-language={language}>
      <span>{original}</span>
      <span>{modified}</span>
    </div>
  ),
  loader: { config: monacoMock.loaderConfig },
}));

import {
  setApiToken,
  setUnauthorizedHandler,
  subscribeSse,
  type SseEvent,
} from "../src/core/api-client.ts";
import { THEME_OPTIONS, setState } from "../src/core/store.ts";
import { ROUTES } from "../src/routes.ts";
import { AppShell } from "../src/shell/app-shell.tsx";
import { IdeWorkbenchView } from "../src/views/ide-workbench.tsx";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  setApiToken("");
  setUnauthorizedHandler(null);
  setState({
    token: "",
    needsLogin: true,
    health: null,
    projects: [],
    projectId: "",
  });
});

function makeSseStream(chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(encoder.encode(chunk));
      }
      controller.close();
    },
  });
}

describe("Authenticated fetch() SSE", () => {
  it("sends Authorization Bearer header, parses frames, and reconnects with Last-Event-ID", async () => {
    setApiToken("test-bearer-token");
    const calls: { url: string; headers: Headers }[] = [];
    let attempt = 0;

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      attempt += 1;
      calls.push({ url: String(input), headers: new Headers(init?.headers) });
      if (attempt === 1) {
        return {
          ok: true,
          status: 200,
          body: makeSseStream([
            ": connected\n\n",
            "id: 42\nevent: task.updated\ndata: {\"ok\":true}\n\n",
          ]),
        } as Response;
      }
      return {
        ok: true,
        status: 200,
        body: makeSseStream(["id: 43\nevent: ping\ndata: {\"step\":2}\n\n"]),
      } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);

    const received: SseEvent[] = [];
    const close = subscribeSse("/api/v1/events", {
      retryDelayMs: 10,
      onEvent: (evt) => {
        received.push(evt);
        if (received.length >= 2) {
          close();
        }
      },
    });

    await waitFor(() => {
      expect(received).toHaveLength(2);
    });

    expect(calls).toHaveLength(2);
    expect(calls[0].url).toBe("/api/v1/events");
    expect(calls[0].headers.get("Authorization")).toBe("Bearer test-bearer-token");
    expect(calls[0].headers.get("Accept")).toBe("text/event-stream");
    expect(calls[0].headers.get("Last-Event-ID")).toBeNull();

    expect(calls[1].headers.get("Authorization")).toBe("Bearer test-bearer-token");
    expect(calls[1].headers.get("Last-Event-ID")).toBe("42");

    expect(received[0]).toEqual({ id: "42", event: "task.updated", data: "{\"ok\":true}" });
    expect(received[1]).toEqual({ id: "43", event: "ping", data: "{\"step\":2}" });
  });

  it("invokes onUnauthorized and stops reconnecting on 401", async () => {
    const onUnauth = vi.fn();
    const onError = vi.fn();
    setUnauthorizedHandler(onUnauth);

    const fetchMock = vi.fn(async () => ({
      ok: false,
      status: 401,
      body: null,
    }) as Response);
    vi.stubGlobal("fetch", fetchMock);

    const close = subscribeSse("/api/v1/events", {
      retryDelayMs: 10,
      onEvent: vi.fn(),
      onError,
    });

    await waitFor(() => {
      expect(onUnauth).toHaveBeenCalledTimes(1);
    });
    expect(onError).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    close();
  });
});

describe("SystemStatusPill and consolidated navigation", () => {
  it("renders compact SystemStatusPill states and toggles breakdown popover", () => {
    setState({ token: "tok", needsLogin: false, health: null });
    render(
      <AppShell activePath="/command">
        <div>Body</div>
      </AppShell>,
    );
    expect(screen.getByText("Connecting...")).toBeTruthy();

    act(() => {
      setState({
        health: { status: "ok", db: true, ollama: true, runners_online: 2 },
      });
    });
    const pillBtn = screen.getByRole("button", { name: /System:\s*Healthy/i });
    expect(pillBtn.className).toContain("good");
    expect(pillBtn.closest(".status-wrap")?.querySelector('[role="status"]')).toBeNull();

    fireEvent.click(pillBtn);
    const popover = pillBtn.closest(".status-wrap")?.querySelector('[role="status"]') as HTMLElement;
    expect(popover).toBeTruthy();
    expect(popover.textContent).toContain("API");
    expect(popover.textContent).toContain("Database");
    expect(popover.textContent).toContain("Ollama");
    expect(popover.textContent).toContain("Runners");
    expect(popover.textContent).toContain("2");

    act(() => {
      setState({
        health: { status: "error", db: false, ollama: false, runners_online: 0 },
      });
    });
    const degradedBtn = screen.getByRole("button", { name: /System:\s*Degraded/i });
    expect(degradedBtn.className).toContain("bad");
  });

  it("exposes primary Blueprint sidebar navigation routes including Messages and retires /ide", () => {
    const navRoutes = ROUTES.filter((r) => r.nav);
    expect(navRoutes).toHaveLength(5);
    expect(navRoutes.map((r) => r.path)).toEqual([
      "/command",
      "/projects",
      "/approvals",
      "/governance",
      "/messages",
    ]);

    setState({ token: "tok", needsLogin: false });
    render(
      <AppShell activePath="/command">
        <div>Body</div>
      </AppShell>,
    );
    const primaryAside = screen.getByRole("complementary", { name: "Primary" });
    const links = primaryAside.querySelectorAll("nav.nav a");
    expect(links).toHaveLength(5);
  });
});

describe("THEME_OPTIONS curation", () => {
  it("exposes exactly 5 curated themes", () => {
    expect(THEME_OPTIONS).toHaveLength(5);
    expect(THEME_OPTIONS.map((t) => t.id)).toEqual([
      "dark",
      "monochrome",
      "medium",
      "light",
      "serenity",
    ]);
  });
});

describe("Read-only IdeWorkbenchView", () => {
  it("renders read-only file preview without Save button or editable textarea", async () => {
    setState({
      token: "tok",
      needsLogin: false,
      projectId: "proj-1",
      projects: [{ id: "proj-1", name: "Loom", root_path: "/workspace/loom" }],
    });

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      let data: unknown = [];
      if (url.includes("/files/content")) {
        data = { content: "export const hello = 'world';" };
      } else if (url.includes("/files?")) {
        data = { entries: [{ name: "README.md", path: "README.md", is_dir: false }] };
      } else if (url.includes("/git/diff")) {
        data = { diff: "" };
      }
      return {
        ok: true,
        status: 200,
        text: async () => JSON.stringify({ ok: true, data }),
      } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);

    const { container } = render(<IdeWorkbenchView />);

    await waitFor(() => {
      expect(screen.getByLabelText("Read-only file preview")).toBeTruthy();
    });

    expect(screen.getByText("Read-only")).toBeTruthy();
    expect(container.querySelector("textarea:not(.chat-input):not(.chat-composer-textarea)")).toBeNull();
    expect(screen.queryByRole("button", { name: /save/i })).toBeNull();
  });
});

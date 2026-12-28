// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

const monacoMock = vi.hoisted(() => ({
  loaderConfig: vi.fn(),
  monacoObj: { editor: { create: vi.fn() }, __localBundle: true },
}));

vi.mock("monaco-editor", () => monacoMock.monacoObj);
vi.mock("@monaco-editor/react", () => ({
  default: ({
    path,
    value,
    language,
    options,
    onChange,
  }: {
    path?: string;
    value?: string;
    language?: string;
    options?: { readOnly?: boolean };
    onChange?: (next: string) => void;
  }) => (
    <div
      data-testid="monaco-editor"
      data-path={path}
      data-language={language}
      data-readonly={String(Boolean(options?.readOnly))}
    >
      <span>{value}</span>
      <input
        aria-label="Mock editor buffer"
        value={value ?? ""}
        readOnly={Boolean(options?.readOnly)}
        onChange={(e) => onChange?.(e.target.value)}
      />
    </div>
  ),
  DiffEditor: ({ original, modified, language }: { original?: string; modified?: string; language?: string }) => (
    <div data-testid="monaco-diff" data-language={language}>
      <span>{original}</span>
      <span>{modified}</span>
    </div>
  ),
  loader: {
    config: monacoMock.loaderConfig,
  },
}));

import * as apiClient from "../src/core/api-client.ts";
import { apiRequest, setApiToken } from "../src/core/api-client.ts";
import {
  getState,
  resetStreamTopics,
  setState,
  setToken,
  startEventStream,
  stopEventStream,
  STREAM_TOPICS,
} from "../src/core/store.ts";
import {
  getWorkbenchState,
  openFileTab,
  resetWorkbenchState,
  selectActivitySection,
  setAiModelSelection,
  setBottomTab,
  setEditorCursor,
  setRightTab,
} from "../src/core/workbench-store.ts";
import { ROUTES } from "../src/routes.ts";
import { AppShell } from "../src/shell/app-shell.tsx";
import { ChatPanel } from "../src/ui/chat-panel.tsx";
import { McpClientBridgeCard } from "../src/ui/mcp-client-bridge-card.tsx";
import { MonacoCodePane, MonacoDiffPane } from "../src/ui/monaco-code-pane.tsx";
import { PtyTerminalPane } from "../src/ui/pty-terminal-pane.tsx";
import { AgentTopologyCanvas } from "../src/workbench/agent-topology-canvas.tsx";
import { VoiceBar } from "../src/workbench/voice-bar.tsx";

class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

class DOMMatrixStub {
  m22 = 1;
  a = 1;
  b = 0;
  c = 0;
  d = 1;
  e = 0;
  f = 0;
  isIdentity = true;
}

beforeEach(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
  vi.stubGlobal("DOMMatrix", DOMMatrixStub);
  localStorage.clear();
  stopEventStream();
  resetStreamTopics();
  resetWorkbenchState();
  setApiToken("");
  setState({
    token: "tok-aide",
    desktopSessionActive: false,
    needsLogin: false,
    projectId: "proj-1",
    projects: [{ id: "proj-1", name: "AIDE Core", root_path: "/work/aide" }],
    health: { status: "ok", db: true, ollama: true, runners_online: 1, sonar: "OK" },
    estopActive: false,
    sseConnected: false,
    toasts: [],
    navOpen: false,
  });
});

afterEach(() => {
  cleanup();
  stopEventStream();
  delete (window as unknown as { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__;
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function jsonOk(data: unknown, status = 200): Response {
  return new Response(JSON.stringify({ ok: true, data }), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("AIDE Wave 4 Core Bridges & Multiplexed SSE", () => {
  it("configures @monaco-editor/react loader with local monaco package and renders diff pane without inline CSS", () => {
    expect(monacoMock.loaderConfig).toHaveBeenCalledWith({ monaco: monacoMock.monacoObj });
    const { container } = render(
      <>
        <MonacoCodePane path="src/main.ts" value="const x = 1;" />
        <MonacoDiffPane path="src/main.ts" original="const x = 1;" modified="const x = 2;" />
      </>,
    );
    expect(screen.getByTestId("monaco-editor").getAttribute("data-language")).toBe("typescript");
    expect(screen.getByTestId("monaco-diff").textContent).toContain("const x = 2;");
    expect(container.innerHTML).not.toContain("style=");
  });

  it("keeps bearer tokens out of localStorage in Tauri Desktop mode and routes fetch/SSE via IPC", async () => {
    const invoke = vi.fn(async (cmd: string) => {
      if (cmd === "api_fetch") return { status: 200, body: JSON.stringify({ ok: true, data: { ok: true } }) };
      if (cmd === "api_sse_subscribe") return "sub-42";
      return null;
    });
    (window as unknown as { __TAURI_INTERNALS__: { invoke: typeof invoke } }).__TAURI_INTERNALS__ = { invoke };

    setToken("secret-desktop-jwt", "http://localhost:7060");
    expect(localStorage.getItem("loom_api_token")).toBeNull();
    expect(getState().token).toBe("");
    expect(getState().desktopSessionActive).toBe(true);
    expect(invoke).toHaveBeenCalledWith("session_set", {
      server_url: "http://localhost:7060",
      token: "secret-desktop-jwt",
    });

    const data = await apiRequest<{ ok: boolean }>("/api/ping");
    expect(data).toEqual({ ok: true });
    expect(invoke).toHaveBeenCalledWith("api_fetch", { method: "GET", path: "/api/ping", body: undefined });

    startEventStream("proj-1");
    await waitFor(() => {
      expect(invoke).toHaveBeenCalledWith(
        "api_sse_subscribe",
        expect.objectContaining({ path: "/api/v1/events?project_id=proj-1" }),
      );
    });

    setToken("");
    expect(invoke).toHaveBeenCalledWith("session_clear");
    expect(getState().desktopSessionActive).toBe(false);
  });

  it("multiplexes all 11 typed SSE topics through a single /api/v1/events connection", () => {
    let capturedOpts: apiClient.SseOptions | null = null;
    const spy = vi.spyOn(apiClient, "subscribeSse").mockImplementation((_path, opts) => {
      capturedOpts = opts;
      return vi.fn();
    });

    setToken("tok-live");
    startEventStream("proj-1");
    expect(spy).toHaveBeenCalledTimes(1);

    for (const [idx, topic] of STREAM_TOPICS.entries()) {
      capturedOpts!.onEvent({
        id: `evt-${idx}`,
        event: topic,
        data: JSON.stringify({
          event_id: `evt-${idx}`,
          type: topic,
          summary: `Frame for ${topic}`,
          data: topic === "topology_flow" ? { source: "orchestrator:aide", target: "agent:fe", edge_id: "e:1" } : {},
        }),
      });
    }

    const st = getState();
    for (const topic of STREAM_TOPICS) {
      expect(st.streamTopics[topic]).toHaveLength(1);
      expect(st.streamTopics[topic][0].summary).toBe(`Frame for ${topic}`);
    }
  });
});

describe("AIDE Branding, MCP Port 7061 & PTY Elevation", () => {
  it("rebrands MCP Bridge to AIDE on port 7061 and ChatPanel to AIDE Orchestrator", () => {
    const { container } = render(
      <>
        <McpClientBridgeCard activeToken="lmcp_demo" />
        <ChatPanel projectId="proj-1" />
      </>,
    );
    expect(screen.getByText("AIDE MCP Bridge")).toBeTruthy();
    expect(container.textContent).toContain(":7061/mcp/");
    expect(container.textContent).not.toContain(":7063/");
    expect(screen.getAllByText("AIDE Orchestrator").length).toBeGreaterThanOrEqual(1);
    expect(container.innerHTML).not.toContain("style=");
  });

  it("opens Admin Terminal confirmation modal in Desktop mode and audits elevation via IPC proxy", async () => {
    const invoke = vi.fn(async (cmd: string, args?: Record<string, unknown>) => {
      if (cmd === "pty_spawn") return "pty-session-1";
      if (cmd === "launch_admin_terminal") return { launched: true, os: "windows", method: "uac_runas" };
      if (cmd === "api_fetch" && args?.path === "/api/audit/desktop-event") {
        return { status: 201, body: JSON.stringify({ ok: true, data: { id: 1 } }) };
      }
      return { status: 200, body: JSON.stringify({ ok: true, data: {} }) };
    });
    (window as unknown as { __TAURI_INTERNALS__: { invoke: typeof invoke } }).__TAURI_INTERNALS__ = { invoke };

    render(<PtyTerminalPane cwd="d:/work/aide" />);
    fireEvent.click(screen.getByRole("button", { name: /Admin Terminal/i }));
    expect(screen.getByText("Confirm Administrator Terminal Elevation")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /Confirm Elevate/i }));
    await waitFor(() => {
      expect(invoke).toHaveBeenCalledWith("launch_admin_terminal", { cwd: "d:/work/aide", confirmed: true });
      expect(invoke).toHaveBeenCalledWith(
        "api_fetch",
        expect.objectContaining({ method: "POST", path: "/api/audit/desktop-event" }),
      );
    });
  });
});

describe("5-Region AIDE Workbench Shell, Atlas Explorer, Topology & Voice Bar", () => {
  it("keeps all 20 route tabs alive, opens Atlas file into Monaco tab, and switches Bottom/Right docks", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/files/map")) {
          return jsonOk({
            cache_hit: true,
            files: [{ path: "src/app.tsx", name: "app.tsx", ext: ".tsx", size: 420 }],
            symbols: [{ symbol: "src.app.App", name: "App", kind: "function", file_path: "src/app.tsx", lineno: 1 }],
          });
        }
        if (url.includes("/files/content")) {
          return jsonOk({ content: "export function App() { return null; }" });
        }
        if (url.includes("/ledger")) {
          return jsonOk({
            ledger_path: "verify/ledger.tsv",
            verified_count: 2,
            stale_count: 1,
            entries: [{ entry_id: "e1", status: "stale", file_paths: ["src/app.tsx"], combined_sha256: "abc123" }],
          });
        }
        if (url.includes("/threads")) {
          return jsonOk([{ id: "th-1", project_id: "proj-1", title: "Wave 4 Sync", message_count: 1 }]);
        }
        if (url.includes("/topology")) {
          return jsonOk({
            project_id: "proj-1",
            nodes: [
              { id: "orchestrator:aide", tier: "orchestrator", label: "AIDE Orchestrator", position: { x: 0, y: 0 }, data: { loop_status: "running" } },
              { id: "agent:fe", tier: "specialists", label: "Frontend Engineer", position: { x: 260, y: 0 }, data: { state: "connected" } },
            ],
            edges: [{ id: "e:orch->fe", source: "orchestrator:aide", target: "agent:fe", label: "build", animated: true }],
          });
        }
        return jsonOk([]);
      }),
    );

    expect(ROUTES).toHaveLength(20);

    const { container } = render(
      <AppShell
        activePath="/command"
        renderRoute={(path) => <div data-route={path}>Mounted {path}</div>}
      >
        <div>fallback</div>
      </AppShell>,
    );

    expect(screen.getByText("Loom Command")).toBeTruthy();
    expect(screen.getByRole("contentinfo", { name: "IDE Status Bar" })).toBeTruthy();
    expect(container.innerHTML).not.toContain("style=");

    // Atlas Explorer opens file into Center Workbench Monaco tab
    act(() => {
      selectActivitySection("explorer");
    });
    await waitFor(() => {
      expect(screen.getByText("Valkey Hit")).toBeTruthy();
      expect(screen.getByText("app.tsx")).toBeTruthy();
    });
    fireEvent.click(screen.getByTitle("src/app.tsx"));
    await waitFor(() => {
      expect(screen.getByTestId("monaco-editor").textContent).toContain("export function App()");
    });

    // Bottom Drawer switches between Proof Ledger and Activity
    act(() => {
      setBottomTab("ledger", true);
    });
    await waitFor(() => {
      expect(screen.getByText("verify/ledger.tsv")).toBeTruthy();
      expect(screen.getByText("e1")).toBeTruthy();
    });

    // Right Dock switches between Orchestrator Chat, Threads, and Topology
    act(() => {
      setRightTab("threads", true);
    });
    await waitFor(() => {
      expect(screen.getByText("Wave 4 Sync")).toBeTruthy();
    });

    act(() => {
      setRightTab("chat", true);
    });
    expect(screen.getByLabelText("Voice steering bar")).toBeTruthy();

    // Opening extra file tab preserves mounted route tab in keep-alive host
    act(() => {
      openFileTab("README.md", "README.md", "# AIDE", true, "api-valkey");
    });
    expect(container.querySelector('[data-route="/command"]')).toBeTruthy();
    expect(container.innerHTML).not.toContain("style=");
  });

  it("renders @xyflow/react AgentTopologyCanvas with click-to-inspect node details", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        jsonOk({
          project_id: "proj-1",
          nodes: [
            { id: "orchestrator:aide", tier: "orchestrator", label: "AIDE Orchestrator", position: { x: 0, y: 0 }, data: { loop_status: "running", loop_phase: "execute" } },
            { id: "gate:auditor", tier: "checkers_gates", label: "Auditor Gate", position: { x: 300, y: 0 }, data: { status: "pass" } },
          ],
          edges: [{ id: "e:1", source: "orchestrator:aide", target: "gate:auditor", label: "verify", animated: true }],
        }),
      ),
    );

    const { container } = render(<AgentTopologyCanvas projectId="proj-1" />);
    await waitFor(() => {
      expect(screen.getByText("AIDE Orchestrator")).toBeTruthy();
      expect(screen.getByText("Auditor Gate")).toBeTruthy();
    });

    fireEvent.click(screen.getByText("Auditor Gate"));
    await waitFor(() => {
      expect(screen.getByRole("region", { name: "Selected topology node inspector" })).toBeTruthy();
      expect(screen.getByText(/gate:auditor/)).toBeTruthy();
    });
    // ReactFlow manages internal transform/a11y styles; our custom nodes & inspector have zero inline styles
    const customNodes = container.querySelectorAll(".wb-topo-node, .wb-topo-inspector");
    expect(customNodes.length).toBeGreaterThanOrEqual(2);
    customNodes.forEach((el) => {
      expect(el.outerHTML).not.toContain("style=");
    });
  });

  it("renders VoiceBar gracefully when SpeechRecognition and MediaRecorder are unavailable", () => {
    const onTranscript = vi.fn();
    const onToggleTts = vi.fn();
    render(<VoiceBar onTranscript={onTranscript} ttsEnabled={false} onToggleTts={onToggleTts} />);
    expect(screen.getByText(/Voice API unavailable/i)).toBeTruthy();
    const ptt = screen.getByRole("button", { name: /Start push-to-talk/i }) as HTMLButtonElement;
    expect(ptt.disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: /Enable spoken replies/i }));
    expect(onToggleTts).toHaveBeenCalledTimes(1);
  });
});

describe("Task 24.4 Antigravity Titlebar, Collapsible Explorer, Editable Save & Status Bar", () => {
  it("renders single IDE menu bar, keyboard panel toggles, and custom desktop window controls", async () => {
    const invoke = vi.fn(async (cmd: string) => {
      if (cmd === "plugin:window|is_maximized") return false;
      if (cmd === "workspace_pick_folder") return "d:/work/demo";
      if (cmd === "workspace_list_dir") {
        return [{ name: "main.ts", path: "main.ts", is_dir: false, size: 120 }];
      }
      if (cmd === "workspace_read_file") {
        return { path: "main.ts", content: "export function greet() { return 1; }" };
      }
      if (cmd === "workspace_write_file") return null;
      return null;
    });
    (window as unknown as { __TAURI_INTERNALS__: { invoke: typeof invoke } }).__TAURI_INTERNALS__ = { invoke };

    const { container } = render(
      <AppShell activePath="/command">
        <div>Main Surface</div>
      </AppShell>,
    );

    // Right AI Chat dock is open by default on launch
    expect(getWorkbenchState().rightOpen).toBe(true);

    // Single IDE menu bar with 7 menus
    for (const label of ["File", "Edit", "View", "Go", "Run", "Terminal", "Help"]) {
      expect(screen.getByRole("menuitem", { name: label })).toBeTruthy();
    }

    // Open File dropdown and verify items
    fireEvent.click(screen.getByRole("menuitem", { name: "File" }));
    expect(screen.getByRole("menuitem", { name: /Open Folder/i })).toBeTruthy();
    expect(screen.getByRole("menuitem", { name: /Save/i })).toBeTruthy();

    // Custom desktop window controls invoke Tauri plugin:window commands
    fireEvent.click(screen.getByRole("button", { name: "Minimize window" }));
    fireEvent.click(screen.getByRole("button", { name: "Maximize window" }));
    fireEvent.click(screen.getByRole("button", { name: "Close window" }));
    await waitFor(() => {
      expect(invoke).toHaveBeenCalledWith("plugin:window|minimize");
      expect(invoke).toHaveBeenCalledWith("plugin:window|toggle_maximize");
      expect(invoke).toHaveBeenCalledWith("plugin:window|close");
    });

    // Global keyboard shortcuts toggle Left, Bottom, and Right panels
    const leftBefore = getWorkbenchState().leftOpen;
    fireEvent.keyDown(window, { key: "b", ctrlKey: true });
    expect(getWorkbenchState().leftOpen).toBe(!leftBefore);

    const bottomBefore = getWorkbenchState().bottomOpen;
    fireEvent.keyDown(window, { key: "j", ctrlKey: true });
    expect(getWorkbenchState().bottomOpen).toBe(!bottomBefore);

    const rightBefore = getWorkbenchState().rightOpen;
    fireEvent.keyDown(window, { key: "b", ctrlKey: true, altKey: true });
    expect(getWorkbenchState().rightOpen).toBe(!rightBefore);

    // Open local folder via Explorer toolbar and edit + save file via workspace_write_file
    act(() => {
      selectActivitySection("explorer");
    });
    fireEvent.click(screen.getByRole("button", { name: "Open Folder..." }));
    await waitFor(() => {
      expect(invoke).toHaveBeenCalledWith("workspace_pick_folder");
      expect(screen.getByText("main.ts")).toBeTruthy();
    });

    fireEvent.click(screen.getByTitle("main.ts"));
    await waitFor(() => {
      expect(screen.getByTestId("monaco-editor").getAttribute("data-readonly")).toBe("false");
    });

    const buf = screen.getByLabelText("Mock editor buffer");
    fireEvent.change(buf, { target: { value: "export function greet() { return 2; }" } });
    fireEvent.keyDown(window, { key: "s", ctrlKey: true });
    await waitFor(() => {
      expect(invoke).toHaveBeenCalledWith("workspace_write_file", {
        root: "d:/work/demo",
        rel_path: "main.ts",
        content: "export function greet() { return 2; }",
      });
    });

    expect(container.innerHTML).not.toContain("style=");
  });

  it("supports collapsible folder tree, active-file outline, timeline commits, editable API Save & status bar metadata", async () => {
    const writes: { url: string; method: string; body: unknown }[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (init?.method === "PUT" && url.includes("/files/content")) {
          writes.push({
            url,
            method: "PUT",
            body: init.body ? JSON.parse(String(init.body)) : null,
          });
          return jsonOk({ project_id: "proj-1", path: "src/app.tsx", size: 48 });
        }
        if (url.includes("/files/map")) {
          return jsonOk({
            cache_hit: false,
            files: [
              { path: "src/app.tsx", name: "app.tsx", ext: ".tsx", size: 420 },
              { path: "docs/guide.md", name: "guide.md", ext: ".md", size: 120 },
            ],
            symbols: [],
          });
        }
        if (url.includes("/files/content")) {
          return jsonOk({ content: "export function AlphaView() {\n  return null;\n}\n" });
        }
        if (url.includes("/git/status")) {
          return jsonOk({ branch: "feat/ide-shell", staged: [], unstaged: ["src/app.tsx"], untracked: [] });
        }
        if (url.includes("/git/commits")) {
          return jsonOk([{ sha: "abcdef123456", author: "dev", timestamp: new Date().toISOString(), subject: "Polish titlebar" }]);
        }
        return jsonOk([]);
      }),
    );

    const { container } = render(
      <AppShell activePath="/command">
        <div>Home</div>
      </AppShell>,
    );

    act(() => {
      selectActivitySection("explorer");
      setAiModelSelection("nvidia", "nvidia/nemotron-3.5-super-vl-120b");
    });

    await waitFor(() => {
      expect(screen.getByText("app.tsx")).toBeTruthy();
      expect(screen.getByText("guide.md")).toBeTruthy();
    });

    // Git modified badge appears on unstaged file
    expect(screen.getByLabelText("Git status M")).toBeTruthy();

    // Collapse All hides nested files until expanded again
    fireEvent.click(screen.getByRole("button", { name: "Collapse All" }));
    expect(screen.queryByText("app.tsx")).toBeNull();
    fireEvent.click(screen.getByTitle("src"));
    expect(screen.getByText("app.tsx")).toBeTruthy();

    // Open Timeline accordion and verify real commit from /git/commits
    fireEvent.click(screen.getByRole("button", { name: /TIMELINE/i }));
    await waitFor(() => {
      expect(screen.getByText("Polish titlebar")).toBeTruthy();
    });

    // Open file editable, verify breadcrumbs + Outline + Status Bar metadata
    fireEvent.click(screen.getByTitle("src/app.tsx"));
    await waitFor(() => {
      expect(screen.getByLabelText("Editor breadcrumbs")).toBeTruthy();
      expect(screen.getByText("AlphaView")).toBeTruthy();
    });

    act(() => {
      setEditorCursor(3, 14);
    });

    const statusBar = screen.getByRole("contentinfo", { name: "IDE Status Bar" });
    expect(statusBar.textContent).toContain("Ln 3, Col 14");
    expect(statusBar.textContent).toContain("UTF-8");
    expect(statusBar.textContent).toContain("LF");
    expect(statusBar.textContent).toContain("typescript");
    expect(statusBar.textContent).toContain("feat/ide-shell");
    expect(statusBar.textContent).toContain("nvidia: nvidia/nemotron-3.5-super-vl-120b");

    // Edit and click Save (Ctrl+S) in breadcrumbs
    fireEvent.change(screen.getByLabelText("Mock editor buffer"), {
      target: { value: "export function AlphaView() { return 1; }" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save app.tsx" }));
    await waitFor(() => {
      expect(writes).toHaveLength(1);
      expect(writes[0]).toEqual({
        url: "/api/projects/proj-1/files/content",
        method: "PUT",
        body: { path: "src/app.tsx", content: "export function AlphaView() { return 1; }" },
      });
    });

    // Dirty indicator cleared after save
    expect(screen.queryByRole("button", { name: "Save app.tsx" })).toBeNull();
    expect(container.innerHTML).not.toContain("style=");
  });
});

// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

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

import { setState } from "../src/core/store.ts";
import { GovernanceView } from "../src/views/governance-view.tsx";
import { IdeWorkbenchView } from "../src/views/ide-workbench.tsx";
import { MessagesView } from "../src/views/messages-view.tsx";
import { OrchestratorView } from "../src/views/orchestrator-view.tsx";
import { ScreenshotsView, TerminalView } from "../src/views/platform-views.tsx";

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

function jsonOk(data: unknown, status = 200): Response {
  return new Response(JSON.stringify({ ok: true, data }), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

beforeEach(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
  vi.stubGlobal("DOMMatrix", DOMMatrixStub);
  setState({
    token: "tok-aide",
    desktopSessionActive: false,
    needsLogin: false,
    projectId: "proj-1",
    projects: [{ id: "proj-1", name: "AIDE Core", root_path: "/work/aide" }],
    toasts: [],
    liveEvents: [],
  });
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("Wave 4 Shard F3 Views Upgrade", () => {
  it("IdeWorkbenchView uses MonacoCodePane/DiffPane, recursive dirs, Atlas RepoMap, Wiki & Cache, and Proof Ledger", async () => {
    const calls: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method || "GET";
        calls.push(`${method} ${url}`);
        if (url === "/api/projects/proj-1/files?path=.") {
          return jsonOk({ entries: [{ name: "src", path: "src", is_dir: true }, { name: "README.md", path: "README.md", is_dir: false }] });
        }
        if (url === "/api/projects/proj-1/files?path=src") {
          return jsonOk({ entries: [{ name: "main.ts", path: "src/main.ts", is_dir: false }] });
        }
        if (url.startsWith("/api/projects/proj-1/files/content")) {
          return jsonOk({ content: "export const aide = true;" });
        }
        if (url === "/api/projects/proj-1/files/map") {
          return jsonOk({ cache_hit: true, files: [{ path: "src/main.ts", language: "ts", bytes: 42 }], symbols: [] });
        }
        if (url === "/api/projects/proj-1/git/diff") {
          return jsonOk({ diff: "--- a/src/main.ts\n+++ b/src/main.ts\n-const a = 1;\n+const a = 2;" });
        }
        if (url === "/api/projects/proj-1/git/conflicts") {
          return jsonOk({ conflicts: [] });
        }
        if (url === "/api/projects/proj-1/wiki") {
          return jsonOk({
            cache_hit: true,
            cache_key: "aide:wiki:proj-1:overview",
            layers: {
              raw_sources: { workspace_count: 2, db_count: 1, items: [] },
              compiled_wiki: { workspace_count: 3, db_count: 0, page_count: 3, pages: [{ title: "Architecture", path: "docs/arch.md" }] },
              schema: { index: [{ title: "Architecture", ref: "docs/arch.md" }] },
            },
          });
        }
        if (url === "/api/projects/proj-1/wiki/query" && method === "POST") {
          return jsonOk({ answer: "Valkey caches wiki pages.", cache_hit: false, sources: [{ title: "Architecture", path: "docs/arch.md", layer: "compiled_wiki", snippet: "3-layer wiki" }] });
        }
        if (url === "/api/projects/proj-1/wiki/audit" && method === "POST") {
          return jsonOk({ healthy: true, broken_refs: [], stale_claims: [], contradictions: [] });
        }
        if (url === "/api/projects/proj-1/ledger") {
          return jsonOk({ verified_count: 1, stale_count: 0, total: 1, entries: [{ entry_id: "proof-1", status: "verified", combined_sha256: "abcdef123456", file_paths: ["src/main.ts"], note: "initial" }] });
        }
        if (url === "/api/projects/proj-1/ledger/verify" && method === "POST") {
          return jsonOk({ entry_id: "proof-2", status: "verified" });
        }
        return jsonOk([]);
      }),
    );

    const { container } = render(<IdeWorkbenchView />);
    expect(await screen.findByLabelText("Read-only file preview")).toBeTruthy();
    expect(screen.getByTestId("monaco-editor")).toBeTruthy();

    // Recursive directory navigation
    fireEvent.click(screen.getByRole("button", { name: "src/" }));
    expect(await screen.findByRole("button", { name: "main.ts" })).toBeTruthy();
    expect(screen.getByRole("button", { name: /\.\. \(src\)/i })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "main.ts" }));
    await waitFor(() => expect(screen.getByTestId("monaco-editor").textContent).toContain("export const aide = true;"));

    // Atlas RepoMap tab
    fireEvent.click(screen.getByRole("button", { name: /Atlas Map/i }));
    await waitFor(() => expect(calls).toContain("GET /api/projects/proj-1/files/map"));

    // MonacoDiffPane tab
    fireEvent.click(screen.getByRole("button", { name: /Diff View/i }));
    expect(screen.getByTestId("monaco-diff").textContent).toContain("const a = 2;");

    // 3-Layer Wiki & Redis Cache tab
    fireEvent.click(screen.getByRole("button", { name: /Wiki & Cache/i }));
    expect(await screen.findByText("Architecture")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Query project wiki"), { target: { value: "Valkey" } });
    fireEvent.click(screen.getByRole("button", { name: /^Query$/i }));
    expect(await screen.findByText("Valkey caches wiki pages.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Audit Wiki/i }));
    await waitFor(() => expect(calls).toContain("POST /api/projects/proj-1/wiki/audit"));

    // Verifier Proof Ledger tab
    fireEvent.click(screen.getByRole("button", { name: /Proof Ledger/i }));
    expect(await screen.findByText("proof-1")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Proof entry ID"), { target: { value: "proof-2" } });
    fireEvent.change(screen.getByLabelText("Proof file paths"), { target: { value: "src/main.ts" } });
    fireEvent.click(screen.getByRole("button", { name: /Verify Proof/i }));
    await waitFor(() => expect(calls).toContain("POST /api/projects/proj-1/ledger/verify"));

    expect(container.innerHTML).not.toContain("style=");
  });

  it("TerminalView and ScreenshotsView call real backend APIs without fake stubs", async () => {
    const calls: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method || "GET";
        calls.push(`${method} ${url}`);
        if (url === "/api/projects/proj-1/containers") return jsonOk([{ id: "c-1", name: "aide-box", status: "running" }]);
        if (url === "/api/projects/proj-1/terminal/sessions") return jsonOk([{ id: "s-1", project_id: "proj-1", container_id: "c-1", cwd: "/work/aide", status: "active", buffer: "$ ready\n" }]);
        if (url.endsWith("/exec")) return jsonOk({ output: "ok", buffer: "$ ready\n$ pwd\n/work/aide\n" });
        if (url === "/api/projects/proj-1/screenshots") return jsonOk([{ id: "sc-1", project_id: "proj-1", source: "qa", storage_ref: "/work/aide/.loom/screenshots/sc-1.png" }]);
        if (url.endsWith("/analyze")) return jsonOk({ id: "sc-1", analysis: "Clean layout" });
        return jsonOk([]);
      }),
    );

    const { unmount } = render(<TerminalView />);
    expect(await screen.findByText(/AIDE Core - Sandbox Shell/i)).toBeTruthy();
    const cmdInput = screen.getByPlaceholderText(/Enter command/i);
    fireEvent.change(cmdInput, { target: { value: "pwd" } });
    fireEvent.submit(cmdInput.closest("form") as HTMLFormElement);
    await waitFor(() => expect(calls).toContain("POST /api/projects/proj-1/terminal/sessions/s-1/exec"));
    expect(document.body.textContent).not.toContain("[queued for");
    unmount();

    render(<ScreenshotsView />);
    expect(await screen.findByText("sc-1")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Analyze" }));
    await waitFor(() => expect(calls).toContain("POST /api/projects/proj-1/screenshots/sc-1/analyze"));
  });

  it("OrchestratorView triggers Dispatch Now, switches to Agent Topology, and renders VoiceBar", async () => {
    const calls: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method || "GET";
        calls.push(`${method} ${url}`);
        if (url === "/api/orchestrator/dispatch" && method === "POST") {
          return jsonOk({ dispatch: "runs=2 ide=0 sandbox=2" });
        }
        if (url === "/api/projects/proj-1/topology") {
          return jsonOk({
            project_id: "proj-1",
            nodes: [{ id: "orch-1", tier: "orchestrator", label: "AIDE Orchestrator", data: { status: "active" } }],
            edges: [],
          });
        }
        return jsonOk([]);
      }),
    );

    const { container } = render(<OrchestratorView />);
    expect(screen.getByRole("heading", { name: "AIDE Supervisor Orchestrator" })).toBeTruthy();
    expect(screen.getByRole("button", { name: /voice input/i })).toBeTruthy();
    expect(screen.getByRole("button", { name: /spoken replies/i })).toBeTruthy();
    expect(container.innerHTML).not.toContain("style=");

    fireEvent.click(screen.getByRole("button", { name: /Dispatch Now/i }));
    await waitFor(() => expect(calls).toContain("POST /api/orchestrator/dispatch"));

    fireEvent.click(screen.getByRole("tab", { name: /Agent Topology/i }));
    await waitFor(() => expect(calls).toContain("GET /api/projects/proj-1/topology"));
    expect(await screen.findByText("AIDE Orchestrator")).toBeTruthy();
  });

  it("GovernanceView modular tabs and MessagesView Group Discussions render cleanly without inline CSS", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/api/credentials") return jsonOk([{ id: "cr-1", provider: "nvidia", masked: "...nv01", budget_cents: 1000 }]);
        if (url === "/api/projects/proj-1/threads") return jsonOk([{ id: "th-1", project_id: "proj-1", title: "Release Sync", status: "open", message_count: 1 }]);
        if (url.includes("/threads/th-1/messages")) return jsonOk([{ id: "tm-1", thread_id: "th-1", seq: 1, sender_kind: "agent", sender_label: "architect", message_type: "note", mentions: [], content: "Topology frozen" }]);
        if (url === "/api/agents?project_id=proj-1") return jsonOk([{ id: "ag-1", display_name: "Architect", runtime: "aide", state: "connected", project_id: "proj-1" }]);
        if (url === "/api/scheduler/jobs") return jsonOk({ jobs: [], last_tick_age_seconds: 1 });
        if (url === "/api/settings") return jsonOk({ values: {}, ranges: {} });
        return jsonOk([]);
      }),
    );

    const gov = render(<GovernanceView />);
    expect(await screen.findByText("Encrypted API Key Cells")).toBeTruthy();
    expect(gov.container.innerHTML).not.toContain("style=");
    gov.unmount();

    const msg = render(<MessagesView />);
    expect(await screen.findByText("AIDE Agent Social Feed")).toBeTruthy();
    expect(await screen.findByText("Group Discussions")).toBeTruthy();
    expect(await screen.findByText("Release Sync")).toBeTruthy();
    expect(msg.container.innerHTML).not.toContain("style=");
  });
});

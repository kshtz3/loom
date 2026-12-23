// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { setApiToken } from "../src/core/api-client.ts";
import { setState } from "../src/core/store.ts";
import { resetWorkbenchState, setLocalWorkspace } from "../src/core/workbench-store.ts";
import { AtlasExplorerPane, clearAtlasExplorerCache } from "../src/workbench/atlas-explorer-pane.tsx";

function jsonOk(data: unknown, status = 200): Response {
  return new Response(JSON.stringify({ ok: true, data }), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function createDeferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  clearAtlasExplorerCache();
  resetWorkbenchState();
  setApiToken("tok-cache-test");
  setState({
    token: "tok-cache-test",
    desktopSessionActive: false,
    needsLogin: false,
    projectId: "proj-cache",
    projects: [{ id: "proj-cache", name: "Cache Repo", root_path: "/work/cache" }],
    toasts: [],
  });
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  delete (window as unknown as { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__;
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("Task 25.2 Atlas Explorer SWR Cache & Lazy Folder Loading", () => {
  it("renders cached files, git status, and commits immediately on remount without blank flash or refetch", async () => {
    let mapCalls = 0;
    let gitStatusCalls = 0;
    let gitCommitsCalls = 0;

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/files/map")) {
        mapCalls += 1;
        return jsonOk({
          cache_hit: true,
          files: [{ path: "src/cached.tsx", name: "cached.tsx", ext: ".tsx", size: 256 }],
          symbols: [{ symbol: "Cached", name: "Cached", kind: "function", file_path: "src/cached.tsx", lineno: 1 }],
        });
      }
      if (url.includes("/git/status")) {
        gitStatusCalls += 1;
        return jsonOk({ branch: "main", staged: [], unstaged: ["src/cached.tsx"], untracked: [] });
      }
      if (url.includes("/git/commits")) {
        gitCommitsCalls += 1;
        return jsonOk([{ sha: "deadbeef1234", author: "dev", timestamp: new Date().toISOString(), subject: "Initial cache" }]);
      }
      return jsonOk([]);
    });
    vi.stubGlobal("fetch", fetchMock);

    const first = render(<AtlasExplorerPane projectId="proj-cache" projectName="Cache Repo" />);
    await waitFor(() => {
      expect(screen.getByText("cached.tsx")).toBeTruthy();
      expect(screen.getByLabelText("Git status M")).toBeTruthy();
    });
    expect(mapCalls).toBe(1);
    expect(gitStatusCalls).toBe(1);
    expect(gitCommitsCalls).toBe(1);
    expect(sessionStorage.getItem("aide_atlas_cache_v1:api:proj-cache")).toBeTruthy();

    first.unmount();

    // Remount within 30s TTL: must render cached content synchronously with zero blank flash and zero network calls
    const second = render(<AtlasExplorerPane projectId="proj-cache" projectName="Cache Repo" />);
    expect(screen.queryByText("Scanning workspace...")).toBeNull();
    expect(screen.getByText("cached.tsx")).toBeTruthy();
    expect(screen.getByLabelText("Git status M")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /TIMELINE/i }));
    expect(screen.getByText("Initial cache")).toBeTruthy();

    await act(async () => {
      await Promise.resolve();
    });
    expect(mapCalls).toBe(1);
    expect(gitStatusCalls).toBe(1);
    expect(gitCommitsCalls).toBe(1);
    expect(second.container.innerHTML).not.toContain("style=");
  });

  it("silently refreshes stale (>30s) sessionStorage cache in background without showing blank/scanning state", async () => {
    vi.useFakeTimers();
    const baseNow = new Date("2026-12-23T12:00:00Z").getTime();
    vi.setSystemTime(baseNow);

    sessionStorage.setItem(
      "aide_atlas_cache_v1:api:proj-cache",
      JSON.stringify({
        updatedAt: baseNow - 35_000,
        gitUpdatedAt: baseNow - 35_000,
        files: [{ path: "src/stale.ts", name: "stale.ts", ext: ".ts", size: 100 }],
        localEntries: [],
        loadedDirs: [],
        symbols: [],
        gitMap: {},
        commits: [],
        cacheHit: true,
        source: "api-valkey",
      }),
    );

    const mapDeferred = createDeferred<Response>();
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/files/map")) return mapDeferred.promise;
        if (url.includes("/git/status")) return jsonOk({ branch: "main", staged: [], unstaged: [], untracked: [] });
        if (url.includes("/git/commits")) return jsonOk([]);
        return jsonOk([]);
      }),
    );

    render(<AtlasExplorerPane projectId="proj-cache" projectName="Cache Repo" />);

    // Cached entry paints immediately with zero Scanning banner even while background fetch is pending
    expect(screen.getByText("stale.ts")).toBeTruthy();
    expect(screen.queryByText("Scanning workspace...")).toBeNull();

    await act(async () => {
      mapDeferred.resolve(
        jsonOk({
          cache_hit: false,
          files: [{ path: "src/fresh.ts", name: "fresh.ts", ext: ".ts", size: 150 }],
          symbols: [],
        }),
      );
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(screen.getByText("fresh.ts")).toBeTruthy();
  });

  it("caches per-directory local folder expansions and shows per-dir loading indicator on first fetch", async () => {
    const dirCalls: (string | null)[] = [];
    const subDeferred = createDeferred<{ name: string; path: string; is_dir: boolean; size: number }[]>();

    const invoke = vi.fn(async (cmd: string, args?: Record<string, unknown>) => {
      if (cmd === "workspace_list_dir") {
        const rel = (args?.rel_path as string | null | undefined) ?? null;
        dirCalls.push(rel);
        if (rel === null) {
          return [
            { name: "src", path: "src", is_dir: true, size: 0 },
            { name: "README.md", path: "README.md", is_dir: false, size: 64 },
          ];
        }
        if (rel === "src") {
          return subDeferred.promise;
        }
        return [];
      }
      return null;
    });
    (window as unknown as { __TAURI_INTERNALS__: { invoke: typeof invoke } }).__TAURI_INTERNALS__ = { invoke };
    setLocalWorkspace("d:/work/local-repo");

    const { container } = render(<AtlasExplorerPane projectId="" />);
    await waitFor(() => {
      expect(screen.getByText("src")).toBeTruthy();
      expect(screen.getByText("README.md")).toBeTruthy();
    });
    expect(dirCalls).toEqual([null]);

    // First expand of "src": shows compact dirLoading indicator and invokes workspaceListDir once
    fireEvent.click(screen.getByTitle("src"));
    expect(screen.getByLabelText("Loading src")).toBeTruthy();
    expect(dirCalls).toEqual([null, "src"]);

    await act(async () => {
      subDeferred.resolve([{ name: "index.ts", path: "src/index.ts", is_dir: false, size: 120 }]);
      await Promise.resolve();
    });
    await waitFor(() => {
      expect(screen.getByText("index.ts")).toBeTruthy();
      expect(screen.queryByLabelText("Loading src")).toBeNull();
    });

    // Collapse then expand "src" again: must hit loadedDirsRef cache (no second workspaceListDir call)
    fireEvent.click(screen.getByTitle("src"));
    expect(screen.queryByText("index.ts")).toBeNull();

    fireEvent.click(screen.getByTitle("src"));
    expect(screen.getByText("index.ts")).toBeTruthy();
    expect(dirCalls).toEqual([null, "src"]);
    expect(container.innerHTML).not.toContain("style=");
  });

  it("invalidates cache and fetches fresh data on explicit Refresh and create/rename/delete", async () => {
    let rootVersion = 1;
    let srcVersion = 1;
    const dirCalls: (string | null)[] = [];

    const invoke = vi.fn(async (cmd: string, args?: Record<string, unknown>) => {
      if (cmd === "workspace_list_dir") {
        const rel = (args?.rel_path as string | null | undefined) ?? null;
        dirCalls.push(rel);
        if (rel === null) {
          return rootVersion === 1
            ? [{ name: "src", path: "src", is_dir: true, size: 0 }]
            : [
                { name: "src", path: "src", is_dir: true, size: 0 },
                { name: "added.txt", path: "added.txt", is_dir: false, size: 12 },
              ];
        }
        if (rel === "src") {
          return srcVersion === 1
            ? [{ name: "v1.ts", path: "src/v1.ts", is_dir: false, size: 10 }]
            : [{ name: "v2.ts", path: "src/v2.ts", is_dir: false, size: 20 }];
        }
        return [];
      }
      if (cmd === "workspace_create_entry") {
        rootVersion = 2;
        return null;
      }
      if (cmd === "workspace_rename_entry") {
        srcVersion = 2;
        return null;
      }
      if (cmd === "workspace_delete_entry") {
        rootVersion = 1;
        return null;
      }
      return null;
    });
    (window as unknown as { __TAURI_INTERNALS__: { invoke: typeof invoke } }).__TAURI_INTERNALS__ = { invoke };
    setLocalWorkspace("d:/work/refresh-repo");

    render(<AtlasExplorerPane projectId="" />);
    await waitFor(() => expect(screen.getByText("src")).toBeTruthy());

    // Expand src -> v1.ts, then collapse src
    fireEvent.click(screen.getByTitle("src"));
    await waitFor(() => expect(screen.getByText("v1.ts")).toBeTruthy());
    fireEvent.click(screen.getByTitle("src"));
    expect(dirCalls).toEqual([null, "src"]);

    // Explicit Refresh clears SWR + loadedDirsRef cache and fetches fresh data
    rootVersion = 2;
    srcVersion = 2;
    fireEvent.click(screen.getByRole("button", { name: "Refresh Atlas Explorer" }));
    await waitFor(() => expect(screen.getByText("added.txt")).toBeTruthy());

    // Expanding src after Refresh must re-fetch (not serve stale v1.ts)
    fireEvent.click(screen.getByTitle("src"));
    await waitFor(() => expect(screen.getByText("v2.ts")).toBeTruthy());
    expect(dirCalls).toEqual([null, "src", null, "src"]);

    // Create / Rename / Delete invalidate cache and reload
    fireEvent.click(screen.getByRole("button", { name: "New File" }));
    const newInput = screen.getByLabelText("New file name");
    fireEvent.change(newInput, { target: { value: "created.ts" } });
    fireEvent.submit(newInput.closest("form")!);
    await waitFor(() => expect(invoke).toHaveBeenCalledWith("workspace_create_entry", {
      root: "d:/work/refresh-repo",
      rel_path: "created.ts",
      is_dir: false,
    }));

    fireEvent.click(screen.getByRole("button", { name: "Rename v2.ts" }));
    const renameInput = screen.getByLabelText("Rename v2.ts");
    fireEvent.change(renameInput, { target: { value: "v3.ts" } });
    fireEvent.submit(renameInput.closest("form")!);
    await waitFor(() => expect(invoke).toHaveBeenCalledWith("workspace_rename_entry", {
      root: "d:/work/refresh-repo",
      old_rel_path: "src/v2.ts",
      new_rel_path: "src/v3.ts",
    }));

    fireEvent.click(screen.getByRole("button", { name: "Delete added.txt" }));
    await waitFor(() => expect(invoke).toHaveBeenCalledWith("workspace_delete_entry", {
      root: "d:/work/refresh-repo",
      rel_path: "added.txt",
    }));
  });

  it("debounces rapid filter typing by 120ms without intermediate tree filtering", async () => {
    vi.useFakeTimers();
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/files/map")) {
          return jsonOk({
            cache_hit: false,
            files: [
              { path: "alpha.ts", name: "alpha.ts", ext: ".ts", size: 10 },
              { path: "beta.ts", name: "beta.ts", ext: ".ts", size: 10 },
              { path: "gamma.ts", name: "gamma.ts", ext: ".ts", size: 10 },
            ],
            symbols: [],
          });
        }
        return jsonOk([]);
      }),
    );

    render(<AtlasExplorerPane projectId="proj-cache" projectName="Cache Repo" />);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(screen.getByText("alpha.ts")).toBeTruthy();
    expect(screen.getByText("beta.ts")).toBeTruthy();
    expect(screen.getByText("gamma.ts")).toBeTruthy();

    const searchInput = screen.getByLabelText("Filter Atlas files");
    fireEvent.change(searchInput, { target: { value: "g" } });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(50);
    });
    // Still within 120ms debounce window: all files remain rendered
    expect(screen.getByText("alpha.ts")).toBeTruthy();
    expect(screen.getByText("beta.ts")).toBeTruthy();

    fireEvent.change(searchInput, { target: { value: "gam" } });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(119);
    });
    // Still 1ms before 120ms settles from last keystroke
    expect(screen.getByText("alpha.ts")).toBeTruthy();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(screen.queryByText("alpha.ts")).toBeNull();
    expect(screen.queryByText("beta.ts")).toBeNull();
    expect(screen.getByText("gamma.ts")).toBeTruthy();
  });

  it("cancels stale in-flight git/status and git/commits on workspace switch without race overwrite", async () => {
    const staleGitStatus = createDeferred<Response>();
    const staleGitCommits = createDeferred<Response>();

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/proj-a/files/map")) {
          return jsonOk({
            cache_hit: false,
            files: [{ path: "a.ts", name: "a.ts", ext: ".ts", size: 10 }],
            symbols: [],
          });
        }
        if (url.includes("/proj-a/git/status")) return staleGitStatus.promise;
        if (url.includes("/proj-a/git/commits")) return staleGitCommits.promise;
        if (url.includes("/proj-b/files/map")) {
          return jsonOk({
            cache_hit: false,
            files: [{ path: "b.ts", name: "b.ts", ext: ".ts", size: 10 }],
            symbols: [],
          });
        }
        if (url.includes("/proj-b/git/status")) {
          return jsonOk({ branch: "branch-b", staged: ["b.ts"], unstaged: [], untracked: [] });
        }
        if (url.includes("/proj-b/git/commits")) {
          return jsonOk([{ sha: "bbbb1111", author: "dev", timestamp: new Date().toISOString(), subject: "Commit B" }]);
        }
        return jsonOk([]);
      }),
    );

    const { rerender } = render(<AtlasExplorerPane projectId="proj-a" projectName="Proj A" />);
    await waitFor(() => expect(screen.getByText("a.ts")).toBeTruthy());

    // Switch workspace while proj-a git requests are still pending
    rerender(<AtlasExplorerPane projectId="proj-b" projectName="Proj B" />);
    await waitFor(() => {
      expect(screen.getByText("b.ts")).toBeTruthy();
      expect(screen.getByLabelText("Git status S")).toBeTruthy();
    });

    // Now resolve proj-a's slow git requests: they must NOT overwrite proj-b's git state
    await act(async () => {
      staleGitStatus.resolve(
        jsonOk({ branch: "branch-a", staged: [], unstaged: ["b.ts"], untracked: [] }),
      );
      staleGitCommits.resolve(
        jsonOk([{ sha: "aaaa1111", author: "dev", timestamp: new Date().toISOString(), subject: "Stale Commit A" }]),
      );
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(screen.getByLabelText("Git status S")).toBeTruthy();
    expect(screen.queryByLabelText("Git status M")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /TIMELINE/i }));
    expect(screen.getByText("Commit B")).toBeTruthy();
    expect(screen.queryByText("Stale Commit A")).toBeNull();
  });
});

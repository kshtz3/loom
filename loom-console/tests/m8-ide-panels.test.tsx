// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

import { IdeProblemsPanel, IdeTestsPanel } from "../src/views/ide-bottom-panels.tsx";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function okJson(data: unknown, status = 200): Response {
  return new Response(JSON.stringify({ ok: true, data }), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("M8 IDE Bottom Panels", () => {
  it("IdeProblemsPanel renders real lint/Sonar findings and refreshes from API", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/quality/findings")) {
        return okJson({
          total: 2,
          by_severity: { blocker: 1, critical: 0, major: 1, minor: 0 },
          files: [
            {
              file: "src/app.py",
              total: 2,
              findings: [
                { file: "src/app.py", line: 12, severity: "blocker", rule: "S100", message: "Bad input", tool: "sonar_scan" },
                { file: "src/app.py", line: 34, severity: "major", rule: "E501", message: "Line too long", tool: "lint" },
              ],
            },
          ],
        });
      }
      return okJson({});
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<IdeProblemsPanel projectId="loom" initialSummary={null} />);
    expect(screen.getByText(/0 lint\/type\/Sonar findings/i)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /refresh findings/i }));
    await waitFor(() => expect(screen.getByText(/2 finding\(s\)/i)).toBeTruthy());
    expect(screen.getByText(/blocker:1/i)).toBeTruthy();
    expect(screen.getByText(/src\/app\.py:12 S100 Bad input/i)).toBeTruthy();
  });

  it("IdeTestsPanel loads recorded results, discovers tests, and runs a suite", async () => {
    const posts: Array<{ url: string; body: unknown }> = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (init?.method === "POST") {
        const body = init.body ? JSON.parse(String(init.body)) : null;
        posts.push({ url, body });
        if (url.includes("/tests/discover")) {
          return okJson({ files: ["tests/test_a.py", "tests/test_b.py"] });
        }
        if (url.includes("/tests/run")) {
          return okJson({ status: "passed", framework: "pytest", target: "tests/test_a.py" }, 201);
        }
      }
      if (url.includes("/tests/results")) {
        return okJson([
          { id: "tr_1", framework: "pytest", target: "tests/", status: "passed", summary: "12 passed" },
        ]);
      }
      return okJson({});
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<IdeTestsPanel projectId="loom" />);
    await waitFor(() => expect(screen.getByText(/12 passed/i)).toBeTruthy());

    fireEvent.click(screen.getByRole("button", { name: /discover tests/i }));
    await waitFor(() => expect(screen.getByText(/Discovered 2 test file\(s\)/i)).toBeTruthy());
    expect(screen.getByText(/tests\/test_a\.py/i)).toBeTruthy();

    fireEvent.change(screen.getByLabelText("Test container ID"), { target: { value: "sbx-1" } });
    fireEvent.change(screen.getByLabelText("Test target path"), { target: { value: "tests/test_a.py" } });
    fireEvent.click(screen.getByRole("button", { name: /run tests/i }));

    await waitFor(() => expect(screen.getByText(/Run finished \(passed\)/i)).toBeTruthy());
    expect(posts.some((p) => p.url.includes("/tests/run"))).toBe(true);
  });
});

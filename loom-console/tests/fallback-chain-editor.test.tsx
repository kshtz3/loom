// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { FallbackChainEditor } from "../src/views/fallback-chain-editor.tsx";
import { GovernanceCellsTab } from "../src/views/governance-cells-tab.tsx";
import type { PresetRow, ProviderMetricRow } from "../src/views/governance-types.ts";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function jsonOk(data: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    text: async () => JSON.stringify(data),
  } as Response;
}

const SAMPLE_PRESETS: PresetRow[] = [
  {
    id: "pre-1",
    name: "backend-coder",
    project_id: "proj-1",
    role_id: "backend-engineer",
    model_route: { provider: "anthropic", model: "claude-sonnet-4" },
    fallback_chain: [
      { provider: "google", model: "gemini-2.5-pro" },
      { provider: "nvidia", model: "nemotron-super" },
    ],
    token_budget: 32000,
    version: 3,
    skill_ids: [],
  },
  {
    id: "pre-2",
    name: "fast-research",
    project_id: "proj-1",
    role_id: "researcher",
    model_route: { provider: "ollama", model: "qwen2.5:7b" },
    fallback_chain: [{ provider: "openrouter", model: "llama-3.3-70b" }],
    token_budget: 16000,
    version: 1,
    skill_ids: [],
  },
];

const SAMPLE_METRICS: ProviderMetricRow[] = [
  {
    provider: "anthropic",
    latency_ms: 420,
    latency_series: [380, 410, 450, 420],
    error_rate: 0.025,
    error_series: [0.01, 0.02, 0.04, 0.025],
    requests: 120,
    errors: 3,
    circuit_state: "closed",
  },
  {
    provider: "google",
    latency_ms: 210,
    latency_series: [240, 220, 200, 210],
    error_rate: 0.0,
    error_series: [0, 0, 0, 0],
    requests: 64,
    errors: 0,
    circuit_state: "half_open",
  },
];

describe("FallbackChainEditor", () => {
  it("renders empty states cleanly when no presets or metrics are available", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/api/orchestrator/provider-metrics") {
        throw new Error("metrics offline");
      }
      if (url === "/api/projects/proj-1") {
        return jsonOk({ id: "proj-1", name: "Loom" });
      }
      return jsonOk([]);
    });
    vi.stubGlobal("fetch", fetchMock);

    const { container } = render(<FallbackChainEditor projectId="proj-1" presets={[]} />);

    await waitFor(() => {
      expect(screen.getByText("No provider metrics recorded yet")).toBeTruthy();
      expect(screen.getByText("No Model Presets configured")).toBeTruthy();
    });
    expect(container.querySelectorAll("select")).toHaveLength(0);
    expect(container.innerHTML).not.toContain("style=");
  });

  it("loads /api/orchestrator/provider-metrics and renders SVG sparklines for latency and error rate", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/api/orchestrator/provider-metrics") {
        return jsonOk({ providers: SAMPLE_METRICS });
      }
      if (url === "/api/projects/proj-1") {
        return jsonOk({ id: "proj-1", daily_spend_cap_cents: 1500 });
      }
      return jsonOk([]);
    });
    vi.stubGlobal("fetch", fetchMock);

    const { container } = render(<FallbackChainEditor projectId="proj-1" presets={SAMPLE_PRESETS} />);

    await waitFor(() => {
      expect(screen.getByText("420 ms")).toBeTruthy();
      expect(screen.getByText("2.5%")).toBeTruthy();
      expect(screen.getByText("210 ms")).toBeTruthy();
      expect(screen.getByText("half_open")).toBeTruthy();
    });

    const svgs = container.querySelectorAll("svg.fc-sparkline");
    expect(svgs).toHaveLength(4);
    expect(container.querySelectorAll("svg.fc-sparkline polyline").length).toBe(4);
    expect(container.querySelectorAll("svg.fc-sparkline-latency")).toHaveLength(2);
    expect(container.querySelectorAll("svg.fc-sparkline-error")).toHaveLength(2);
    expect(container.innerHTML).not.toContain("style=");
  });

  it("switches presets, adds/reorders/removes hops, and saves via PUT /api/presets/{id}", async () => {
    const calls: { method: string; url: string; body?: unknown }[] = [];
    const onSaved = vi.fn();
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method || "GET";
      if (method === "PUT" && url.startsWith("/api/presets/")) {
        const body = init?.body ? JSON.parse(String(init.body)) : undefined;
        calls.push({ method, url, body });
        return jsonOk({ ...SAMPLE_PRESETS[0], version: 4, fallback_chain: body?.fallback_chain ?? [] });
      }
      if (url === "/api/projects/proj-1") {
        return jsonOk({ id: "proj-1", daily_spend_cap_cents: 2500 });
      }
      return jsonOk([]);
    });
    vi.stubGlobal("fetch", fetchMock);

    const { container } = render(
      <FallbackChainEditor projectId="proj-1" presets={SAMPLE_PRESETS} metrics={SAMPLE_METRICS} onSaved={onSaved} />,
    );

    // Initial hops for backend-coder
    let hopList = screen.getByRole("list", { name: "Fallback hops" });
    expect(within(hopList).getAllByRole("listitem").map((el) => el.textContent)).toEqual([
      expect.stringContaining("gemini-2.5-pro"),
      expect.stringContaining("nemotron-super"),
    ]);

    // Switch to fast-research preset
    fireEvent.click(screen.getByRole("button", { name: "Model Preset" }));
    fireEvent.click(screen.getByRole("option", { name: /fast-research/i }));
    hopList = screen.getByRole("list", { name: "Fallback hops" });
    expect(within(hopList).getAllByRole("listitem")).toHaveLength(1);
    expect(within(hopList).getByText("llama-3.3-70b")).toBeTruthy();

    // Switch back to backend-coder
    fireEvent.click(screen.getByRole("button", { name: "Model Preset" }));
    fireEvent.click(screen.getByRole("option", { name: /backend-coder/i }));

    // Add a new hop using provider picker
    fireEvent.click(screen.getByRole("button", { name: "Fallback provider" }));
    fireEvent.click(screen.getByRole("option", { name: /github_copilot/i }));
    fireEvent.change(screen.getByLabelText("Fallback model"), { target: { value: "gpt-4.1" } });
    fireEvent.click(screen.getByRole("button", { name: /Add Hop/i }));

    hopList = screen.getByRole("list", { name: "Fallback hops" });
    expect(within(hopList).getAllByRole("listitem")).toHaveLength(3);

    // Reorder: move hop 3 up twice to position #1, then move hop 2 down
    fireEvent.click(screen.getByRole("button", { name: "Move hop 3 up" }));
    fireEvent.click(screen.getByRole("button", { name: "Move hop 2 up" }));
    expect(within(hopList).getAllByRole("listitem").map((el) => el.textContent)).toEqual([
      expect.stringContaining("gpt-4.1"),
      expect.stringContaining("gemini-2.5-pro"),
      expect.stringContaining("nemotron-super"),
    ]);

    // Boundary checks
    expect((screen.getByRole("button", { name: "Move hop 1 up" }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole("button", { name: "Move hop 3 down" }) as HTMLButtonElement).disabled).toBe(true);

    // Move hop 1 down -> gemini, gpt-4.1, nemotron
    fireEvent.click(screen.getByRole("button", { name: "Move hop 1 down" }));
    // Remove hop 3 (nemotron-super)
    fireEvent.click(screen.getByRole("button", { name: "Remove hop 3" }));

    expect(screen.getByText("Unsaved changes")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Save Fallback Chain/i }));

    await waitFor(() => {
      expect(calls[0]).toEqual({
        method: "PUT",
        url: "/api/presets/pre-1",
        body: {
          fallback_chain: [
            { provider: "google", model: "gemini-2.5-pro" },
            { provider: "github_copilot", model: "gpt-4.1" },
          ],
        },
      });
      expect(onSaved).toHaveBeenCalledTimes(1);
    });
    expect(screen.queryByText("Unsaved changes")).toBeNull();
    expect(container.querySelectorAll("select")).toHaveLength(0);
    expect(container.innerHTML).not.toContain("style=");
  });

  it("loads and patches per-project daily_spend_cap_cents and validates invalid input", async () => {
    const patches: { url: string; body: unknown }[] = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === "/api/projects/proj-1" && (!init?.method || init.method === "GET")) {
        return jsonOk({ id: "proj-1", daily_spend_cap_cents: 5000 });
      }
      if (url === "/api/projects/proj-1" && init?.method === "PATCH") {
        const body = init.body ? JSON.parse(String(init.body)) : undefined;
        patches.push({ url, body });
        return jsonOk({ id: "proj-1", daily_spend_cap_cents: body?.daily_spend_cap_cents });
      }
      return jsonOk([]);
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<FallbackChainEditor projectId="proj-1" presets={SAMPLE_PRESETS} metrics={SAMPLE_METRICS} />);

    const capInput = screen.getByLabelText(/Daily Spend Cap \(cents\)/i) as HTMLInputElement;
    await waitFor(() => {
      expect(capInput.value).toBe("5000");
    });
    expect(screen.getByText("$50.00 / day")).toBeTruthy();

    // Update valid cap
    fireEvent.change(capInput, { target: { value: "1250" } });
    fireEvent.click(screen.getByRole("button", { name: /Save Spend Cap/i }));
    await waitFor(() => {
      expect(patches[0]).toEqual({
        url: "/api/projects/proj-1",
        body: { daily_spend_cap_cents: 1250 },
      });
    });

    // Reject negative value inline without sending PATCH
    fireEvent.change(capInput, { target: { value: "-5" } });
    fireEvent.click(screen.getByRole("button", { name: /Save Spend Cap/i }));
    await waitFor(() => {
      expect(screen.getByRole("alert").textContent).toContain("non-negative integer");
    });
    expect(patches).toHaveLength(1);
  });

  it("mounts inside GovernanceCellsTab below Project-Scoped Credential Pools", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.startsWith("/api/presets")) return jsonOk(SAMPLE_PRESETS);
      if (url === "/api/orchestrator/provider-metrics") return jsonOk(SAMPLE_METRICS);
      if (url === "/api/projects/proj-1") return jsonOk({ id: "proj-1", daily_spend_cap_cents: 3000 });
      return jsonOk([]);
    });
    vi.stubGlobal("fetch", fetchMock);

    const { container } = render(
      <GovernanceCellsTab
        credentials={[{ id: "cred-1", provider: "anthropic", masked: "...9f2a", budget_cents: 5000 }]}
        usageById={{ "cred-1": { credential_id: "cred-1", requests: 4, tokens: 1200, cost_cents: 50 } }}
        pools={[{ id: "pool-1", project_id: "proj-1", name: "core-pool", credential_ids: ["cred-1"] }]}
        projects={[{ id: "proj-1", name: "Loom", root_path: "/projects/loom" }]}
        activePoolProject="proj-1"
        onChangePoolProject={vi.fn()}
        onCreateCredential={vi.fn(async () => {})}
        onDeleteCredential={vi.fn(async () => {})}
        onCreatePool={vi.fn(async () => {})}
        onBindCredential={vi.fn(async () => {})}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText("Project-Scoped Credential Pools")).toBeTruthy();
      expect(screen.getByText("Fallback Chain & Spend Controls")).toBeTruthy();
      expect(screen.getByText("gemini-2.5-pro")).toBeTruthy();
      expect(container.querySelectorAll("svg.fc-sparkline")).toHaveLength(4);
    });
    const poolsHeading = screen.getByRole("heading", { name: "Project-Scoped Credential Pools" });
    const fcHeading = screen.getByRole("heading", { name: "Fallback Chain & Spend Controls" });
    expect(poolsHeading.compareDocumentPosition(fcHeading) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(container.innerHTML).not.toContain("style=");
  });
});

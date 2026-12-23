// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ChatPanel } from "../src/ui/chat-panel.tsx";

describe("Antigravity & Kiro ChatPanel Upgrade", () => {
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("renders multi-provider selector, slash workflows, collapsible reasoning trace, and AI settings", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/api/orchestrator/providers")) {
        return new Response(
          JSON.stringify({
            providers: [
              { id: "nvidia", label: "NVIDIA Nemotron", configured: true, credential_count: 1, default_model: "nvidia/nemotron-3.5-super-vl-120b-a12b", models: ["nvidia/nemotron-3.5-super-vl-120b-a12b"] },
              { id: "google", label: "Google Gemini", configured: true, credential_count: 1, default_model: "gemini-2.5-flash", models: ["gemini-2.5-flash", "gemini-2.5-pro"] },
              { id: "kiro", label: "Kiro (Claude)", configured: true, credential_count: 1, default_model: "claude-3-7-sonnet-latest", models: ["claude-3-7-sonnet-latest"] },
              { id: "github_copilot", label: "GitHub Copilot", configured: true, credential_count: 1, default_model: "gpt-4.1", models: ["gpt-4.1", "gpt-4o"] },
            ],
          }),
          { status: 200 },
        );
      }
      if (url.includes("/api/orchestrator/workflows")) {
        return new Response(
          JSON.stringify([
            { id: "swarm-parallel-build", name: "Swarm Parallel Build", slash_command: "/swarm", description: "Launch shards", mode: "swarm" },
          ]),
          { status: 200 },
        );
      }
      if (url.includes("/api/orchestrator/chat") && (!init?.method || init.method === "GET")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.includes("/api/orchestrator/chat") && init?.method === "POST") {
        const body = JSON.parse(String(init.body || "{}"));
        return new Response(
          JSON.stringify({
            reply: `Executed on ${body.provider} :: ${body.model}. See loom-console/src/ui/chat-panel.tsx`,
            provider: body.provider,
            model: body.model,
            reasoning: "Inspected codebase topology before responding.",
            tool_calls: [{ name: "atlas.scan", detail: "210 files" }],
            latency_ms: 1450,
          }),
          { status: 200 },
        );
      }
      if (url.includes("/api/agents")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      return new Response(JSON.stringify({}), { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<ChatPanel projectId="loom" />);

    const providerSelect = await screen.findByLabelText("Select AI Provider");
    await waitFor(() => expect(screen.getByRole("option", { name: /Google Gemini/i })).toBeTruthy());

    fireEvent.change(providerSelect, { target: { value: "google" } });
    fireEvent.click(screen.getAllByLabelText("Open Advanced AI Settings")[0]);
    expect(screen.getByRole("dialog", { name: "Advanced AI Settings" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Apply/i }));

    const textarea = screen.getByLabelText("Chat input");
    fireEvent.change(textarea, { target: { value: "/sw" } });
    const slashMenu = await screen.findByRole("listbox", { name: "Slash workflows" });
    expect(within(slashMenu).getByText("/swarm")).toBeTruthy();

    fireEvent.change(textarea, { target: { value: "Plan the workbench upgrade" } });
    fireEvent.click(screen.getByLabelText("Send prompt"));

    expect(await screen.findByText(/Executed on google :: gemini-2.5-flash/i)).toBeTruthy();
    const traceToggle = screen.getByRole("button", { name: /Worked for 1\.5s/i });
    fireEvent.click(traceToggle);
    expect(screen.getByText(/Inspected codebase topology before responding/i)).toBeTruthy();
  });
});

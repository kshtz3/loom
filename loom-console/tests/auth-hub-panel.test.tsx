// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

import { AuthHubPanel } from "../src/views/auth-hub-panel.tsx";

afterEach(() => {
  cleanup();
  delete (window as unknown as { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__;
  vi.restoreAllMocks();
});

describe("AuthHubPanel", () => {
  it("renders sanctioned auth methods, CLI detection, and zero token scraping badge", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(
          JSON.stringify({
            ok: true,
            data: {
              policy: "sanctioned_auth_only",
              providers: [
                {
                  id: "nvidia",
                  label: "NVIDIA Nemotron",
                  configured: true,
                  credential_count: 1,
                  auth_method: "api_key",
                  cli_binary: null,
                  cli_detected: false,
                  connect_hint: "Configured via Credential Cells.",
                  external_token_scraping: false,
                },
                {
                  id: "kiro",
                  label: "Kiro",
                  configured: false,
                  credential_count: 0,
                  auth_method: "cli_or_api_key",
                  cli_binary: "kiro",
                  cli_detected: true,
                  connect_hint: "Use official Kiro CLI or AWS Bedrock / Anthropic API key.",
                  external_token_scraping: false,
                },
                {
                  id: "github_copilot",
                  label: "GitHub Copilot",
                  configured: false,
                  credential_count: 0,
                  auth_method: "oauth_device_flow",
                  cli_binary: "gh",
                  cli_detected: false,
                  connect_hint: "Use official GitHub OAuth Device Flow.",
                  external_token_scraping: false,
                },
              ],
            },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      ),
    );

    render(<AuthHubPanel projectId="loom" />);
    await waitFor(() => expect(screen.getByText("NVIDIA Nemotron")).toBeTruthy());
    expect(screen.getByText("Zero Token Scraping")).toBeTruthy();
    expect(screen.getByText("Connected (1)")).toBeTruthy();
    expect(screen.getByText(/kiro: detected/i)).toBeTruthy();
    expect(screen.getByText("GitHub Device Flow")).toBeTruthy();
  });

  it("merges host CLI detection from Tauri desktop bridge without token scraping", async () => {
    const payload = JSON.stringify({
      ok: true,
      data: {
        policy: "sanctioned_auth_only",
        providers: [
          {
            id: "kiro",
            label: "Kiro",
            configured: false,
            credential_count: 0,
            auth_method: "cli_or_api_key",
            cli_binary: "kiro",
            cli_detected: false,
            connect_hint: "Use official Kiro CLI.",
            external_token_scraping: false,
          },
        ],
      },
    });
    (window as unknown as { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__ = {
      invoke: async (cmd: string) => {
        if (cmd === "detect_local_clis") {
          return { kiro: { binary: "kiro", detected: true, path: "C:/Users/demo/AppData/Local/Programs/Kiro/bin/kiro.cmd" } };
        }
        if (cmd === "api_fetch") {
          return { status: 200, body: payload };
        }
        return {};
      },
    };

    render(<AuthHubPanel projectId="loom" />);
    await waitFor(() => expect(screen.getByText(/kiro: detected/i)).toBeTruthy());
  });

  it("runs interactive GitHub Copilot Device Flow start and poll", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/copilot/device-code")) {
          return new Response(
            JSON.stringify({
              ok: true,
              data: {
                ok: true,
                device_code: "dev_999",
                user_code: "WXYZ-1234",
                verification_uri: "https://github.com/login/device",
              },
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        if (url.includes("/copilot/poll")) {
          return new Response(
            JSON.stringify({
              ok: true,
              data: { ok: true, status: "authorized", message: "Authorized. Save token in Credential Cells." },
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        return new Response(
          JSON.stringify({
            ok: true,
            data: {
              policy: "sanctioned_auth_only",
              github_device_flow_configured: true,
              providers: [
                {
                  id: "github_copilot",
                  label: "GitHub Copilot",
                  configured: false,
                  credential_count: 0,
                  auth_method: "oauth_device_flow",
                  connect_hint: "Use official GitHub OAuth Device Flow.",
                  external_token_scraping: false,
                },
              ],
            },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }),
    );

    render(<AuthHubPanel projectId="loom" />);
    const connectBtn = await screen.findByRole("button", { name: /Connect GitHub/i });
    fireEvent.click(connectBtn);

    await waitFor(() => expect(screen.getByText(/Code: WXYZ-1234/i)).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: /Check Status/i }));
    await waitFor(() => expect(screen.getByText("authorized")).toBeTruthy());
  });
});

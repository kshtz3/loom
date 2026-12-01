// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { PluginMarketplace } from "../src/views/plugin-marketplace.tsx";
import { RotateSecretButton } from "../src/views/governance-actions.tsx";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function jsonResponse(data: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    text: async () => JSON.stringify({ ok: status < 400, data }),
  } as Response;
}

const plugin = {
  id: "plg_1",
  name: "demo-pack",
  version: "1.0.0",
  license: "MIT",
  checksum_sha256: "b".repeat(64),
  signer_fingerprint: "f".repeat(64),
  signature_verified: true,
  enabled: false,
  pinned: false,
  skills: ["a-skill"],
  roles: [],
};

describe("Plugin marketplace and secret rotation", () => {
  it("lists plugins with license and signature badges and enables one", async () => {
    const calls: { url: string; method: string; body: unknown }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      calls.push({ url: String(input), method: init?.method || "GET", body: init?.body ? JSON.parse(String(init.body)) : null });
      return jsonResponse(init?.method === "PUT" ? { ...plugin, enabled: true } : [plugin]);
    }));
    render(<PluginMarketplace />);
    await screen.findByText("demo-pack 1.0.0");
    expect(screen.getByText("MIT")).toBeTruthy();
    expect(screen.getByText("signature verified")).toBeTruthy();
    fireEvent.click(screen.getByText("Enable"));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT" && c.url === "/api/plugins/plg_1/enabled")).toBe(true));
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ value: true });
  });

  it("rotates a secret through the modal", async () => {
    const posts: { url: string; body: unknown }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      posts.push({ url: String(input), body: init?.body ? JSON.parse(String(init.body)) : null });
      return jsonResponse({ credential: { id: "cred_1" }, rotated_at: "now" });
    }));
    const onRotated = vi.fn();
    render(<RotateSecretButton credentialId="cred_1" label="openai" onRotated={onRotated} />);
    fireEvent.click(screen.getByText("Rotate"));
    fireEvent.change(screen.getByLabelText("New secret"), { target: { value: "sk-new-secret-value" } });
    fireEvent.click(screen.getByText("Rotate secret"));
    await waitFor(() => expect(onRotated).toHaveBeenCalled());
    expect(posts[0]).toEqual({ url: "/api/credentials/cred_1/rotate", body: { secret: "sk-new-secret-value" } });
  });
});

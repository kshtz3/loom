import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, apiRequest } from "../src/core/api-client.ts";

// Defect D-13: the displayed outcome must match the backend result.
function reply(status: number, body: unknown): void {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body), { status })));
}

describe("api-client outcomes (D-13)", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("returns data for a 200 success envelope", async () => {
    reply(200, { ok: true, data: { id: 1 } });
    await expect(apiRequest("/api/x")).resolves.toEqual({ id: 1 });
  });

  it("throws for a 200 reply whose envelope says ok=false", async () => {
    reply(200, { ok: false, error: { message: "nope", code: "denied" } });
    await expect(apiRequest("/api/x")).rejects.toMatchObject({ code: "denied", message: "nope" });
  });

  it("throws for an HTTP error status even when the body looks like data", async () => {
    reply(500, { ok: true, data: { id: 1 } });
    await expect(apiRequest("/api/x")).rejects.toBeInstanceOf(ApiError);
  });

  it("reports the backend message for a 4xx error", async () => {
    reply(422, { detail: "bad input" });
    await expect(apiRequest("/api/x")).rejects.toMatchObject({ status: 422, message: "bad input" });
  });
});

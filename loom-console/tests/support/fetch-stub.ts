import { vi } from "vitest";
import { getState } from "../../src/core/store.ts";

export type Handler = (url: string, init?: RequestInit) => Response | undefined;

export function reply(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

export function ok(data: unknown): Response {
  return reply({ ok: true, data });
}

export function fail(message: string, status = 500, code = "test_error"): Response {
  return reply({ data: null, error: { code, message } }, status);
}

/** Replace fetch with `handler` (unhandled URLs answer an empty list) and record "METHOD url" per call. */
export function stubFetch(handler: Handler): string[] {
  const calls: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    calls.push(`${init?.method || "GET"} ${url}`);
    return handler(url, init) ?? ok([]);
  }));
  return calls;
}

export function lastToast(): string | undefined {
  const toasts = getState().toasts;
  return toasts[toasts.length - 1]?.message;
}

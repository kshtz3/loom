// @vitest-environment jsdom
import { afterEach, describe, expect, it } from "vitest";

import { defaultRoutePath, parseHash } from "../src/routes.ts";

afterEach(() => {
  delete (window as unknown as { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__;
});

describe("Runtime-aware default routes (Desktop IDE vs Browser Dashboard)", () => {
  it("defaults to /command in browser mode", () => {
    expect(defaultRoutePath()).toBe("/command");
    expect(parseHash("").path).toBe("/command");
    expect(parseHash("#/").path).toBe("/command");
  });

  it("defaults to /ide in Tauri desktop IDE mode", () => {
    (window as unknown as { __TAURI_INTERNALS__?: unknown }).__TAURI_INTERNALS__ = { invoke: () => Promise.resolve() };
    expect(defaultRoutePath()).toBe("/ide");
    expect(parseHash("").path).toBe("/ide");
    expect(parseHash("#/").path).toBe("/ide");
    expect(parseHash("#/approvals").path).toBe("/approvals");
  });
});

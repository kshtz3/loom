import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as apiClient from "../src/core/api-client.ts";
import {
  getState,
  setState,
  setToken,
  startEventStream,
  stopEventStream,
} from "../src/core/store.ts";

describe("store SSE event stream", () => {
  beforeEach(() => {
    stopEventStream();
    setState({ liveEvents: [], sseConnected: false, estopActive: false });
  });

  afterEach(() => {
    stopEventStream();
    vi.restoreAllMocks();
  });

  it("does not subscribe when token is empty", () => {
    const spy = vi.spyOn(apiClient, "subscribeSse");
    setToken("");
    startEventStream();
    expect(spy).not.toHaveBeenCalled();
    expect(getState().sseConnected).toBe(false);
  });

  it("wires subscribeSse to /api/v1/events, updates sseConnected, and stops cleanly", () => {
    const closeMock = vi.fn();
    let capturedOpts: apiClient.SseOptions | null = null;
    const spy = vi.spyOn(apiClient, "subscribeSse").mockImplementation((_path, opts) => {
      capturedOpts = opts;
      return closeMock;
    });

    setToken("test-token");
    startEventStream();

    expect(spy).toHaveBeenCalledTimes(1);
    expect(spy).toHaveBeenCalledWith("/api/v1/events", expect.any(Object));
    expect(capturedOpts).not.toBeNull();

    capturedOpts!.onOpen?.();
    expect(getState().sseConnected).toBe(true);

    capturedOpts!.onError?.(new Error("disconnect"));
    expect(getState().sseConnected).toBe(false);

    capturedOpts!.onOpen?.();
    expect(getState().sseConnected).toBe(true);

    stopEventStream();
    expect(closeMock).toHaveBeenCalledTimes(1);
    expect(getState().sseConnected).toBe(false);
  });

  it("parses SSE event envelopes, deduplicates by id, caps liveEvents at 100, and tracks platform killswitch", () => {
    let capturedOpts: apiClient.SseOptions | null = null;
    vi.spyOn(apiClient, "subscribeSse").mockImplementation((_path, opts) => {
      capturedOpts = opts;
      return vi.fn();
    });

    setToken("test-token");
    startEventStream();

    for (let i = 1; i <= 105; i += 1) {
      capturedOpts!.onEvent({
        id: String(i),
        event: "task.updated",
        data: JSON.stringify({
          event_id: String(i),
          project_id: "proj-1",
          type: "task.updated",
          occurred_at: "2026-12-01T15:00:00Z",
          payload: {
            type: "event",
            event: {
              id: i,
              ts: "2026-12-01T15:00:00Z",
              kind: "task.updated",
              actor: "orchestrator",
              project_id: "proj-1",
              summary: `Task ${i} updated`,
              data: { seq: i },
            },
          },
        }),
      });
    }

    const events = getState().liveEvents;
    expect(events).toHaveLength(100);
    expect(events[0].id).toBe("105");
    expect(events[0].summary).toBe("Task 105 updated");
    expect(events[99].id).toBe("6");

    // Duplicate id updates in-place at head without exceeding cap
    capturedOpts!.onEvent({
      id: "100",
      event: "task.updated",
      data: JSON.stringify({
        event_id: "100",
        payload: {
          type: "event",
          event: {
            id: 100,
            kind: "task.updated",
            summary: "Task 100 refreshed",
          },
        },
      }),
    });
    expect(getState().liveEvents).toHaveLength(100);
    expect(getState().liveEvents[0].id).toBe("100");
    expect(getState().liveEvents[0].summary).toBe("Task 100 refreshed");

    // Platform killswitch events update estopActive
    capturedOpts!.onEvent({
      id: "200",
      event: "killswitch.activated",
      data: JSON.stringify({
        event_id: "200",
        payload: {
          type: "event",
          event: {
            id: 200,
            kind: "killswitch.activated",
            summary: "Kill switch active",
            data: { scope: "platform" },
          },
        },
      }),
    });
    expect(getState().estopActive).toBe(true);

    capturedOpts!.onEvent({
      id: "201",
      event: "killswitch.released",
      data: JSON.stringify({
        event_id: "201",
        payload: {
          type: "event",
          event: {
            id: 201,
            kind: "killswitch.released",
            summary: "Kill switch released",
            data: { scope: "platform" },
          },
        },
      }),
    });
    expect(getState().estopActive).toBe(false);
  });

  it("stops active stream when token is cleared", () => {
    const closeMock = vi.fn();
    vi.spyOn(apiClient, "subscribeSse").mockImplementation(() => closeMock);

    setToken("test-token");
    startEventStream();
    setToken("");

    expect(closeMock).toHaveBeenCalledTimes(1);
    expect(getState().sseConnected).toBe(false);
  });
});

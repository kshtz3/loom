import { describe, expect, it, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import React from "react";

import {
  shortId,
  relTime,
  fmtUsd,
  fmtNum,
} from "../src/core/format.ts";
import {
  setToken,
  setTheme,
  setProjectId,
  pushToast,
  getState,
} from "../src/core/store.ts";
import { ApiError, apiRequest, parseEnvelope } from "../src/core/api-client.ts";
import {
  Badge,
  GaugeRing,
  KpiCard,
  Card,
  Modal,
  Drawer,
  ToastStack,
  LoadingState,
  ErrorState,
  EmptyState,
} from "../src/ui/shared.tsx";

// ------------------------------------------------------------
// Format utilities
// ------------------------------------------------------------
describe("format.shortId", () => {
  it("returns dash for null/undefined/empty", () => {
    expect(shortId(null)).toBe("-");
    expect(shortId(undefined)).toBe("-");
    expect(shortId("")).toBe("-");
  });
  it("returns short id when <= 14 chars", () => {
    expect(shortId("abc123")).toBe("abc123");
  });
  it("truncates long ids", () => {
    expect(shortId("abcdefghijklmnopqrst")).toBe("abcdefghijkl..");
  });
});

describe("format.relTime", () => {
  it("returns dash for null/undefined/empty", () => {
    expect(relTime(null)).toBe("-");
    expect(relTime(undefined)).toBe("-");
    expect(relTime("")).toBe("-");
  });
  it("returns '0s ago' for now", () => {
    const now = new Date().toISOString();
    expect(relTime(now)).toBe("0s ago");
  });
  it("formats seconds ago", () => {
    const thirtySecAgo = new Date(Date.now() - 30 * 1000).toISOString();
    expect(relTime(thirtySecAgo)).toBe("30s ago");
  });
  it("formats minutes ago", () => {
    const seventyFiveSecAgo = new Date(Date.now() - 75 * 1000).toISOString();
    expect(relTime(seventyFiveSecAgo)).toBe("1m ago");


// ------------------------------------------------------------
// Store
// ------------------------------------------------------------
describe("store.setToken", () => {
  beforeEach(() => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {});
    vi.spyOn(Storage.prototype, "removeItem").mockImplementation(() => {});
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("sets token and clears needsLogin", () => {
    setToken("abc123");
    const s = getState();
    expect(s.token).toBe("abc123");
    expect(s.needsLogin).toBe(false);
  });

  it("clears token and sets needsLogin", () => {
    setToken("abc123");
    setToken("");
    const s = getState();
    expect(s.token).toBe("");
    expect(s.needsLogin).toBe(true);
  });
});

describe("store.setTheme", () => {
  it("sets theme", () => {
    setTheme("light");
    const s = getState();
    expect(s.theme).toBe("light");
  });
});

describe("store.setProjectId", () => {
  it("sets project id", () => {
    setProjectId("proj-1");


// ------------------------------------------------------------
// API client
// ------------------------------------------------------------
describe("api.parseEnvelope", () => {
  it("returns data when ok", () => {
    expect(parseEnvelope({ ok: true, data: { id: 1 } }, 200)).toEqual({
      id: 1,
    });
  });
  it("throws ApiError when not ok", () => {
    expect(() =>
      parseEnvelope(
        { ok: false, error: { message: "bad", code: "auth_error" } },
        401
      )
    ).toThrow(ApiError);
  });
  it("returns raw when no envelope", () => {
    expect(parseEnvelope({ raw: true }, 200)).toEqual({ raw: true });
  });
});

describe("api.ApiError", () => {


// ------------------------------------------------------------
// UI components
// ------------------------------------------------------------
describe("Badge", () => {
  it("renders children with tone class", () => {
    const { container } = render(<Badge tone="bad">critical</Badge>);
    expect(container.firstChild).toHaveClass("badge b-bad");
    expect(container.firstChild).toHaveTextContent("critical");
  });
  it("defaults tone to info", () => {
    const { container } = render(<Badge>default</Badge>);
    expect(container.firstChild).toHaveClass("badge b-info");
  });
});

describe("GaugeRing", () => {
  it("clamps percent to 0-100", () => {
    const { container } = render(<GaugeRing percent={150} label="over" />);
    expect(container.querySelector(".gauge-text")).toHaveTextContent("100%");
  });
  it("renders percent text", () => {
    const { container } = render(<GaugeRing percent={42} label="mid" />);
    expect(container.querySelector(".gauge-text")).toHaveTextContent("42%");
  });
});

describe("KpiCard", () => {
  it("renders label, value, hint", () => {
    const { container } = render(
      <KpiCard label="Projects" value="3" hint="running" percent={75} />
    );
    expect(container).toHaveTextContent("Projects");
    expect(container).toHaveTextContent("3");
    expect(container).toHaveTextContent("running");
  });
  it("omits gauge when no percent", () => {
    const { container } = render(<KpiCard label="X" value="1" />);
    expect(container.querySelector(".gauge-ring")).toBeNull();
  });
});

describe("Card", () => {
  it("renders title and children", () => {
    const { container } = render(
      <Card title="My Card" sub="subtitle">
        <p>child content</p>
      </Card>
    );
    expect(container).toHaveTextContent("My Card");
    expect(container).toHaveTextContent("subtitle");
    expect(container).toHaveTextContent("child content");
  });
});

describe("Modal", () => {
  it("renders title and children", () => {
    const { container } = render(
      <Modal title="Confirm" onClose={vi.fn()}>
        <p>are you sure?</p>
      </Modal>
    );
    expect(container).toHaveTextContent("Confirm");
    expect(container).toHaveTextContent("are you sure?");
  });
});

describe("Drawer", () => {
  it("renders title and children", () => {
    const { container } = render(
      <Drawer title="Files" onClose={vi.fn()}>
        <p>file list</p>
      </Drawer>
    );
    expect(container).toHaveTextContent("Files");
    expect(container).toHaveTextContent("file list");
  });
});

describe("ToastStack", () => {
  it("renders toasts", () => {
    const { container } = render(
      <ToastStack
        toasts={[
          { id: "1", kind: "good", message: "done" },
          { id: "2", kind: "bad", message: "error" },
        ]}
      />
    );
    expect(container).toHaveTextContent("done");
    expect(container).toHaveTextContent("error");
  });
  it("returns null for empty toasts", () => {
    const { container } = render(<ToastStack toasts={[]} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("LoadingState", () => {
  it("renders label", () => {
    const { container } = render(<LoadingState label="fetching..." />);
    expect(container).toHaveTextContent("fetching...");
  });
  it("defaults label", () => {
    const { container } = render(<LoadingState />);
    expect(container).toHaveTextContent("Loading...");
  });
});

describe("ErrorState", () => {
  it("renders message and optional retry button", () => {
    const onRetry = vi.fn();
    const { container } = render(
      <ErrorState message="failed" onRetry={onRetry} />
    );
    expect(container).toHaveTextContent("failed");
    fireEvent.click(container.querySelector("button")!);
    expect(onRetry).toHaveBeenCalled();
  });
});

describe("EmptyState", () => {
  it("renders title and optional how", () => {
    const { container } = render(
      <EmptyState title="Nothing here" how="Create something" />
    );
    expect(container).toHaveTextContent("Nothing here");
    expect(container).toHaveTextContent("Create something");
  });
  it("omits how when not provided", () => {
    const { container } = render(<EmptyState title="Empty" />);
    expect(container).toHaveTextContent("Empty");
    expect(container.querySelector(".how")).toBeNull();
  });
});
  it("has status, code, details", () => {
    const e = new ApiError("boom", 403, "forbidden", { x: 1 });
    expect(e.status).toBe(403);
    expect(e.code).toBe("forbidden");
    expect(e.details).toEqual({ x: 1 });
    expect(e.message).toBe("boom");
  });
});
    const s = getState();
    expect(s.projectId).toBe("proj-1");
  });
});

describe("store.pushToast", () => {
  it("adds a toast", () => {
    const before = getState().toasts.length;
    pushToast("hello world", "good");
    const after = getState().toasts.length;
    expect(after).toBe(before + 1);
    const last = getState().toasts[after - 1];
    expect(last.message).toBe("hello world");
    expect(last.kind).toBe("good");
    expect(last.id).toBeDefined();
  });

  it("defaults kind to info", () => {
    pushToast("just info");
    const last = getState().toasts[getState().toasts.length - 1];
    expect(last.kind).toBe("info");
  });
});
  });
});

describe("format.fmtUsd", () => {
  it("returns $0.00 for null", () => {
    expect(fmtUsd(null)).toBe("$0.00");
    expect(fmtUsd(undefined)).toBe("$0.00");
  });
  it("formats cents as dollars", () => {
    expect(fmtUsd(100)).toBe("$1.00");
    expect(fmtUsd(1234)).toBe("$12.34");
    expect(fmtUsd(0)).toBe("$0.00");
  });
});

describe("format.fmtNum", () => {
  it("returns 0 for null", () => {
    expect(fmtNum(null)).toBe("0");
    expect(fmtNum(undefined)).toBe("0");
  });
  it("formats numbers", () => {
    expect(fmtNum(1)).toBe("1");
    expect(fmtNum(1000)).toBe("1,000");
    expect(fmtNum(1234567).replace(/,/g, "")).toBe("1234567");
  });
});
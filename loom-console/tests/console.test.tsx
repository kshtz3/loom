import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { parseHash, ROUTES } from "../src/routes.ts";
import { GaugeRing, KpiCard } from "../src/ui/shared.tsx";

describe("loom-console React + TS", () => {
  it("parses hash routes with workspace params", () => {
    expect(parseHash("#/ide/my-proj")).toEqual({
      path: "/ide",
      param: "my-proj",
      query: new URLSearchParams(),
    });
    expect(parseHash("#/tasks?status=ready").path).toBe("/tasks");
  });

  it("exposes grouped control plane, ide, and platform routes", () => {
    const groups = new Set(ROUTES.map((r) => r.group));
    expect(groups.has("control")).toBe(true);
    expect(groups.has("ide")).toBe(true);
    expect(groups.has("platform")).toBe(true);
  });

  it("renders KpiCard and GaugeRing without inline styles", () => {
    const html = renderToStaticMarkup(
      <KpiCard label="Parallel Agents" value="3 / 4" hint="Running" percent={75} />,
    );
    expect(html).toContain("Parallel Agents");
    expect(html).toContain("75%");
    expect(html).not.toContain("style=");
    const gauge = renderToStaticMarkup(<GaugeRing percent={120} />);
    expect(gauge).toContain("100%");
  });
});

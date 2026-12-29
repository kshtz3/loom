import { describe, expect, it } from "vitest";
import {
  normalizeRelPath,
  resolveHostOrContainerPath,
  toMonacoLoomUri,
} from "../src/core/canonical-paths.ts";

describe("canonical-paths", () => {
  it("strips Docker /projects/<id>/ prefix and normalizes Windows slashes", () => {
    expect(normalizeRelPath("/projects/loom/loom-api/src/main.py", "loom")).toBe(
      "loom-api/src/main.py",
    );
    expect(normalizeRelPath("./loom-console\\src\\app.tsx")).toBe(
      "loom-console/src/app.tsx",
    );
  });

  it("rejects parent-traversal segments", () => {
    expect(normalizeRelPath("../secret.env")).toBe("");
    expect(normalizeRelPath("/projects/loom/../../etc/passwd", "loom")).toBe("");
  });

  it("builds deterministic loom:// URIs and resolves host vs container paths", () => {
    expect(toMonacoLoomUri("loom", "/projects/loom/src/app.tsx")).toBe(
      "loom://loom/src/app.tsx",
    );
    expect(
      resolveHostOrContainerPath(
        "loom-api/src/main.py",
        "D:\\Studies\\Project\\Git\\loom",
        "/projects/loom",
        true,
      ),
    ).toBe("D:\\Studies\\Project\\Git\\loom\\loom-api\\src\\main.py");
    expect(
      resolveHostOrContainerPath(
        "loom-api/src/main.py",
        "D:\\Studies\\Project\\Git\\loom",
        "/projects/loom",
        false,
      ),
    ).toBe("/projects/loom/loom-api/src/main.py");
  });
});

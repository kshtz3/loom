// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import {
  BrowserPreviewPane,
  CHROME_CDP_FLAG,
  CHROME_CDP_HOST,
  computeSandboxAttr,
  validatePreviewUrl,
} from "../src/workbench/browser-preview-pane.tsx";
import {
  ExtensionsDrawer,
  INSTALLED_EXTENSIONS_KEY,
  MCP_ENDPOINT_URL,
  POLICY_GATE_NOTE,
  classifyLicense,
  validateSignedPluginManifest,
} from "../src/views/extensions-drawer.tsx";

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("BrowserPreviewPane security and controls", () => {
  it("allows http://127.0.0.1:7062 with hardened sandbox and no top navigation", () => {
    const { container } = render(<BrowserPreviewPane initialUrl="http://127.0.0.1:7062" />);
    const iframe = screen.getByTitle("AIDE Live Preview") as HTMLIFrameElement;

    expect(iframe.src).toBe("http://127.0.0.1:7062/");
    expect(iframe.getAttribute("referrerpolicy")).toBe("no-referrer");
    expect(iframe.getAttribute("sandbox")).toBe("allow-scripts allow-forms allow-same-origin");
    expect(iframe.getAttribute("sandbox")).not.toContain("allow-top-navigation");
    expect(container.innerHTML).not.toContain("style=");
  });

  it("blocks javascript:, data:, file:, ftp:, and cloud metadata URLs with inline alert", () => {
    render(<BrowserPreviewPane initialUrl="http://127.0.0.1:7062" />);
    const input = screen.getByLabelText("Preview URL") as HTMLInputElement;
    const goBtn = screen.getByRole("button", { name: "Go" });
    const blockedCases = [
      "javascript:alert(1)",
      "data:text/html,<script>alert(1)</script>",
      "file:///etc/passwd",
      "ftp://example.com/archive.zip",
      "http://169.254.169.254/latest/meta-data/",
      "https://metadata.google.internal/computeMetadata/v1/",
      "http://example.com/not-loopback",
      "http://user:pass@localhost:8080/",
    ];

    for (const candidate of blockedCases) {
      fireEvent.change(input, { target: { value: candidate } });
      fireEvent.click(goBtn);
      expect(screen.getByRole("alert").textContent).toMatch(/Blocked|Plain HTTP|Embedded credentials/i);
      const iframe = screen.getByTitle("AIDE Live Preview") as HTMLIFrameElement;
      expect(iframe.getAttribute("src")).toBe("http://127.0.0.1:7062/");
    }

    expect(validatePreviewUrl("https://example.com/docs").ok).toBe(true);
    expect(validatePreviewUrl("http://localhost:5173").ok).toBe(true);
  });

  it("strips allow-same-origin automatically when preview URL matches parent origin", () => {
    const parentOrigin = window.location.origin;
    const cfg = computeSandboxAttr(`${parentOrigin}/preview`, parentOrigin);
    expect(cfg.sameOriginStripped).toBe(true);
    expect(cfg.sandbox).toBe("allow-scripts allow-forms");
    expect(cfg.sandbox).not.toContain("allow-same-origin");

    render(<BrowserPreviewPane initialUrl={`${parentOrigin}/app`} />);
    const iframe = screen.getByTitle("AIDE Live Preview") as HTMLIFrameElement;
    expect(iframe.getAttribute("sandbox")).toBe("allow-scripts allow-forms");
    expect(screen.getByText(/Same-origin guard: allow-same-origin disabled/i)).toBeTruthy();
  });

  it("switches viewport presets, tracks Back history, and renders Chrome CDP loopback hint", () => {
    render(<BrowserPreviewPane initialUrl="http://127.0.0.1:7062" />);
    const desktopBtn = screen.getByRole("button", { name: "Desktop" });
    const tabletBtn = screen.getByRole("button", { name: "Tablet" });
    const mobileBtn = screen.getByRole("button", { name: "Mobile" });
    const iframe = screen.getByTitle("AIDE Live Preview") as HTMLIFrameElement;

    expect(desktopBtn.getAttribute("aria-pressed")).toBe("true");
    expect(iframe.className).toContain("bp-frame-desktop");

    fireEvent.click(tabletBtn);
    expect(tabletBtn.getAttribute("aria-pressed")).toBe("true");
    expect(iframe.getAttribute("data-viewport")).toBe("tablet");
    expect(iframe.className).toContain("bp-frame-tablet");

    fireEvent.click(mobileBtn);
    expect(mobileBtn.getAttribute("aria-pressed")).toBe("true");
    expect(iframe.getAttribute("data-viewport")).toBe("mobile");
    expect(iframe.className).toContain("bp-frame-mobile");

    expect(screen.getByText(new RegExp(CHROME_CDP_HOST))).toBeTruthy();
    expect(screen.getByText(CHROME_CDP_FLAG)).toBeTruthy();
    expect(CHROME_CDP_FLAG).toContain("--remote-debugging-port=9222");

    // Navigate to a second allowed URL and step back
    const input = screen.getByLabelText("Preview URL") as HTMLInputElement;
    fireEvent.change(input, { target: { value: "https://example.com/status" } });
    fireEvent.click(screen.getByRole("button", { name: "Go" }));
    expect((screen.getByTitle("AIDE Live Preview") as HTMLIFrameElement).src).toBe("https://example.com/status");

    fireEvent.click(screen.getByRole("button", { name: "Preview back" }));
    expect((screen.getByTitle("AIDE Live Preview") as HTMLIFrameElement).src).toBe("http://127.0.0.1:7062/");
  });
});

describe("ExtensionsDrawer registry, local toggle, signed manifest, and MCP card", () => {
  it("falls back to curated offline pack on fetch failure and renders policy gate and license badges", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => {
      throw new Error("Blocked by CSP");
    }));

    const { container } = render(<ExtensionsDrawer />);

    await waitFor(() => {
      expect(screen.getByText("Offline Curated Pack")).toBeTruthy();
      expect(screen.getByText(/Extensions Registry unreachable or blocked by policy/i)).toBeTruthy();
    });

    expect(screen.getByText("AIDE Dark Dimmed Theme")).toBeTruthy();
    expect(screen.getAllByText(POLICY_GATE_NOTE).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/approved/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/GPL-3.0-only: review/i)).toBeTruthy();
    expect(classifyLicense("MIT")).toBe("approved");
    expect(classifyLicense("Proprietary")).toBe("review");
    expect(container.innerHTML).not.toContain("style=");
  });

  it("queries Open VSX safely with credentials omit and no-referrer", async () => {
    const fetchMock = vi.fn(async () =>
      new Response(
        JSON.stringify({
          extensions: [
            {
              name: "quiet-theme",
              displayName: "Quiet Theme",
              namespace: "acme",
              version: "2.1.0",
              license: "BSD-3-Clause",
              downloadCount: 5400,
              description: "Minimalist theme manifest.",
            },
          ],
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    render(<ExtensionsDrawer />);
    await waitFor(() => {
      expect(screen.getByText("Quiet Theme")).toBeTruthy();
      expect(screen.getByText("Extensions Registry Live")).toBeTruthy();
    });

    expect(fetchMock).toHaveBeenCalledWith(
      "https://open-vsx.org/api/-/search?query=&size=12",
      expect.objectContaining({
        credentials: "omit",
        referrerPolicy: "no-referrer",
      }),
    );
    expect(screen.getByText("BSD-3-Clause: approved")).toBeTruthy();
    expect(screen.getByText(/5,400/)).toBeTruthy();
  });

  it("toggles local install/uninstall metadata under aide_installed_extensions and survives corrupt JSON", async () => {
    localStorage.setItem(INSTALLED_EXTENSIONS_KEY, "{not-valid-json");
    vi.stubGlobal("fetch", vi.fn(async () => {
      throw new Error("offline");
    }));

    render(<ExtensionsDrawer />);
    await waitFor(() => {
      expect(screen.getByText("AIDE Dark Dimmed Theme")).toBeTruthy();
    });

    const installButtons = screen.getAllByRole("button", { name: "Install" });
    fireEvent.click(installButtons[0]);

    const storedAfterInstall = JSON.parse(localStorage.getItem(INSTALLED_EXTENSIONS_KEY) || "[]");
    expect(storedAfterInstall).toHaveLength(1);
    expect(storedAfterInstall[0].id).toBe("aide.theme-dark-dimmed");

    fireEvent.click(screen.getByRole("button", { name: "Uninstall" }));
    const storedAfterUninstall = JSON.parse(localStorage.getItem(INSTALLED_EXTENSIONS_KEY) || "[]");
    expect(storedAfterUninstall).toHaveLength(0);
  });

  it("validates signed manifest SHA-256 pinning and submits to POST /api/plugins", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.startsWith("https://open-vsx.org")) {
        throw new Error("offline");
      }
      if (url === "/api/plugins" && init?.method === "POST") {
        return new Response(JSON.stringify({ id: "plg_1" }), {
          status: 201,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response("{}", { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<ExtensionsDrawer />);
    const textarea = screen.getByLabelText("Signed plugin manifest JSON");
    const submitBtn = screen.getByRole("button", { name: "Submit Signed Manifest" });

    // Reject unsigned manifest client-side
    fireEvent.change(textarea, {
      target: {
        value: JSON.stringify({
          name: "demo-skill",
          version: "1.0.0",
          license: "MIT",
          checksum_sha256: "a".repeat(64),
          signature: "unsigned",
        }),
      },
    });
    fireEvent.click(submitBtn);
    expect(screen.getByRole("alert").textContent).toMatch(/signature/i);
    expect(validateSignedPluginManifest("{}").ok).toBe(false);

    // Submit valid SHA-256-pinned signed manifest to real backend route POST /api/plugins
    const validPayload = {
      name: "demo-skill",
      version: "1.0.0",
      license: "MIT",
      skills: ["audit-skill"],
      roles: [],
      checksum_sha256: "a".repeat(64),
      signature: "ed25519:dGVzdC1zaWduYXR1cmU=",
    };
    fireEvent.change(textarea, { target: { value: JSON.stringify(validPayload) } });
    fireEvent.click(submitBtn);

    await waitFor(() => {
      expect(screen.getByText(/Submitted signed manifest demo-skill@1\.0\.0 to \/api\/plugins/i)).toBeTruthy();
    });
    const postCall = fetchMock.mock.calls.find(([url]) => url === "/api/plugins");
    expect(postCall).toBeTruthy();
    expect(postCall?.[1]?.method).toBe("POST");
  });

  it("renders Antigravity & Gemini Access Card with placeholder-only MCP JSON and zero secrets", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => {
      throw new Error("offline");
    }));

    const { container } = render(<ExtensionsDrawer />);
    expect(screen.getByText("Antigravity & Gemini Access")).toBeTruthy();
    expect(screen.getByRole("link", { name: new RegExp(MCP_ENDPOINT_URL) }).getAttribute("href")).toBe(
      MCP_ENDPOINT_URL,
    );
    expect(screen.getByRole("link", { name: /Gemini API Key Setup/i }).getAttribute("href")).toBe("#/governance");

    const snippetEl = screen.getByLabelText("Antigravity MCP JSON config");
    const snippetText = snippetEl.textContent || "";
    expect(snippetText).toContain("${LOOM_MCP_API_KEY}");
    expect(snippetText).toContain(MCP_ENDPOINT_URL);
    expect(snippetText).not.toMatch(/AIza[0-9A-Za-z_-]{10,}|sk-[0-9A-Za-z_-]{10,}|lmcp_[0-9A-Za-z_-]+/);
    expect(container.innerHTML).not.toContain("style=");
  });
});
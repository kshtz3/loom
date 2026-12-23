import { useMemo, useState, type FormEvent } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  Copy,
  ExternalLink,
  Monitor,
  RotateCw,
  ShieldAlert,
  Smartphone,
  Tablet,
  X,
} from "lucide-react";
import { pushToast } from "../core/store.ts";
import { Badge } from "../ui/shared.tsx";

export type ViewportPreset = "desktop" | "tablet" | "mobile";

export interface PreviewValidationResult {
  ok: boolean;
  url?: string;
  error?: string;
}

export interface SandboxConfig {
  sandbox: string;
  sameOriginStripped: boolean;
}

export interface BrowserPreviewPaneProps {
  initialUrl?: string;
}

export const DEFAULT_PREVIEW_URL = "http://127.0.0.1:7062";
export const CHROME_CDP_HOST = "localhost:9222";
export const CHROME_CDP_FLAG = "--remote-debugging-port=9222 --remote-debugging-address=127.0.0.1";

const LOOPBACK_HTTP_HOSTS = new Set(["localhost", "127.0.0.1"]);
const BLOCKED_METADATA_HOSTS = new Set([
  "169.254.169.254",
  "metadata.google.internal",
  "metadata.goog",
  "metadata.azure.com",
]);

const VIEWPORT_PRESETS: { id: ViewportPreset; label: string; widthHint: string }[] = [
  { id: "desktop", label: "Desktop", widthHint: "100%" },
  { id: "tablet", label: "Tablet", widthHint: "768px" },
  { id: "mobile", label: "Mobile", widthHint: "390px" },
];

function hasUnsafeUrlChars(value: string): boolean {
  for (let i = 0; i < value.length; i += 1) {
    const code = value.charCodeAt(i);
    if (code < 0x20 || code === 0x7f || value[i] === "\\") {
      return true;
    }
  }
  return false;
}

function isLinkLocalIpv4(host: string): boolean {
  return /^169\.254\.\d{1,3}\.\d{1,3}$/.test(host);
}

/**
 * Restrict preview URLs to http://localhost:*, http://127.0.0.1:*, or https://
 * while rejecting dangerous schemes, embedded credentials, and cloud metadata endpoints.
 */
export function validatePreviewUrl(raw: string): PreviewValidationResult {
  const trimmed = raw.trim();
  if (!trimmed) {
    return { ok: false, error: "Enter a preview URL to load." };
  }
  if (hasUnsafeUrlChars(trimmed)) {
    return { ok: false, error: "URL contains disallowed control characters or backslashes." };
  }

  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    return { ok: false, error: "Invalid URL. Use http://localhost:*, http://127.0.0.1:*, or https://." };
  }

  if (parsed.username || parsed.password) {
    return { ok: false, error: "Embedded credentials in preview URLs are blocked." };
  }

  const protocol = parsed.protocol.toLowerCase();
  if (protocol !== "http:" && protocol !== "https:") {
    return {
      ok: false,
      error: `Blocked protocol "${protocol}". Only http://localhost:*, http://127.0.0.1:*, and https:// are allowed.`,
    };
  }

  const host = parsed.hostname.toLowerCase();
  if (BLOCKED_METADATA_HOSTS.has(host) || isLinkLocalIpv4(host)) {
    return { ok: false, error: `Blocked metadata or link-local host "${host}".` };
  }

  if (protocol === "http:" && !LOOPBACK_HTTP_HOSTS.has(host)) {
    return {
      ok: false,
      error: `Plain HTTP is restricted to localhost and 127.0.0.1 (got "${host}"). Use https:// for remote origins.`,
    };
  }

  return { ok: true, url: parsed.href };
}

/**
 * Compute sandbox flags without allow-top-navigation.
 * Drops allow-same-origin automatically when the target matches the parent origin
 * to prevent scripts from removing the sandbox attribute or reading parent storage.
 */
export function computeSandboxAttr(validatedUrl: string, parentOrigin?: string): SandboxConfig {
  const resolvedParent = parentOrigin ?? (typeof window !== "undefined" ? window.location.origin : "");
  let targetOrigin = "";
  try {
    targetOrigin = new URL(validatedUrl).origin;
  } catch {
    return { sandbox: "allow-scripts allow-forms", sameOriginStripped: true };
  }
  const sameOrigin = Boolean(resolvedParent) && resolvedParent !== "null" && targetOrigin === resolvedParent;
  if (sameOrigin) {
    return { sandbox: "allow-scripts allow-forms", sameOriginStripped: true };
  }
  return { sandbox: "allow-scripts allow-forms allow-same-origin", sameOriginStripped: false };
}

function viewportIcon(preset: ViewportPreset) {
  if (preset === "tablet") return <Tablet size={13} aria-hidden="true" />;
  if (preset === "mobile") return <Smartphone size={13} aria-hidden="true" />;
  return <Monitor size={13} aria-hidden="true" />;
}

export function BrowserPreviewPane({ initialUrl = DEFAULT_PREVIEW_URL }: BrowserPreviewPaneProps) {
  const initialCheck = useMemo(() => validatePreviewUrl(initialUrl), [initialUrl]);
  const [inputUrl, setInputUrl] = useState(initialCheck.ok ? initialCheck.url || DEFAULT_PREVIEW_URL : initialUrl);
  const [history, setHistory] = useState<string[]>(initialCheck.ok && initialCheck.url ? [initialCheck.url] : []);
  const [historyIndex, setHistoryIndex] = useState(initialCheck.ok && initialCheck.url ? 0 : -1);
  const [alertMessage, setAlertMessage] = useState<string | null>(initialCheck.ok ? null : initialCheck.error || null);
  const [viewport, setViewport] = useState<ViewportPreset>("desktop");
  const [reloadNonce, setReloadNonce] = useState(0);

  const activeUrl = historyIndex >= 0 ? history[historyIndex] : "";
  const sandboxConfig = useMemo(
    () => (activeUrl ? computeSandboxAttr(activeUrl) : { sandbox: "allow-scripts allow-forms", sameOriginStripped: false }),
    [activeUrl],
  );

  const handleNavigate = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const check = validatePreviewUrl(inputUrl);
    if (!check.ok || !check.url) {
      setAlertMessage(check.error || "Blocked preview URL.");
      return;
    }
    setAlertMessage(null);
    setInputUrl(check.url);
    const nextHistory = history.slice(0, historyIndex + 1);
    if (nextHistory[nextHistory.length - 1] !== check.url) {
      nextHistory.push(check.url);
      setHistory(nextHistory);
      setHistoryIndex(nextHistory.length - 1);
    } else {
      setReloadNonce((n) => n + 1);
    }
  };

  const handleBack = () => {
    if (historyIndex <= 0) return;
    const nextIdx = historyIndex - 1;
    setHistoryIndex(nextIdx);
    setInputUrl(history[nextIdx]);
    setAlertMessage(null);
  };

  const handleReload = () => {
    if (!activeUrl) return;
    setReloadNonce((n) => n + 1);
  };

  const handleCopyCdpFlag = () => {
    void navigator.clipboard?.writeText(CHROME_CDP_FLAG).then(
      () => pushToast("Copied Chrome CDP loopback flag", "good"),
      () => pushToast("Copy the CDP launch flag shown in the bar", "info"),
    );
  };

  return (
    <section className="bp-root" aria-label="Integrated Browser Preview">
      <div className="bp-toolbar">
        <div className="bp-nav-group">
          <button
            type="button"
            className="btn small ghost"
            aria-label="Preview back"
            title="Back"
            disabled={historyIndex <= 0}
            onClick={handleBack}
          >
            <ArrowLeft size={13} aria-hidden="true" />
          </button>
          <button
            type="button"
            className="btn small ghost"
            aria-label="Reload preview"
            title="Reload"
            disabled={!activeUrl}
            onClick={handleReload}
          >
            <RotateCw size={13} aria-hidden="true" />
          </button>
        </div>

        <form className="bp-url-form" onSubmit={handleNavigate} noValidate>
          <input
            type="text"
            className="bp-url-input"
            aria-label="Preview URL"
            placeholder="http://127.0.0.1:7062"
            value={inputUrl}
            onChange={(e) => setInputUrl(e.target.value)}
            autoComplete="off"
            spellCheck={false}
          />
          <button type="submit" className="btn small primary">
            Go
          </button>
        </form>

        <div className="bp-viewport-group" role="group" aria-label="Viewport presets">
          {VIEWPORT_PRESETS.map((preset) => (
            <button
              key={preset.id}
              type="button"
              className={`btn small bp-viewport-btn ${viewport === preset.id ? "active" : "ghost"}`}
              aria-pressed={viewport === preset.id}
              title={`${preset.label} (${preset.widthHint})`}
              onClick={() => setViewport(preset.id)}
            >
              {viewportIcon(preset.id)}
              <span>{preset.label}</span>
            </button>
          ))}
        </div>

        {activeUrl ? (
          <a
            className="btn small ghost bp-external-link"
            href={activeUrl}
            target="_blank"
            rel="noopener noreferrer nofollow"
            aria-label="Open preview externally"
          >
            <ExternalLink size={13} aria-hidden="true" />
            <span>Open</span>
          </a>
        ) : null}
      </div>

      <div className="bp-cdp-bar" aria-label="Chrome CDP status and sandbox guard">
        <div className="bp-cdp-left">
          <Badge tone="muted">CDP {CHROME_CDP_HOST} (unattached)</Badge>
          <code className="bp-cdp-flag">{CHROME_CDP_FLAG}</code>
          <button
            type="button"
            className="btn small ghost"
            aria-label="Copy Chrome CDP launch flag"
            onClick={handleCopyCdpFlag}
          >
            <Copy size={12} aria-hidden="true" />
            <span>Copy flag</span>
          </button>
        </div>
        <div className="bp-cdp-right">
          {sandboxConfig.sameOriginStripped ? (
            <Badge tone="warn">Same-origin guard: allow-same-origin disabled</Badge>
          ) : (
            <Badge tone="good">Sandbox active (no top-navigation)</Badge>
          )}
          <span className="muted">Loopback only. Never expose port 9222 externally.</span>
        </div>
      </div>

      {alertMessage ? (
        <div className="bp-alert" role="alert">
          <AlertTriangle size={15} aria-hidden="true" />
          <span className="grow">{alertMessage}</span>
          <button
            type="button"
            className="btn small ghost bp-alert-close"
            aria-label="Dismiss URL alert"
            onClick={() => setAlertMessage(null)}
          >
            <X size={13} aria-hidden="true" />
          </button>
        </div>
      ) : null}

      <div className="bp-stage">
        {activeUrl ? (
          <iframe
            key={`${activeUrl}-${reloadNonce}`}
            title="AIDE Live Preview"
            className={`bp-iframe bp-frame-${viewport}`}
            data-viewport={viewport}
            src={activeUrl}
            sandbox={sandboxConfig.sandbox}
            referrerPolicy="no-referrer"
            loading="lazy"
          />
        ) : (
          <div className="bp-blocked-state" role="status">
            <ShieldAlert size={24} aria-hidden="true" />
            <strong>Preview blocked</strong>
            <span>Enter a valid http://localhost:*, http://127.0.0.1:*, or https:// URL.</span>
          </div>
        )}
      </div>
    </section>
  );
}
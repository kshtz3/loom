import {
  desktopApiFetch,
  desktopSseClose,
  desktopSseSubscribe,
  isDesktopApp,
  type DesktopSseFrame,
} from "./desktop-bridge.ts";

export class ApiError extends Error {
  status: number;
  code: string;
  details: unknown;

  constructor(message: string, status = 500, code = "api_error", details?: unknown) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

type UnauthorizedHandler = () => void;
let onUnauthorized: UnauthorizedHandler | null = null;
let authToken = "";

export function setApiToken(token: string): void {
  authToken = isDesktopApp() ? "" : token;
}

export function setUnauthorizedHandler(fn: UnauthorizedHandler | null): void {
  onUnauthorized = fn;
}

export function parseEnvelope(raw: unknown, status: number): unknown {
  if (raw && typeof raw === "object" && "ok" in raw) {
    const env = raw as { ok: boolean; data?: unknown; error?: { message?: string; code?: string } };
    if (env.ok) return env.data;
    throw new ApiError(env.error?.message || `Request failed (${status})`, status, env.error?.code || "api_error", env.error);
  }
  return raw;
}

function handleApiResponseText<T>(status: number, ok: boolean, text: string): T {
  if (status === 401) {
    onUnauthorized?.();
    throw new ApiError("Authentication required", 401, "unauthorized");
  }
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      if (!ok) throw new ApiError(text, status, "http_error");
      return text as unknown as T;
    }
  }
  if (!ok) {
    const body = parsed as { detail?: string; error?: { message?: string; code?: string } } | null;
    const msg = body?.error?.message || body?.detail || `HTTP ${status}`;
    throw new ApiError(msg, status, body?.error?.code || "http_error", parsed);
  }
  return parseEnvelope(parsed, status) as T;
}

export async function apiRequest<T = unknown>(path: string, init: RequestInit = {}): Promise<T> {
  if (isDesktopApp()) {
    const method = (init.method || "GET").toUpperCase();
    const body = typeof init.body === "string" ? init.body : undefined;
    const proxied = await desktopApiFetch(method, path, body);
    return handleApiResponseText<T>(proxied.status, proxied.status >= 200 && proxied.status < 300, proxied.body);
  }
  const headers = new Headers(init.headers);
  if (!headers.has("Content-Type") && init.body && typeof init.body === "string") {
    headers.set("Content-Type", "application/json");
  }
  if (authToken) {
    headers.set("Authorization", `Bearer ${authToken}`);
  }
  const res = await fetch(path, { ...init, headers });
  const text = await res.text();
  return handleApiResponseText<T>(res.status, res.ok, text);
}

export interface SseEvent {
  id?: string;
  event: string;
  data: string;
}

export interface SseOptions {
  lastEventId?: string;
  retryDelayMs?: number;
  signal?: AbortSignal;
  onEvent: (evt: SseEvent) => void;
  onOpen?: () => void;
  onError?: (err: Error) => void;
}

interface SseParseState {
  id?: string;
  event: string;
  dataLines: string[];
  lastEventId: string;
}

function applySseLine(line: string, state: SseParseState, onEvent: (evt: SseEvent) => void): void {
  if (line === "") {
    if (state.dataLines.length > 0) {
      if (state.id !== undefined) {
        state.lastEventId = state.id;
      }
      onEvent({
        id: state.id,
        event: state.event || "message",
        data: state.dataLines.join("\n"),
      });
    }
    state.id = undefined;
    state.event = "";
    state.dataLines = [];
    return;
  }
  if (line.startsWith(":")) {
    return;
  }
  const colonIdx = line.indexOf(":");
  const field = colonIdx === -1 ? line : line.slice(0, colonIdx);
  let value = colonIdx === -1 ? "" : line.slice(colonIdx + 1);
  if (value.startsWith(" ")) {
    value = value.slice(1);
  }
  if (field === "id" && !value.includes("\0")) {
    state.id = value;
  } else if (field === "event") {
    state.event = value;
  } else if (field === "data") {
    state.dataLines.push(value);
  }
}

async function readSseBody(
  body: ReadableStream<Uint8Array>,
  state: SseParseState,
  onEvent: (evt: SseEvent) => void,
): Promise<void> {
  const reader = body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split(/\r?\n/);
      buffer = lines.pop() ?? "";
      for (const line of lines) {
        applySseLine(line, state, onEvent);
      }
    }
    const tail = decoder.decode();
    if (tail) {
      buffer += tail;
    }
    if (buffer) {
      applySseLine(buffer, state, onEvent);
      applySseLine("", state, onEvent);
    }
  } finally {
    reader.releaseLock();
  }
}

function subscribeDesktopSse(path: string, options: SseOptions): () => void {
  let closed = false;
  let lastEventId = options.lastEventId || "";
  let subId: string | null = null;

  const close = () => {
    closed = true;
    if (subId) {
      const idToClose = subId;
      subId = null;
      void desktopSseClose(idToClose);
    }
  };

  if (options.signal) {
    if (options.signal.aborted) return close;
    options.signal.addEventListener("abort", close, { once: true });
  }

  void desktopSseSubscribe(path, lastEventId || undefined, (frame: DesktopSseFrame) => {
    if (closed) return;
    if (frame.id) lastEventId = frame.id;
    options.onEvent({
      id: frame.id,
      event: frame.event || "message",
      data: frame.data,
    });
  })
    .then((id) => {
      if (closed) {
        void desktopSseClose(id);
        return;
      }
      subId = id;
      options.onOpen?.();
    })
    .catch((err) => {
      if (closed) return;
      options.onError?.(err instanceof Error ? err : new Error(String(err)));
    });

  return close;
}

/**
 * Subscribe to a Server-Sent Events endpoint using fetch() with Bearer auth
 * and Last-Event-ID reconnect support (or Tauri Rust proxy in AIDE Desktop).
 */
export function subscribeSse(path: string, options: SseOptions): () => void {
  if (isDesktopApp()) {
    return subscribeDesktopSse(path, options);
  }
  const retryDelayMs = options.retryDelayMs ?? 2000;
  const parseState: SseParseState = {
    event: "",
    dataLines: [],
    lastEventId: options.lastEventId || "",
  };
  let closed = false;
  let activeController: AbortController | null = null;
  let retryTimer: ReturnType<typeof setTimeout> | null = null;

  const close = () => {
    closed = true;
    if (retryTimer !== null) {
      clearTimeout(retryTimer);
      retryTimer = null;
    }
    activeController?.abort();
  };

  if (options.signal) {
    if (options.signal.aborted) {
      closed = true;
      return close;
    }
    options.signal.addEventListener("abort", close, { once: true });
  }

  const connect = async () => {
    if (closed) return;
    const controller = new AbortController();
    activeController = controller;

    const headers = new Headers({ Accept: "text/event-stream" });
    if (authToken) {
      headers.set("Authorization", `Bearer ${authToken}`);
    }
    if (parseState.lastEventId) {
      headers.set("Last-Event-ID", parseState.lastEventId);
    }

    try {
      const res = await fetch(path, { method: "GET", headers, signal: controller.signal });
      if (res.status === 401) {
        onUnauthorized?.();
        options.onError?.(new ApiError("Authentication required", 401, "unauthorized"));
        return;
      }
      if (!res.ok || !res.body) {
        throw new ApiError(`SSE request failed (${res.status})`, res.status, "sse_error");
      }
      options.onOpen?.();
      await readSseBody(res.body, parseState, options.onEvent);
    } catch (err) {
      if (closed || controller.signal.aborted) return;
      options.onError?.(err instanceof Error ? err : new Error(String(err)));
    }

    if (!closed) {
      retryTimer = setTimeout(() => {
        retryTimer = null;
        void connect();
      }, retryDelayMs);
    }
  };

  void connect();
  return close;
}

export const api = {
  get: <T = unknown>(path: string) => apiRequest<T>(path),
  post: <T = unknown>(path: string, body?: unknown) =>
    apiRequest<T>(path, { method: "POST", body: body !== undefined ? JSON.stringify(body) : undefined }),
  put: <T = unknown>(path: string, body?: unknown) =>
    apiRequest<T>(path, { method: "PUT", body: body !== undefined ? JSON.stringify(body) : undefined }),
  patch: <T = unknown>(path: string, body?: unknown) =>
    apiRequest<T>(path, { method: "PATCH", body: body !== undefined ? JSON.stringify(body) : undefined }),
  del: <T = unknown>(path: string) => apiRequest<T>(path, { method: "DELETE" }),
};

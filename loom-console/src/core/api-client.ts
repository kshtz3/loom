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
  authToken = token;
}

export function setUnauthorizedHandler(fn: UnauthorizedHandler | null): void {
  onUnauthorized = fn;
}

function parseEnvelope(raw: unknown, status: number): unknown {
  if (raw && typeof raw === "object" && "ok" in raw) {
    const env = raw as { ok: boolean; data?: unknown; error?: { message?: string; code?: string } };
    if (env.ok) return env.data;
    throw new ApiError(env.error?.message || `Request failed (${status})`, status, env.error?.code || "api_error", env.error);
  }
  return raw;
}

export async function apiRequest<T = unknown>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (!headers.has("Content-Type") && init.body && typeof init.body === "string") {
    headers.set("Content-Type", "application/json");
  }
  if (authToken) {
    headers.set("Authorization", `Bearer ${authToken}`);
  }
  const res = await fetch(path, { ...init, headers });
  if (res.status === 401) {
    onUnauthorized?.();
    throw new ApiError("Authentication required", 401, "unauthorized");
  }
  const text = await res.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      if (!res.ok) throw new ApiError(text, res.status, "http_error");
      return text as unknown as T;
    }
  }
  if (!res.ok) {
    const msg = (parsed as { detail?: string; error?: { message?: string } } | null)?.error?.message
      || (parsed as { detail?: string } | null)?.detail
      || `HTTP ${res.status}`;
    throw new ApiError(msg, res.status, "http_error", parsed);
  }
  return parseEnvelope(parsed, res.status) as T;
}

export const api = {
  get: <T = unknown>(path: string) => apiRequest<T>(path),
  post: <T = unknown>(path: string, body?: unknown) =>
    apiRequest<T>(path, { method: "POST", body: body !== undefined ? JSON.stringify(body) : undefined }),
  patch: <T = unknown>(path: string, body?: unknown) =>
    apiRequest<T>(path, { method: "PATCH", body: body !== undefined ? JSON.stringify(body) : undefined }),
  del: <T = unknown>(path: string) => apiRequest<T>(path, { method: "DELETE" }),
};

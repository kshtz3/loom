// API client for the Conductor console.
// Same-origin relative URLs only. The API token lives in browser local
// storage under TOKEN_KEY and is never hardcoded in source.

export const TOKEN_KEY = "conductor.token";
export const TOKEN_HEADER = "X-Conductor-Token";
export const UNAUTHORIZED_EVENT = "conductor:unauthorized";

export function getToken() {
  try {
    return localStorage.getItem(TOKEN_KEY) || "";
  } catch {
    return "";
  }
}

export function setToken(token) {
  const value = String(token || "").trim();
  if (!value) {
    clearToken();
    return;
  }
  localStorage.setItem(TOKEN_KEY, value);
}

export function clearToken() {
  try {
    localStorage.removeItem(TOKEN_KEY);
  } catch {
    // Storage unavailable; nothing to clear.
  }
}

export function hasToken() {
  return getToken() !== "";
}

// Error raised for any failed request.
// status: HTTP status (0 for network failures)
// code: backend error code such as "not_found", or a derived fallback
// message: human readable text for error states and toasts
export class ApiError extends Error {
  constructor(status, code, message, detail = null) {
    super(message || `Request failed (${status})`);
    this.name = "ApiError";
    this.status = status;
    this.code = code || "error";
    this.detail = detail;
  }
}

function formatValidationItem(item) {
  if (!item || typeof item !== "object") return String(item);
  const loc = Array.isArray(item.loc)
    ? item.loc.filter((part) => part !== "body").join(".")
    : "";
  const msg = item.msg || item.message || "invalid value";
  return loc ? `${loc}: ${msg}` : msg;
}

// Turns a FastAPI "detail" (string, validation list or object) into text.
export function detailMessage(detail) {
  if (detail == null) return "";
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map(formatValidationItem).join("; ");
  if (typeof detail === "object") {
    if (typeof detail.message === "string") return detail.message;
    if (typeof detail.msg === "string") return detail.msg;
    try {
      return JSON.stringify(detail);
    } catch {
      return String(detail);
    }
  }
  return String(detail);
}

function fallbackCode(status) {
  if (status === 401) return "unauthorized";
  if (status === 404) return "not_found";
  if (status === 409) return "conflict";
  if (status === 422) return "validation_failed";
  if (status >= 500) return "server_error";
  return "http_error";
}

async function readBody(response) {
  if (response.status === 204) return null;
  const text = await response.text();
  if (!text) return null;
  const type = response.headers.get("content-type") || "";
  if (type.includes("json")) {
    try {
      return JSON.parse(text);
    } catch {
      return text;
    }
  }
  return text;
}

function errorFromBody(status, statusText, body) {
  if (body && typeof body === "object" && !Array.isArray(body)) {
    const code = typeof body.error === "string" ? body.error : fallbackCode(status);
    const message = detailMessage(body.detail) || body.error || statusText;
    return new ApiError(status, code, message, body.detail ?? null);
  }
  const message = typeof body === "string" && body ? body : statusText;
  return new ApiError(status, fallbackCode(status), message || `HTTP ${status}`);
}

function notifyUnauthorized(error) {
  try {
    window.dispatchEvent(new CustomEvent(UNAUTHORIZED_EVENT, { detail: error }));
  } catch {
    // No window (for example, a non-browser check); ignore.
  }
}

// Builds a relative URL with optional query parameters.
// Empty, null and undefined values are skipped; arrays become comma lists.
export function withQuery(path, params) {
  if (!params) return path;
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    query.set(key, Array.isArray(value) ? value.join(",") : String(value));
  }
  const text = query.toString();
  if (!text) return path;
  return path + (path.includes("?") ? "&" : "?") + text;
}

function assertRelative(path) {
  if (typeof path !== "string" || !path.startsWith("/") || path.startsWith("//")) {
    throw new ApiError(0, "bad_path", `API path must be same-origin and start with "/": ${path}`);
  }
}

function buildHeaders(hasBody, extra) {
  const headers = { Accept: "application/json", ...(extra || {}) };
  const token = getToken();
  if (token) headers[TOKEN_HEADER] = token;
  if (hasBody) headers["Content-Type"] = "application/json";
  return headers;
}

async function send(method, path, body, extraHeaders) {
  assertRelative(path);
  const hasBody = body !== undefined;
  const init = {
    method,
    headers: buildHeaders(hasBody, extraHeaders),
    credentials: "same-origin",
  };
  if (hasBody) init.body = JSON.stringify(body);
  try {
    return await fetch(path, init);
  } catch (err) {
    const reason = err && err.message ? err.message : "network error";
    throw new ApiError(0, "network_error", `Cannot reach the API: ${reason}`);
  }
}

async function failWith(response) {
  const body = await readBody(response).catch(() => null);
  const error = errorFromBody(response.status, response.statusText, body);
  if (response.status === 401) notifyUnauthorized(error);
  throw error;
}

// Core request. Returns the parsed JSON body (or text, or null).
export async function api(method, path, body) {
  const response = await send(String(method).toUpperCase(), path, body);
  if (!response.ok) await failWith(response);
  return readBody(response);
}

export function get(path, params) {
  return api("GET", withQuery(path, params));
}

export function post(path, body) {
  return api("POST", path, body === undefined ? {} : body);
}

export function patch(path, body) {
  return api("PATCH", path, body === undefined ? {} : body);
}

export function put(path, body) {
  return api("PUT", path, body === undefined ? {} : body);
}

export function del(path) {
  return api("DELETE", path);
}

function filenameFrom(response, fallback) {
  const header = response.headers.get("content-disposition") || "";
  const star = /filename\*=(?:UTF-8'')?([^;]+)/i.exec(header);
  if (star) {
    try {
      return decodeURIComponent(star[1].trim().replace(/^"|"$/g, ""));
    } catch {
      // Fall through to the plain filename.
    }
  }
  const plain = /filename="?([^";]+)"?/i.exec(header);
  if (plain) return plain[1].trim();
  return fallback || "download";
}

function saveBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.rel = "noopener";
  link.style.display = "none";
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// Fetches an authenticated resource and saves it through a Blob URL.
// Returns the filename used.
export async function download(path, filename) {
  const response = await send("GET", path, undefined, { Accept: "*/*" });
  if (!response.ok) await failWith(response);
  const blob = await response.blob();
  const name = filename || filenameFrom(response, "download");
  saveBlob(blob, name);
  return name;
}

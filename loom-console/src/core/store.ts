import { useSyncExternalStore } from "react";
import { setApiToken, subscribeSse, type SseEvent } from "./api-client.ts";

export type ThemeMode =
  | "dark"
  | "medium"
  | "light"
  | "emerald"
  | "sapphire"
  | "champagne"
  | "ruby"
  | "aqua"
  | "forest"
  | "plum"
  | "monochrome"
  | "slate"
  | "serenity";

export const THEME_OPTIONS: { id: ThemeMode; label: string; subtitle: string }[] = [
  { id: "dark", label: "Dark Dimmed", subtitle: "Calm charcoal & slate" },
  { id: "monochrome", label: "Obsidian Mono", subtitle: "Neutral graphite & silver" },
  { id: "medium", label: "Amethyst Slate", subtitle: "Muted slate & violet" },
  { id: "light", label: "Soft Light", subtitle: "Crisp neutral daylight" },
  { id: "serenity", label: "Serenity Sage", subtitle: "Soft daylight sage" },
];

const ALL_THEME_IDS = new Set<string>([
  "dark",
  "medium",
  "light",
  "emerald",
  "sapphire",
  "champagne",
  "ruby",
  "aqua",
  "forest",
  "plum",
  "monochrome",
  "slate",
  "serenity",
]);

export interface ToastItem {
  id: string;
  kind: "good" | "bad" | "info";
  message: string;
}

export interface ProjectSummary {
  id: string;
  name: string;
  root_path: string;
  status?: string;
  active?: boolean;
  archived_at?: string | null;
  deleted_at?: string | null;
}

export interface LiveEventItem {
  id: string;
  event: string;
  kind: string;
  summary: string;
  message?: string;
  actor?: string;
  project_id?: string | null;
  ts: string;
  created_at: string;
  data?: Record<string, unknown>;
}

export interface ConsoleState {
  token: string;
  needsLogin: boolean;
  theme: ThemeMode;
  projectId: string;
  projects: ProjectSummary[];
  version: string;
  estopActive: boolean;
  health: Record<string, unknown> | null;
  paletteOpen: boolean;
  navOpen: boolean;
  sidebarCollapsed: boolean;
  toasts: ToastItem[];
  liveEvents: LiveEventItem[];
  sseConnected: boolean;
}

const STORAGE_TOKEN = "loom_api_token";
const STORAGE_THEME = "loom_theme";
const STORAGE_PROJECT = "loom_project";
const STORAGE_SIDEBAR_COLLAPSED = "loom_sidebar_collapsed";

function loadTheme(): ThemeMode {
  const saved = typeof localStorage !== "undefined" ? localStorage.getItem(STORAGE_THEME) : null;
  return saved && ALL_THEME_IDS.has(saved) ? (saved as ThemeMode) : "dark";
}

function applyTheme(theme: ThemeMode): void {
  if (typeof document !== "undefined") {
    document.documentElement.setAttribute("data-theme", theme);
  }
}

const initialToken = typeof localStorage !== "undefined" ? localStorage.getItem(STORAGE_TOKEN) || "" : "";
setApiToken(initialToken);
const initialTheme = loadTheme();
applyTheme(initialTheme);

let state: ConsoleState = {
  token: initialToken,
  needsLogin: !initialToken,
  theme: initialTheme,
  projectId: typeof localStorage !== "undefined" ? localStorage.getItem(STORAGE_PROJECT) || "" : "",
  projects: [],
  version: "v1.0.0",
  estopActive: false,
  health: null,
  paletteOpen: false,
  navOpen: false,
  sidebarCollapsed: typeof localStorage !== "undefined" ? localStorage.getItem(STORAGE_SIDEBAR_COLLAPSED) === "1" : false,
  toasts: [],
  liveEvents: [],
  sseConnected: false,
};

const listeners = new Set<() => void>();

function emit(): void {
  listeners.forEach((fn) => fn());
}

export function getState(): ConsoleState {
  return state;
}

export function setState(patch: Partial<ConsoleState>): void {
  state = { ...state, ...patch };
  emit();
}

export function setToken(token: string): void {
  setApiToken(token);
  if (typeof localStorage !== "undefined") {
    if (token) localStorage.setItem(STORAGE_TOKEN, token);
    else localStorage.removeItem(STORAGE_TOKEN);
  }
  if (!token) {
    stopEventStream();
  }
  setState({ token, needsLogin: !token });
}

export function setTheme(theme: ThemeMode): void {
  applyTheme(theme);
  if (typeof localStorage !== "undefined") {
    localStorage.setItem(STORAGE_THEME, theme);
  }
  setState({ theme });
}

export function setProjectId(projectId: string): void {
  if (typeof localStorage !== "undefined") {
    if (projectId) localStorage.setItem(STORAGE_PROJECT, projectId);
    else localStorage.removeItem(STORAGE_PROJECT);
  }
  setState({ projectId });
}

export function toggleSidebar(): void {
  const next = !state.sidebarCollapsed;
  if (typeof localStorage !== "undefined") {
    localStorage.setItem(STORAGE_SIDEBAR_COLLAPSED, next ? "1" : "0");
  }
  setState({ sidebarCollapsed: next });
}

export function pushToast(message: string, kind: "good" | "bad" | "info" = "info"): void {
  const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
  setState({ toasts: [...state.toasts, { id, kind, message }] });
  setTimeout(() => {
    setState({ toasts: state.toasts.filter((t) => t.id !== id) });
  }, 4500);
}

const MAX_LIVE_EVENTS = 100;
let closeEventStream: (() => void) | null = null;

function parseLiveEvent(evt: SseEvent): LiveEventItem {
  const fallbackTs = new Date().toISOString();
  const fallbackId = evt.id || `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
  let parsed: Record<string, unknown> | null = null;
  try {
    const raw: unknown = JSON.parse(evt.data);
    if (raw && typeof raw === "object") {
      parsed = raw as Record<string, unknown>;
    }
  } catch {
    parsed = null;
  }

  if (!parsed) {
    return {
      id: fallbackId,
      event: evt.event || "message",
      kind: evt.event || "message",
      summary: evt.data,
      message: evt.data,
      ts: fallbackTs,
      created_at: fallbackTs,
    };
  }

  const payload = parsed.payload && typeof parsed.payload === "object"
    ? (parsed.payload as Record<string, unknown>)
    : null;
  const inner = payload?.event && typeof payload.event === "object"
    ? (payload.event as Record<string, unknown>)
    : null;
  const src = inner ?? parsed;

  const id = String(src.id ?? parsed.event_id ?? fallbackId);
  const kind = String(src.kind ?? payload?.kind ?? parsed.type ?? evt.event ?? "message");
  const summary = String(src.summary ?? src.message ?? kind);
  const ts = String(src.ts ?? src.created_at ?? parsed.occurred_at ?? fallbackTs);
  const projectIdRaw = src.project_id ?? parsed.project_id;
  const projectId = typeof projectIdRaw === "string" ? projectIdRaw : null;
  const actor = typeof src.actor === "string" ? src.actor : undefined;
  const dataObj = src.data && typeof src.data === "object"
    ? (src.data as Record<string, unknown>)
    : payload?.data && typeof payload.data === "object"
      ? (payload.data as Record<string, unknown>)
      : undefined;

  return {
    id,
    event: evt.event || kind,
    kind,
    summary,
    message: typeof src.message === "string" ? src.message : summary,
    actor,
    project_id: projectId,
    ts,
    created_at: ts,
    data: dataObj,
  };
}

function handleLiveEvent(evt: SseEvent): void {
  const item = parseLiveEvent(evt);
  const nextEvents = [item, ...state.liveEvents.filter((e) => e.id !== item.id)].slice(
    0,
    MAX_LIVE_EVENTS,
  );
  const patch: Partial<ConsoleState> = { liveEvents: nextEvents };
  if (item.kind === "killswitch.activated" && item.data?.scope === "platform") {
    patch.estopActive = true;
  } else if (item.kind === "killswitch.released" && item.data?.scope === "platform") {
    patch.estopActive = false;
  }
  setState(patch);
}

/** Stop any active SSE event stream subscription and clear connection state. */
export function stopEventStream(): void {
  if (closeEventStream) {
    closeEventStream();
    closeEventStream = null;
  }
  if (state.sseConnected) {
    setState({ sseConnected: false });
  }
}

/** Subscribe to authenticated /api/v1/events SSE stream and populate liveEvents. */
export function startEventStream(projectId?: string): () => void {
  stopEventStream();
  if (!state.token) {
    return stopEventStream;
  }
  const path = projectId
    ? `/api/v1/events?project_id=${encodeURIComponent(projectId)}`
    : "/api/v1/events";
  closeEventStream = subscribeSse(path, {
    onOpen: () => setState({ sseConnected: true }),
    onError: () => setState({ sseConnected: false }),
    onEvent: handleLiveEvent,
  });
  return stopEventStream;
}

export function useConsoleStore(): ConsoleState {
  return useSyncExternalStore(
    (cb) => {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
    getState,
    getState,
  );
}

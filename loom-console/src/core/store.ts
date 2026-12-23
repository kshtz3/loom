import { useSyncExternalStore } from "react";
import { setApiToken, subscribeSse, type SseEvent } from "./api-client.ts";
import { desktopClearSession, desktopRestoreSession, desktopSetSession, isDesktopApp } from "./desktop-bridge.ts";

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
  "dark", "medium", "light", "emerald", "sapphire", "champagne",
  "ruby", "aqua", "forest", "plum", "monochrome", "slate", "serenity",
]);

export const STREAM_TOPICS = [
  "mission", "trajectory", "logs", "chat", "thread", "approval",
  "agent_message", "topology_flow", "file_changed", "reasoning", "done",
] as const;

export type StreamTopic = (typeof STREAM_TOPICS)[number];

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
  topic?: StreamTopic;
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
  desktopSessionActive: boolean;
  serverUrl: string;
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
  streamTopics: Record<StreamTopic, LiveEventItem[]>;
  sseConnected: boolean;
}

const STORAGE_TOKEN = "loom_api_token";
const STORAGE_SERVER_URL = "aide_server_url";
const DEFAULT_DESKTOP_SERVER_URL = "http://127.0.0.1:7060";
const STORAGE_THEME = "loom_theme";
const STORAGE_PROJECT = "loom_project";
const STORAGE_SIDEBAR_COLLAPSED = "loom_sidebar_collapsed";
const MAX_LIVE_EVENTS = 100;
const MAX_TOPIC_EVENTS = 40;

function emptyStreamTopics(): Record<StreamTopic, LiveEventItem[]> {
  return {
    mission: [], trajectory: [], logs: [], chat: [], thread: [], approval: [],
    agent_message: [], topology_flow: [], file_changed: [], reasoning: [], done: [],
  };
}

function loadTheme(): ThemeMode {
  const saved = typeof localStorage !== "undefined" ? localStorage.getItem(STORAGE_THEME) : null;
  return saved && ALL_THEME_IDS.has(saved) ? (saved as ThemeMode) : "dark";
}

function applyTheme(theme: ThemeMode): void {
  if (typeof document !== "undefined") {
    document.documentElement.setAttribute("data-theme", theme);
  }
}

function readInitialToken(): string {
  if (isDesktopApp() || typeof localStorage === "undefined") return "";
  return localStorage.getItem(STORAGE_TOKEN) || "";
}

const initialToken = readInitialToken();
setApiToken(initialToken);
const initialTheme = loadTheme();
applyTheme(initialTheme);

let state: ConsoleState = {
  token: initialToken,
  desktopSessionActive: false,
  serverUrl:
    (typeof localStorage !== "undefined" ? localStorage.getItem(STORAGE_SERVER_URL) : null) ||
    DEFAULT_DESKTOP_SERVER_URL,
  needsLogin: !initialToken,
  theme: initialTheme,
  projectId: typeof localStorage !== "undefined" ? localStorage.getItem(STORAGE_PROJECT) || "" : "",
  projects: [],
  version: "v2.0.0",
  estopActive: false,
  health: null,
  paletteOpen: false,
  navOpen: false,
  sidebarCollapsed: typeof localStorage !== "undefined" ? localStorage.getItem(STORAGE_SIDEBAR_COLLAPSED) === "1" : false,
  toasts: [],
  liveEvents: [],
  streamTopics: emptyStreamTopics(),
  sseConnected: false,
};

const listeners = new Set<() => void>();
let closeEventStream: (() => void) | null = null;

function emit(): void {
  listeners.forEach((fn) => fn());
}

export function getState(): ConsoleState {
  return state;
}

export function isAuthenticated(s: ConsoleState = state): boolean {
  return Boolean(s.token) || s.desktopSessionActive;
}

export function setState(patch: Partial<ConsoleState>): void {
  state = { ...state, ...patch };
  emit();
}

export function setServerUrl(serverUrl: string): void {
  const cleaned = serverUrl.trim() || DEFAULT_DESKTOP_SERVER_URL;
  if (typeof localStorage !== "undefined") {
    localStorage.setItem(STORAGE_SERVER_URL, cleaned);
  }
  setState({ serverUrl: cleaned });
}

export function setDesktopAuthenticated(authenticated: boolean, serverUrl?: string): void {
  const nextUrl = serverUrl?.trim() || state.serverUrl || DEFAULT_DESKTOP_SERVER_URL;
  if (typeof localStorage !== "undefined") {
    localStorage.removeItem(STORAGE_TOKEN);
    localStorage.setItem(STORAGE_SERVER_URL, nextUrl);
  }
  setApiToken("");
  if (!authenticated) {
    stopEventStream();
  }
  setState({
    token: "",
    desktopSessionActive: authenticated,
    serverUrl: nextUrl,
    needsLogin: !authenticated,
  });
}

export async function restoreDesktopSession(): Promise<boolean> {
  if (!isDesktopApp()) return false;
  try {
    const info = await desktopRestoreSession();
    setDesktopAuthenticated(info.authenticated, info.server_url);
    return info.authenticated;
  } catch {
    return false;
  }
}

export function setToken(token: string, serverUrl?: string): void {
  const desktop = isDesktopApp();
  setApiToken(token);
  if (typeof localStorage !== "undefined") {
    if (desktop || !token) localStorage.removeItem(STORAGE_TOKEN);
    else localStorage.setItem(STORAGE_TOKEN, token);
  }
  if (desktop) {
    const targetUrl = serverUrl || state.serverUrl || DEFAULT_DESKTOP_SERVER_URL;
    if (token) {
      void desktopSetSession(targetUrl, token);
    } else {
      void desktopClearSession();
      stopEventStream();
    }
    setDesktopAuthenticated(Boolean(token), targetUrl);
    return;
  }
  if (!token) {
    stopEventStream();
  }
  setState({ token, desktopSessionActive: false, needsLogin: !token });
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

function classifyStreamTopic(eventName: string, kind: string): StreamTopic | undefined {
  const e = eventName.toLowerCase();
  const k = kind.toLowerCase();
  if ((STREAM_TOPICS as readonly string[]).includes(e)) return e as StreamTopic;
  if ((STREAM_TOPICS as readonly string[]).includes(k)) return k as StreamTopic;
  if (k.startsWith("mission.") || e.startsWith("mission.")) return "mission";
  if (k.startsWith("topology") || e.startsWith("topology")) return "topology_flow";
  if (k.startsWith("trajectory") || k.startsWith("loop.") || k.startsWith("decision.")) return "trajectory";
  if (k.startsWith("log") || k.startsWith("run.")) return "logs";
  if (k.startsWith("chat")) return "chat";
  if (k.startsWith("thread")) return "thread";
  if (k.startsWith("approval")) return "approval";
  if (k.startsWith("agent_message") || k.startsWith("agent.message") || k.includes("handoff")) return "agent_message";
  if (k.startsWith("file.") || k.includes("file_changed") || k.startsWith("proof.ledger")) return "file_changed";
  if (k.startsWith("reasoning") || k.includes("thinking")) return "reasoning";
  if (k === "done" || k.endsWith(".done")) return "done";
  return undefined;
}

function parseLiveEvent(evt: SseEvent): LiveEventItem {
  const fallbackTs = new Date().toISOString();
  const fallbackId = evt.id || `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
  let parsed: Record<string, unknown> | null = null;
  try {
    const raw: unknown = JSON.parse(evt.data);
    if (raw && typeof raw === "object") parsed = raw as Record<string, unknown>;
  } catch {
    parsed = null;
  }

  if (!parsed) {
    const rawEvent = evt.event || "message";
    return {
      id: fallbackId,
      event: rawEvent,
      kind: rawEvent,
      topic: classifyStreamTopic(rawEvent, rawEvent),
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
  const eventName = evt.event || kind;
  const summary = String(src.summary ?? src.message ?? kind);
  const ts = String(src.ts ?? src.created_at ?? parsed.occurred_at ?? fallbackTs);
  const projectIdRaw = src.project_id ?? parsed.project_id;
  const projectId = typeof projectIdRaw === "string" ? projectIdRaw : null;
  const actor = typeof src.actor === "string" ? src.actor : undefined;
  const dataObj = src.data && typeof src.data === "object"
    ? (src.data as Record<string, unknown>)
    : payload?.data && typeof payload.data === "object"
      ? (payload.data as Record<string, unknown>)
      : (payload ?? undefined);

  return {
    id,
    event: eventName,
    kind,
    topic: classifyStreamTopic(eventName, kind),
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
  const nextEvents = [item, ...state.liveEvents.filter((e) => e.id !== item.id)].slice(0, MAX_LIVE_EVENTS);
  const nextTopics = item.topic
    ? {
        ...state.streamTopics,
        [item.topic]: [item, ...state.streamTopics[item.topic].filter((e) => e.id !== item.id)].slice(0, MAX_TOPIC_EVENTS),
      }
    : state.streamTopics;
  const patch: Partial<ConsoleState> = { liveEvents: nextEvents, streamTopics: nextTopics };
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

/** Subscribe to the single multiplexed /api/v1/events SSE stream. */
export function startEventStream(projectId?: string): () => void {
  stopEventStream();
  if (!isAuthenticated(state)) {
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

export function resetStreamTopics(): void {
  setState({ liveEvents: [], streamTopics: emptyStreamTopics() });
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

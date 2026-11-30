import { useSyncExternalStore } from "react";
import { setApiToken } from "./api-client.ts";

export type ThemeMode = "dark" | "medium" | "light" | "emerald" | "sapphire" | "champagne";

export const THEME_OPTIONS: { id: ThemeMode; label: string; subtitle: string }[] = [
  { id: "dark", label: "Amethyst Dark", subtitle: "Deep obsidian purple" },
  { id: "medium", label: "Amethyst Velvet", subtitle: "Rich royal amethyst" },
  { id: "light", label: "Amethyst Lilac", subtitle: "Crisp daylight lavender" },
  { id: "emerald", label: "Midnight Emerald", subtitle: "Obsidian emerald green" },
  { id: "sapphire", label: "Royal Sapphire", subtitle: "Deep cobalt & slate" },
  { id: "champagne", label: "Champagne Slate", subtitle: "Warm charcoal & gold" },
];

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
  toasts: ToastItem[];
}

const STORAGE_TOKEN = "loom_api_token";
const STORAGE_THEME = "loom_theme";
const STORAGE_PROJECT = "loom_project";

function loadTheme(): ThemeMode {
  const saved = typeof localStorage !== "undefined" ? localStorage.getItem(STORAGE_THEME) : null;
  const valid = new Set<string>(["dark", "medium", "light", "emerald", "sapphire", "champagne"]);
  return saved && valid.has(saved) ? (saved as ThemeMode) : "dark";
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
  toasts: [],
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

export function pushToast(message: string, kind: "good" | "bad" | "info" = "info"): void {
  const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
  setState({ toasts: [...state.toasts, { id, kind, message }] });
  setTimeout(() => {
    setState({ toasts: state.toasts.filter((t) => t.id !== id) });
  }, 4500);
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

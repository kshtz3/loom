export type TerminalThemeId =
  | "midnight"
  | "tokyo-night"
  | "dracula"
  | "solarized-dark"
  | "daylight";

export interface TerminalThemePreset {
  id: TerminalThemeId;
  label: string;
  description: string;
  cssClass: string;
  background: string;
  foreground: string;
  cursor: string;
  selectionBackground: string;
  border: string;
  muted: string;
}

export const TERMINAL_THEME_STORAGE_KEY = "loom_terminal_theme";
export const TERMINAL_FONT_SIZE_STORAGE_KEY = "loom_terminal_font_size";
export const TERMINAL_PREFS_EVENT = "loom:terminal-prefs-change";
export const OPEN_LOCAL_FILE_EVENT = "loom:open-local-file";

export interface TerminalFileRef {
  path: string;
  line: number;
  col?: number;
  raw: string;
}

export type TerminalOutputSegment =
  | { kind: "text"; text: string }
  | { kind: "file-ref"; ref: TerminalFileRef };

const FILE_REF_RE =
  /(?<![A-Za-z0-9_./\\-])((?:\.\/)?[A-Za-z0-9_.\-/\\]+\.[A-Za-z0-9]+):(\d+)(?::(\d+))?(?![A-Za-z0-9_])/g;

const URL_SCHEME_PREFIX_RE = /[A-Za-z][A-Za-z0-9+.-]*:\/\/\S*$/;

export function isSafeRelativeFilePath(candidate: string): boolean {
  if (!candidate || candidate.length > 260) return false;
  if (candidate.startsWith("/") || candidate.startsWith("\\")) return false;
  if (/^[A-Za-z]:/.test(candidate)) return false;
  if (/^[A-Za-z][A-Za-z0-9+.-]*:\/\//.test(candidate)) return false;
  if (/[<>|?*"\s\u0000-\u001f]/.test(candidate)) return false;

  const normalized = candidate.replace(/\\/g, "/").replace(/^\.\//, "");
  if (!normalized || normalized.startsWith("/")) return false;
  const parts = normalized.split("/");
  if (parts.some((seg) => !seg || seg === "..")) return false;

  const fileName = parts[parts.length - 1];
  const dot = fileName.lastIndexOf(".");
  if (dot <= 0 || dot === fileName.length - 1) return false;
  return true;
}

export function parseTerminalLineSegments(line: string): TerminalOutputSegment[] {
  if (!line || !line.includes(":")) {
    return [{ kind: "text", text: line }];
  }

  const segments: TerminalOutputSegment[] = [];
  let cursor = 0;
  FILE_REF_RE.lastIndex = 0;

  let match: RegExpExecArray | null;
  while ((match = FILE_REF_RE.exec(line)) !== null) {
    const start = match.index;
    const raw = match[0];
    const rawPath = match[1];
    const lineNum = Number(match[2]);
    const colNum = match[3] ? Number(match[3]) : undefined;
    const before = line.slice(0, start);

    const isInsideUrl = URL_SCHEME_PREFIX_RE.test(before);
    if (isInsideUrl || !isSafeRelativeFilePath(rawPath) || !Number.isInteger(lineNum) || lineNum < 1) {
      continue;
    }

    if (start > cursor) {
      segments.push({ kind: "text", text: line.slice(cursor, start) });
    }

    const normalizedPath = rawPath.replace(/\\/g, "/").replace(/^\.\//, "");
    segments.push({
      kind: "file-ref",
      ref: {
        path: normalizedPath,
        line: lineNum,
        col: colNum && Number.isInteger(colNum) && colNum >= 1 ? colNum : undefined,
        raw,
      },
    });
    cursor = start + raw.length;
  }

  if (cursor < line.length) {
    segments.push({ kind: "text", text: line.slice(cursor) });
  }

  return segments.length > 0 ? segments : [{ kind: "text", text: line }];
}

export function dispatchOpenLocalFile(ref: { path: string; line?: number }): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(
    new CustomEvent(OPEN_LOCAL_FILE_EVENT, {
      detail: { path: ref.path, line: ref.line },
    }),
  );
}

export const MIN_TERMINAL_FONT_SIZE = 11;
export const MAX_TERMINAL_FONT_SIZE = 20;
export const DEFAULT_TERMINAL_FONT_SIZE = 13;
export const DEFAULT_TERMINAL_THEME: TerminalThemeId = "midnight";

export const TERMINAL_THEMES: TerminalThemePreset[] = [
  {
    id: "midnight",
    label: "Midnight",
    description: "Deep slate canvas tuned for dark IDE focus",
    cssClass: "term-theme-midnight",
    background: "#0d1117",
    foreground: "#e6edf3",
    cursor: "#58a6ff",
    selectionBackground: "rgba(88, 166, 255, 0.28)",
    border: "#263042",
    muted: "#8b949e",
  },
  {
    id: "tokyo-night",
    label: "Tokyo Night",
    description: "Cool indigo base with crisp neon-blue contrast",
    cssClass: "term-theme-tokyo-night",
    background: "#1a1b26",
    foreground: "#c0caf5",
    cursor: "#7aa2f7",
    selectionBackground: "rgba(122, 162, 247, 0.26)",
    border: "#2f3549",
    muted: "#787c99",
  },
  {
    id: "dracula",
    label: "Dracula",
    description: "High-contrast charcoal with soft violet accents",
    cssClass: "term-theme-dracula",
    background: "#282a36",
    foreground: "#f8f8f2",
    cursor: "#bd93f9",
    selectionBackground: "rgba(189, 147, 249, 0.3)",
    border: "#44475a",
    muted: "#9aa5ce",
  },
  {
    id: "solarized-dark",
    label: "Solarized Dark",
    description: "Precision teal-slate palette with reduced eye strain",
    cssClass: "term-theme-solarized-dark",
    background: "#002b36",
    foreground: "#93a1a1",
    cursor: "#2aa198",
    selectionBackground: "rgba(42, 161, 152, 0.28)",
    border: "#073642",
    muted: "#657b83",
  },
  {
    id: "daylight",
    label: "Daylight",
    description: "Bright clean surface for well-lit workspaces",
    cssClass: "term-theme-daylight",
    background: "#f8fafc",
    foreground: "#0f172a",
    cursor: "#2563eb",
    selectionBackground: "rgba(37, 99, 235, 0.2)",
    border: "#cbd5e1",
    muted: "#475569",
  },
];

export function isTerminalThemeId(value: unknown): value is TerminalThemeId {
  return typeof value === "string" && TERMINAL_THEMES.some((t) => t.id === value);
}

export function getTerminalTheme(id: string | null | undefined): TerminalThemePreset {
  return TERMINAL_THEMES.find((t) => t.id === id) || TERMINAL_THEMES[0];
}

export function clampTerminalFontSize(size: number): number {
  if (!Number.isFinite(size)) return DEFAULT_TERMINAL_FONT_SIZE;
  return Math.min(MAX_TERMINAL_FONT_SIZE, Math.max(MIN_TERMINAL_FONT_SIZE, Math.round(size)));
}

export function loadTerminalTheme(): TerminalThemeId {
  try {
    const raw = window.localStorage.getItem(TERMINAL_THEME_STORAGE_KEY);
    return isTerminalThemeId(raw) ? raw : DEFAULT_TERMINAL_THEME;
  } catch {
    return DEFAULT_TERMINAL_THEME;
  }
}

export function loadTerminalFontSize(): number {
  try {
    const raw = Number(window.localStorage.getItem(TERMINAL_FONT_SIZE_STORAGE_KEY));
    return raw > 0 ? clampTerminalFontSize(raw) : DEFAULT_TERMINAL_FONT_SIZE;
  } catch {
    return DEFAULT_TERMINAL_FONT_SIZE;
  }
}

function emitTerminalPrefs(theme: TerminalThemeId, fontSize: number): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(
    new CustomEvent(TERMINAL_PREFS_EVENT, {
      detail: { theme, fontSize },
    }),
  );
}

export function saveTerminalTheme(theme: TerminalThemeId): void {
  const valid = isTerminalThemeId(theme) ? theme : DEFAULT_TERMINAL_THEME;
  try {
    window.localStorage.setItem(TERMINAL_THEME_STORAGE_KEY, valid);
  } catch {
    // Ignore storage quota or private mode failures.
  }
  emitTerminalPrefs(valid, loadTerminalFontSize());
}

export function saveTerminalFontSize(fontSize: number): number {
  const clamped = clampTerminalFontSize(fontSize);
  try {
    window.localStorage.setItem(TERMINAL_FONT_SIZE_STORAGE_KEY, String(clamped));
  } catch {
    // Ignore storage quota or private mode failures.
  }
  emitTerminalPrefs(loadTerminalTheme(), clamped);
  return clamped;
}

export function terminalFontSizeClass(fontSize: number): string {
  return `term-fs-${clampTerminalFontSize(fontSize)}`;
}

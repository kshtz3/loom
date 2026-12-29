import { useEffect, useMemo, useState } from "react";
import {
  Check,
  Code2,
  Cpu,
  FolderGit2,
  Keyboard,
  Search,
  Terminal,
  X,
} from "lucide-react";
import "../../css/settings-terminal.css";
import { THEME_OPTIONS, pushToast, setTheme, useConsoleStore } from "../core/store.ts";
import { resetWorkbenchLayout, useWorkbenchStore } from "../core/workbench-store.ts";

export type SettingsCategory = "editor" | "terminal" | "ai" | "shortcuts" | "workspace";

export const TERMINAL_THEME_STORAGE_KEY = "loom_terminal_theme";
export const TERMINAL_FONT_SIZE_STORAGE_KEY = "loom_terminal_font_size";
export const EDITOR_PREFS_STORAGE_KEY = "loom_editor_prefs";

export interface EditorPrefs {
  fontSize: number;
  tabSize: number;
  wordWrap: boolean;
  minimap: boolean;
  lineNumbers: boolean;
  formatOnSave: boolean;
  stickyScroll: boolean;
}

export const DEFAULT_EDITOR_PREFS: EditorPrefs = {
  fontSize: 13,
  tabSize: 2,
  wordWrap: true,
  minimap: false,
  lineNumbers: true,
  formatOnSave: true,
  stickyScroll: true,
};

export interface TerminalThemeOption {
  id: "midnight" | "tokyo-night" | "dracula" | "solarized-dark" | "daylight";
  label: string;
  swatchClass: string;
  sample: string;
}

export const MODAL_TERMINAL_THEMES: TerminalThemeOption[] = [
  { id: "midnight", label: "Midnight", swatchClass: "term-theme-midnight", sample: "$ loom status" },
  { id: "tokyo-night", label: "Tokyo Night", swatchClass: "term-theme-tokyo-night", sample: "$ loom status" },
  { id: "dracula", label: "Dracula", swatchClass: "term-theme-dracula", sample: "$ loom status" },
  { id: "solarized-dark", label: "Solarized Dark", swatchClass: "term-theme-solarized-dark", sample: "$ loom status" },
  { id: "daylight", label: "Daylight", swatchClass: "term-theme-daylight", sample: "$ loom status" },
];

const CATEGORIES: { id: SettingsCategory; label: string; icon: typeof Code2 }[] = [
  { id: "editor", label: "Editor", icon: Code2 },
  { id: "terminal", label: "Terminal & Themes", icon: Terminal },
  { id: "ai", label: "AI & Providers", icon: Cpu },
  { id: "shortcuts", label: "Keyboard Shortcuts", icon: Keyboard },
  { id: "workspace", label: "Workspace", icon: FolderGit2 },
];

const SHORTCUTS: { label: string; keys: string }[] = [
  { label: "Open Command Palette", keys: "Ctrl+Shift+P" },
  { label: "Quick Open / Palette", keys: "Ctrl+K" },
  { label: "Open Settings", keys: "Ctrl+," },
  { label: "Toggle Left Sidebar", keys: "Ctrl+B" },
  { label: "Toggle Integrated Terminal", keys: "Ctrl+J" },
  { label: "Toggle Right Assistant Panel", keys: "Ctrl+Alt+B" },
  { label: "Save Active File", keys: "Ctrl+S" },
  { label: "Command Palette (Fallback)", keys: "F1" },
];

function loadEditorPrefs(): EditorPrefs {
  try {
    const raw = window.localStorage.getItem(EDITOR_PREFS_STORAGE_KEY);
    if (!raw) return DEFAULT_EDITOR_PREFS;
    const parsed = JSON.parse(raw) as Partial<EditorPrefs>;
    return {
      fontSize: typeof parsed.fontSize === "number" ? parsed.fontSize : DEFAULT_EDITOR_PREFS.fontSize,
      tabSize: typeof parsed.tabSize === "number" ? parsed.tabSize : DEFAULT_EDITOR_PREFS.tabSize,
      wordWrap: typeof parsed.wordWrap === "boolean" ? parsed.wordWrap : DEFAULT_EDITOR_PREFS.wordWrap,
      minimap: typeof parsed.minimap === "boolean" ? parsed.minimap : DEFAULT_EDITOR_PREFS.minimap,
      lineNumbers: typeof parsed.lineNumbers === "boolean" ? parsed.lineNumbers : DEFAULT_EDITOR_PREFS.lineNumbers,
      formatOnSave: typeof parsed.formatOnSave === "boolean" ? parsed.formatOnSave : DEFAULT_EDITOR_PREFS.formatOnSave,
      stickyScroll: typeof parsed.stickyScroll === "boolean" ? parsed.stickyScroll : DEFAULT_EDITOR_PREFS.stickyScroll,
    };
  } catch {
    return DEFAULT_EDITOR_PREFS;
  }
}

function loadTerminalTheme(): TerminalThemeOption["id"] {
  try {
    const raw = window.localStorage.getItem(TERMINAL_THEME_STORAGE_KEY);
    if (MODAL_TERMINAL_THEMES.some((t) => t.id === raw)) {
      return raw as TerminalThemeOption["id"];
    }
  } catch {
    // ignore storage errors
  }
  return "midnight";
}

function loadTerminalFontSize(): number {
  try {
    const raw = Number(window.localStorage.getItem(TERMINAL_FONT_SIZE_STORAGE_KEY));
    if (Number.isFinite(raw) && raw >= 11 && raw <= 18) return raw;
  } catch {
    // ignore storage errors
  }
  return 13;
}

export function openSettingsModal(category?: SettingsCategory): void {
  window.dispatchEvent(new CustomEvent("loom:open-settings", { detail: { category } }));
}

function EditorCategory({
  prefs,
  onChange,
  filter,
}: {
  prefs: EditorPrefs;
  onChange: (next: EditorPrefs) => void;
  filter: string;
}) {
  const show = (label: string) => !filter || label.toLowerCase().includes(filter);
  return (
    <div className="stack">
      <div className="sm-section-head">
        <h3 className="sm-section-title">Editor</h3>
        <p className="sm-section-sub">Code editor typography, indentation, and formatting defaults.</p>
      </div>
      {show("font size") ? (
        <div className="sm-setting-row">
          <div className="sm-setting-info">
            <span className="sm-setting-label">Font Size</span>
            <span className="sm-setting-desc">Font size in pixels for code editors.</span>
          </div>
          <input type="number" className="sm-number" aria-label="Editor font size" min={11} max={20} value={prefs.fontSize} onChange={(e) => onChange({ ...prefs, fontSize: Math.min(20, Math.max(11, Number(e.target.value) || 13)) })} />
        </div>
      ) : null}
      {show("tab size") ? (
        <div className="sm-setting-row">
          <div className="sm-setting-info">
            <span className="sm-setting-label">Tab Size</span>
            <span className="sm-setting-desc">Spaces per tab character.</span>
          </div>
          <select className="sm-select" aria-label="Editor tab size" value={prefs.tabSize} onChange={(e) => onChange({ ...prefs, tabSize: Number(e.target.value) || 2 })}>
            <option value={2}>2 spaces</option>
            <option value={4}>4 spaces</option>
          </select>
        </div>
      ) : null}
      {show("word wrap") ? (
        <label className="sm-setting-row">
          <div className="sm-setting-info">
            <span className="sm-setting-label">Word Wrap</span>
            <span className="sm-setting-desc">Wrap long lines to fit the editor viewport.</span>
          </div>
          <input type="checkbox" className="switch" checked={prefs.wordWrap} onChange={(e) => onChange({ ...prefs, wordWrap: e.target.checked })} />
        </label>
      ) : null}
      {show("line numbers") ? (
        <label className="sm-setting-row">
          <div className="sm-setting-info">
            <span className="sm-setting-label">Line Numbers</span>
            <span className="sm-setting-desc">Display line numbers in the editor gutter.</span>
          </div>
          <input type="checkbox" className="switch" checked={prefs.lineNumbers} onChange={(e) => onChange({ ...prefs, lineNumbers: e.target.checked })} />
        </label>
      ) : null}
      {show("minimap") ? (
        <label className="sm-setting-row">
          <div className="sm-setting-info">
            <span className="sm-setting-label">Minimap</span>
            <span className="sm-setting-desc">Show the condensed code overview on the right edge.</span>
          </div>
          <input type="checkbox" className="switch" checked={prefs.minimap} onChange={(e) => onChange({ ...prefs, minimap: e.target.checked })} />
        </label>
      ) : null}
      {show("sticky scroll") ? (
        <label className="sm-setting-row">
          <div className="sm-setting-info">
            <span className="sm-setting-label">Sticky Scroll</span>
            <span className="sm-setting-desc">Pin enclosing scopes at the top of the editor viewport.</span>
          </div>
          <input type="checkbox" className="switch" checked={prefs.stickyScroll} onChange={(e) => onChange({ ...prefs, stickyScroll: e.target.checked })} />
        </label>
      ) : null}
      {show("format on save") ? (
        <label className="sm-setting-row">
          <div className="sm-setting-info">
            <span className="sm-setting-label">Format on Save</span>
            <span className="sm-setting-desc">Automatically normalize whitespace when saving files.</span>
          </div>
          <input type="checkbox" className="switch" checked={prefs.formatOnSave} onChange={(e) => onChange({ ...prefs, formatOnSave: e.target.checked })} />
        </label>
      ) : null}
    </div>
  );
}

function TerminalCategory({
  termTheme,
  termFontSize,
  onThemeChange,
  onFontSizeChange,
}: {
  termTheme: TerminalThemeOption["id"];
  termFontSize: number;
  onThemeChange: (id: TerminalThemeOption["id"]) => void;
  onFontSizeChange: (size: number) => void;
}) {
  const { theme } = useConsoleStore();
  return (
    <div className="stack">
      <div className="sm-section-head">
        <h3 className="sm-section-title">Terminal &amp; Themes</h3>
        <p className="sm-section-sub">Color themes for the workbench and Integrated Terminal.</p>
      </div>
      <div className="sm-setting-row">
        <div className="sm-setting-info">
          <span className="sm-setting-label">Integrated Terminal Font Size</span>
          <span className="sm-setting-desc">Applied immediately to Integrated Terminal sessions.</span>
        </div>
        <select className="sm-select" aria-label="Terminal font size" value={termFontSize} onChange={(e) => onFontSizeChange(Number(e.target.value) || 13)}>
          {[11, 12, 13, 14, 15, 16].map((size) => <option key={size} value={size}>{size}px</option>)}
        </select>
      </div>
      <div className="stack">
        <span className="sm-setting-label">Terminal Color Theme</span>
        <div className="sm-term-grid">
          {MODAL_TERMINAL_THEMES.map((opt) => {
            const active = termTheme === opt.id;
            return (
              <button key={opt.id} type="button" className={`sm-term-card ${active ? "active" : ""}`} aria-pressed={active} onClick={() => onThemeChange(opt.id)}>
                <span className={`sm-term-swatch ${opt.swatchClass}`}>{opt.sample}</span>
                <div className="row">
                  <span className="sm-term-name">{opt.label}</span>
                  <span className="spacer" />
                  {active ? <Check size={13} aria-hidden="true" /> : null}
                </div>
              </button>
            );
          })}
        </div>
      </div>
      <div className="stack">
        <span className="sm-setting-label">Workbench Color Theme</span>
        <div className="theme-grid">
          {THEME_OPTIONS.map((opt) => {
            const active = theme === opt.id;
            return (
              <button key={opt.id} type="button" data-preview-theme={opt.id} className={`theme-preview ${active ? "active" : ""}`} onClick={() => { setTheme(opt.id); pushToast(`Theme switched to ${opt.label}`, "good"); }}>
                <div className="row">
                  <strong>{opt.label}</strong>
                  <span className="spacer" />
                  {active ? <Check size={13} aria-hidden="true" /> : null}
                </div>
                <span className="muted small">{opt.subtitle}</span>
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}

export function SettingsModal() {
  const [open, setOpen] = useState(false);
  const [category, setCategory] = useState<SettingsCategory>("editor");
  const [query, setQuery] = useState("");
  const [editorPrefs, setEditorPrefs] = useState<EditorPrefs>(() => loadEditorPrefs());
  const [termTheme, setTermTheme] = useState<TerminalThemeOption["id"]>(() => loadTerminalTheme());
  const [termFontSize, setTermFontSize] = useState<number>(() => loadTerminalFontSize());
  const wb = useWorkbenchStore();

  useEffect(() => {
    const onOpen = (evt: Event) => {
      const detail = (evt as CustomEvent<{ category?: SettingsCategory }>).detail;
      if (detail?.category && CATEGORIES.some((c) => c.id === detail.category)) {
        setCategory(detail.category);
      }
      setOpen(true);
    };
    const onKeyDown = (evt: KeyboardEvent) => {
      const mod = evt.ctrlKey || evt.metaKey;
      if (mod && evt.key === ",") {
        evt.preventDefault();
        setOpen((prev) => !prev);
      } else if (evt.key === "Escape" && open) {
        evt.preventDefault();
        setOpen(false);
      }
    };
    window.addEventListener("loom:open-settings", onOpen);
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("loom:open-settings", onOpen);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  const updateEditorPrefs = (next: EditorPrefs) => {
    setEditorPrefs(next);
    try {
      window.localStorage.setItem(EDITOR_PREFS_STORAGE_KEY, JSON.stringify(next));
    } catch {
      // ignore storage errors
    }
    window.dispatchEvent(new CustomEvent("loom:editor-prefs-change", { detail: next }));
  };

  const updateTerminalPrefs = (themeId: TerminalThemeOption["id"], fontSize: number) => {
    setTermTheme(themeId);
    setTermFontSize(fontSize);
    try {
      window.localStorage.setItem(TERMINAL_THEME_STORAGE_KEY, themeId);
      window.localStorage.setItem(TERMINAL_FONT_SIZE_STORAGE_KEY, String(fontSize));
    } catch {
      // ignore storage errors
    }
    window.dispatchEvent(new CustomEvent("loom:terminal-prefs-change", { detail: { theme: themeId, fontSize } }));
  };

  const filter = query.trim().toLowerCase();
  const filteredShortcuts = useMemo(
    () => SHORTCUTS.filter((s) => !filter || `${s.label} ${s.keys}`.toLowerCase().includes(filter)),
    [filter],
  );

  if (!open) return null;

  const navigateAndClose = (hash: string) => {
    window.location.hash = hash;
    setOpen(false);
  };

  return (
    <div className="sm-backdrop" role="presentation" onClick={() => setOpen(false)}>
      <div className="sm-modal" role="dialog" aria-modal="true" aria-label="Settings" onClick={(e) => e.stopPropagation()}>
        <header className="sm-header">
          <h2 className="sm-title">Settings</h2>
          <div className="sm-search-wrap">
            <Search size={14} className="sm-search-icon" aria-hidden="true" />
            <input type="search" className="sm-search-input" aria-label="Search settings" placeholder="Search settings or shortcuts..." value={query} onChange={(e) => setQuery(e.target.value)} />
          </div>
          <button type="button" className="btn ghost small" aria-label="Close settings" onClick={() => setOpen(false)}>
            <X size={15} aria-hidden="true" />
          </button>
        </header>
        <div className="sm-body">
          <nav className="sm-sidebar" aria-label="Settings categories">
            {CATEGORIES.map((cat) => {
              const Icon = cat.icon;
              const active = category === cat.id;
              return (
                <button key={cat.id} type="button" className={`sm-nav-item ${active ? "active" : ""}`} aria-current={active ? "page" : undefined} onClick={() => setCategory(cat.id)}>
                  <Icon size={14} aria-hidden="true" />
                  <span>{cat.label}</span>
                </button>
              );
            })}
          </nav>

          <main className="sm-content">
            {category === "editor" ? (
              <EditorCategory prefs={editorPrefs} onChange={updateEditorPrefs} filter={filter} />
            ) : null}

            {category === "terminal" ? (
              <TerminalCategory
                termTheme={termTheme}
                termFontSize={termFontSize}
                onThemeChange={(id) => updateTerminalPrefs(id, termFontSize)}
                onFontSizeChange={(size) => updateTerminalPrefs(termTheme, size)}
              />
            ) : null}

            {category === "ai" ? (
              <div className="stack">
                <div className="sm-section-head">
                  <h3 className="sm-section-title">AI &amp; Providers</h3>
                  <p className="sm-section-sub">Active model routing and credential-isolated provider settings.</p>
                </div>
                <div className="sm-setting-row">
                  <div className="sm-setting-info">
                    <span className="sm-setting-label">Active Model</span>
                    <span className="sm-setting-desc">{wb.selectedAiModel || wb.statusMeta.activeModel || "Default orchestrator model"}</span>
                  </div>
                  <button type="button" className="btn small" onClick={() => navigateAndClose("#/settings")}>
                    Platform Config
                  </button>
                </div>
                <div className="sm-setting-row">
                  <div className="sm-setting-info">
                    <span className="sm-setting-label">Provider API Keys &amp; Vault</span>
                    <span className="sm-setting-desc">Configure provider keys and MCP credentials in Governance.</span>
                  </div>
                  <button type="button" className="btn small primary" onClick={() => navigateAndClose("#/governance")}>
                    Open Governance
                  </button>
                </div>
              </div>
            ) : null}

            {category === "shortcuts" ? (
              <div className="stack">
                <div className="sm-section-head">
                  <h3 className="sm-section-title">Keyboard Shortcuts</h3>
                  <p className="sm-section-sub">Core keybindings active across the workbench.</p>
                </div>
                <div className="sm-shortcut-list">
                  {filteredShortcuts.map((s) => (
                    <div key={s.keys} className="sm-shortcut-row">
                      <span>{s.label}</span>
                      <kbd className="sm-kbd">{s.keys}</kbd>
                    </div>
                  ))}
                </div>
              </div>
            ) : null}

            {category === "workspace" ? (
              <div className="stack">
                <div className="sm-section-head">
                  <h3 className="sm-section-title">Workspace</h3>
                  <p className="sm-section-sub">Local folder binding, panel layout, and full platform settings.</p>
                </div>
                <div className="sm-setting-row">
                  <div className="sm-setting-info">
                    <span className="sm-setting-label">Active Folder</span>
                    <span className="sm-setting-desc">{wb.localWorkspaceRoot || "No local workspace folder opened"}</span>
                  </div>
                  <button type="button" className="btn small" onClick={() => navigateAndClose("#/ide")}>
                    Open IDE
                  </button>
                </div>
                <div className="sm-setting-row">
                  <div className="sm-setting-info">
                    <span className="sm-setting-label">Reset Workbench Layout</span>
                    <span className="sm-setting-desc">Restore sidebar, right panel, and terminal heights to defaults.</span>
                  </div>
                  <button
                    type="button"
                    className="btn small"
                    onClick={() => {
                      resetWorkbenchLayout();
                      pushToast("Workbench layout reset to defaults", "good");
                    }}
                  >
                    Reset Layout
                  </button>
                </div>
                <div className="sm-setting-row">
                  <div className="sm-setting-info">
                    <span className="sm-setting-label">Advanced Platform Settings</span>
                    <span className="sm-setting-desc">Edit server timeouts, concurrency, and governance limits.</span>
                  </div>
                  <button type="button" className="btn small" onClick={() => navigateAndClose("#/settings")}>
                    Open Full Page
                  </button>
                </div>
              </div>
            ) : null}
          </main>
        </div>

        <footer className="sm-footer">
          <span>Press Ctrl+, to toggle Settings</span>
          <span>Changes are saved automatically</span>
        </footer>
      </div>
    </div>
  );
}

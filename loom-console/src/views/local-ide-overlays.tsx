import { useEffect, useRef } from "react";
import { X } from "lucide-react";

import type { WorkspaceDirEntry } from "../core/desktop-bridge.ts";

export interface LocalIdeSettings {
  fontSize: number;
  tabSize: number;
  wordWrap: boolean;
  minimap: boolean;
  autoSave: boolean;
}

export const DEFAULT_LOCAL_IDE_SETTINGS: LocalIdeSettings = {
  fontSize: 13,
  tabSize: 2,
  wordWrap: true,
  minimap: false,
  autoSave: false,
};

export interface ContextMenuState {
  x: number;
  y: number;
  entry: WorkspaceDirEntry | null;
}

export const LOCAL_SHORTCUTS: Array<{ keys: string; label: string }> = [
  { keys: "Ctrl+Shift+P", label: "Open Command Palette" },
  { keys: "Ctrl+K", label: "Quick open / Command Palette" },
  { keys: "Ctrl+S", label: "Save active file to disk" },
  { keys: "Ctrl+W", label: "Close active tab" },
  { keys: "Ctrl+P", label: "Focus explorer file filter" },
  { keys: "Ctrl+`", label: "Toggle Integrated Terminal" },
  { keys: "Ctrl+Shift+G", label: "Toggle Git diff" },
  { keys: "Ctrl+,", label: "Open IDE Settings" },
  { keys: "Ctrl+/", label: "Toggle keyboard shortcuts" },
  { keys: "Right-Click", label: "Open explorer or tab context menu" },
];

export function LocalContextMenu({
  menu,
  onClose,
  onOpen,
  onRename,
  onCopyPath,
  onCopyFullPath,
  onNewFile,
  onNewFolder,
  onDelete,
  onRefresh,
  onOpenTerminal,
  onOpenPalette,
}: {
  menu: ContextMenuState;
  onClose: () => void;
  onOpen: (entry: WorkspaceDirEntry) => void;
  onRename: (entry: WorkspaceDirEntry) => void;
  onCopyPath: (entry: WorkspaceDirEntry) => void;
  onCopyFullPath?: (entry: WorkspaceDirEntry) => void;
  onNewFile: () => void;
  onNewFolder: () => void;
  onDelete: (entry: WorkspaceDirEntry) => void;
  onRefresh: () => void;
  onOpenTerminal?: () => void;
  onOpenPalette?: () => void;
}) {
  const entry = menu.entry;
  return (
    <>
      <div
        className="ide-context-menu-anchor"
        onClick={onClose}
        onContextMenu={(e) => {
          e.preventDefault();
          onClose();
        }}
      />
      <ContextMenuPositioner menu={menu} onClose={onClose} label="Explorer context menu">
        {entry ? (
          <>
            <button type="button" role="menuitem" className="ide-context-item" onClick={() => { onOpen(entry); onClose(); }}>
              Open {entry.is_dir ? "Folder" : "File"}
            </button>
            <button type="button" role="menuitem" className="ide-context-item" onClick={() => { onRename(entry); onClose(); }}>
              Rename
            </button>
            <button type="button" role="menuitem" className="ide-context-item" onClick={() => { onCopyPath(entry); onClose(); }}>
              Copy Relative Path
            </button>
            {onCopyFullPath ? (
              <button type="button" role="menuitem" className="ide-context-item" onClick={() => { onCopyFullPath(entry); onClose(); }}>
                Copy Full Path
              </button>
            ) : null}
          </>
        ) : null}
        <button type="button" role="menuitem" className="ide-context-item" onClick={() => { onNewFile(); onClose(); }}>
          New File
        </button>
        <button type="button" role="menuitem" className="ide-context-item" onClick={() => { onNewFolder(); onClose(); }}>
          New Folder
        </button>
        <button type="button" role="menuitem" className="ide-context-item" onClick={() => { onRefresh(); onClose(); }}>
          Refresh Explorer
        </button>
        {!entry && onOpenTerminal ? (
          <button type="button" role="menuitem" className="ide-context-item" onClick={() => { onOpenTerminal(); onClose(); }}>
            Open Integrated Terminal
          </button>
        ) : null}
        {!entry && onOpenPalette ? (
          <button type="button" role="menuitem" className="ide-context-item" onClick={() => { onOpenPalette(); onClose(); }}>
            Command Palette (Ctrl+Shift+P)
          </button>
        ) : null}
        {entry ? (
          <button type="button" role="menuitem" className="ide-context-item danger" onClick={() => { onDelete(entry); onClose(); }}>
            Delete
          </button>
        ) : null}
      </ContextMenuPositioner>
    </>
  );
}

function ContextMenuPositioner({
  menu,
  label,
  onClose,
  children,
}: {
  menu: ContextMenuState;
  label: string;
  onClose: () => void;
  children: React.ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const maxX = Math.max(8, window.innerWidth - 220);
    const maxY = Math.max(8, window.innerHeight - 300);
    el.style.left = `${Math.min(Math.max(8, menu.x), maxX)}px`;
    el.style.top = `${Math.min(Math.max(8, menu.y), maxY)}px`;
  }, [menu.x, menu.y]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div ref={ref} className="ide-context-menu" role="menu" aria-label={label}>
      {children}
    </div>
  );
}

export function LocalSettingsPanel({
  settings,
  onChange,
  onClose,
}: {
  settings: LocalIdeSettings;
  onChange: (next: LocalIdeSettings) => void;
  onClose: () => void;
}) {
  const openFullSettings = () => {
    window.dispatchEvent(new CustomEvent("loom:open-settings", { detail: { category: "editor" } }));
  };

  return (
    <section className="ide-pane" aria-label="IDE Settings">
      <div className="ide-pane-head">
        <strong>IDE Settings (Saved Locally)</strong>
        <span className="spacer" />
        <button type="button" className="btn ghost small" onClick={openFullSettings}>
          Open Full Settings
        </button>
        <button type="button" className="btn ghost small" onClick={onClose} aria-label="Close settings">
          <X size={12} /> Close
        </button>
      </div>
      <div className="ide-settings-grid">
        <label className="stack">
          <span>Editor Font Size ({settings.fontSize}px)</span>
          <input
            type="range"
            min={11}
            max={22}
            value={settings.fontSize}
            onChange={(e) => onChange({ ...settings, fontSize: Number(e.target.value) })}
          />
        </label>
        <label className="stack">
          <span>Tab Size ({settings.tabSize} spaces)</span>
          <input
            type="range"
            min={2}
            max={8}
            step={2}
            value={settings.tabSize}
            onChange={(e) => onChange({ ...settings, tabSize: Number(e.target.value) })}
          />
        </label>
        <label className="row">
          <input
            type="checkbox"
            checked={settings.wordWrap}
            onChange={(e) => onChange({ ...settings, wordWrap: e.target.checked })}
          />
          <span>Word Wrap</span>
        </label>
        <label className="row">
          <input
            type="checkbox"
            checked={settings.minimap}
            onChange={(e) => onChange({ ...settings, minimap: e.target.checked })}
          />
          <span>Show Minimap</span>
        </label>
        <label className="row">
          <input
            type="checkbox"
            checked={settings.autoSave}
            onChange={(e) => onChange({ ...settings, autoSave: e.target.checked })}
          />
          <span>Auto-Save on Edit</span>
        </label>
      </div>
    </section>
  );
}

export function LocalTabContextMenu({
  menu,
  onClose,
  onCloseTab,
  onCloseOthers,
  onCloseAll,
  onCopyPath,
  onCopyFullPath,
}: {
  menu: { x: number; y: number; path: string };
  onClose: () => void;
  onCloseTab: (path: string) => void;
  onCloseOthers: (path: string) => void;
  onCloseAll?: () => void;
  onCopyPath: (path: string) => void;
  onCopyFullPath?: (path: string) => void;
}) {
  return (
    <>
      <div
        className="ide-context-menu-anchor"
        onClick={onClose}
        onContextMenu={(e) => {
          e.preventDefault();
          onClose();
        }}
      />
      <ContextMenuPositioner menu={{ x: menu.x, y: menu.y, entry: null }} label="Tab context menu" onClose={onClose}>
        <button type="button" role="menuitem" className="ide-context-item" onClick={() => { onCopyPath(menu.path); onClose(); }}>
          Copy Relative Path
        </button>
        {onCopyFullPath ? (
          <button type="button" role="menuitem" className="ide-context-item" onClick={() => { onCopyFullPath(menu.path); onClose(); }}>
            Copy Full Path
          </button>
        ) : null}
        <button type="button" role="menuitem" className="ide-context-item" onClick={() => { onCloseOthers(menu.path); onClose(); }}>
          Close Other Tabs
        </button>
        {onCloseAll ? (
          <button type="button" role="menuitem" className="ide-context-item" onClick={() => { onCloseAll(); onClose(); }}>
            Close All Tabs
          </button>
        ) : null}
        <button type="button" role="menuitem" className="ide-context-item danger" onClick={() => { onCloseTab(menu.path); onClose(); }}>
          Close Tab
        </button>
      </ContextMenuPositioner>
    </>
  );
}

export function LocalShortcutsModal({ onClose }: { onClose: () => void }) {
  return (
    <section className="ide-pane" aria-label="Keyboard Shortcuts">
      <div className="ide-pane-head">
        <strong>Keyboard Shortcuts</strong>
        <button type="button" className="btn ghost small" onClick={onClose} aria-label="Close shortcuts">
          <X size={12} /> Close
        </button>
      </div>
      <div className="stack">
        {LOCAL_SHORTCUTS.map((s) => (
          <div key={s.keys} className="ide-shortcut-row">
            <span>{s.label}</span>
            <kbd className="ide-kbd">{s.keys}</kbd>
          </div>
        ))}
      </div>
    </section>
  );
}

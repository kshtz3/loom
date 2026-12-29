import { Fragment, useEffect, useRef, useState } from "react";
import { Copy, Eraser, Minus, Plus, Send, Square, Terminal as TerminalIcon, X } from "lucide-react";

import { closeLocalPty, spawnLocalPty, writeLocalPty } from "../core/desktop-bridge.ts";
import { pushToast } from "../core/store.ts";
import {
  MAX_TERMINAL_FONT_SIZE,
  MIN_TERMINAL_FONT_SIZE,
  TERMINAL_FONT_SIZE_STORAGE_KEY,
  TERMINAL_PREFS_EVENT,
  TERMINAL_THEMES,
  TERMINAL_THEME_STORAGE_KEY,
  clampTerminalFontSize,
  dispatchOpenLocalFile,
  getTerminalTheme,
  isTerminalThemeId,
  loadTerminalFontSize,
  loadTerminalTheme,
  parseTerminalLineSegments,
  saveTerminalFontSize,
  saveTerminalTheme,
  terminalFontSizeClass,
  type TerminalThemeId,
} from "../workbench/terminal-themes.ts";

interface ShellTab {
  id: string;
  title: string;
  sessionId: string | null;
  output: string;
  cmd: string;
  busy: boolean;
}

const MAX_OUTPUT_CHARS = 24_000;

function createShellTab(index: number): ShellTab {
  return {
    id: `shell-tab-${index}`,
    title: `Shell ${index}`,
    sessionId: null,
    output: "",
    cmd: "",
    busy: false,
  };
}

function renderTerminalOutput(text: string) {
  const lines = text.split("\n");
  return lines.map((line, lineIdx) => {
    const segments = parseTerminalLineSegments(line);
    return (
      <Fragment key={`line-${lineIdx}`}>
        {segments.map((seg, segIdx) =>
          seg.kind === "file-ref" ? (
            <button
              key={`seg-${lineIdx}-${segIdx}`}
              type="button"
              className="btn ghost small"
              aria-label={`Open ${seg.ref.path} at line ${seg.ref.line}`}
              onClick={() => dispatchOpenLocalFile({ path: seg.ref.path, line: seg.ref.line })}
            >
              {seg.ref.raw}
            </button>
          ) : (
            <Fragment key={`seg-${lineIdx}-${segIdx}`}>{seg.text}</Fragment>
          ),
        )}
        {lineIdx < lines.length - 1 ? "\n" : null}
      </Fragment>
    );
  });
}

export function LocalTerminalDrawer({ cwd }: { cwd: string }) {
  const nextTabIndexRef = useRef(2);
  const [tabs, setTabs] = useState<ShellTab[]>(() => [createShellTab(1)]);
  const [activeTabId, setActiveTabId] = useState<string>("shell-tab-1");
  const [themeId, setThemeId] = useState<TerminalThemeId>(() => loadTerminalTheme());
  const [fontSize, setFontSize] = useState<number>(() => loadTerminalFontSize());

  const decodersRef = useRef<Map<string, TextDecoder>>(new Map());
  const tabsRef = useRef<ShellTab[]>(tabs);
  const outputRef = useRef<HTMLPreElement>(null);

  const activeTab = tabs.find((tab) => tab.id === activeTabId) ?? tabs[0];
  const activeTheme = getTerminalTheme(themeId);
  const fontClass = terminalFontSizeClass(fontSize);

  useEffect(() => {
    tabsRef.current = tabs;
  }, [tabs]);

  useEffect(() => {
    return () => {
      for (const tab of tabsRef.current) {
        if (tab.sessionId) {
          void closeLocalPty(tab.sessionId);
        }
      }
      decodersRef.current.clear();
    };
  }, []);

  useEffect(() => {
    const syncFromEvent = (ev: Event) => {
      const detail = (ev as CustomEvent<{ theme?: unknown; fontSize?: unknown }>).detail;
      if (detail?.theme && isTerminalThemeId(detail.theme)) {
        setThemeId(detail.theme);
      } else {
        setThemeId(loadTerminalTheme());
      }
      if (typeof detail?.fontSize === "number") {
        setFontSize(clampTerminalFontSize(detail.fontSize));
      } else {
        setFontSize(loadTerminalFontSize());
      }
    };
    const syncFromStorage = (ev: StorageEvent) => {
      if (ev.key === TERMINAL_THEME_STORAGE_KEY) {
        setThemeId(loadTerminalTheme());
      } else if (ev.key === TERMINAL_FONT_SIZE_STORAGE_KEY) {
        setFontSize(loadTerminalFontSize());
      }
    };
    window.addEventListener(TERMINAL_PREFS_EVENT, syncFromEvent);
    window.addEventListener("storage", syncFromStorage);
    return () => {
      window.removeEventListener(TERMINAL_PREFS_EVENT, syncFromEvent);
      window.removeEventListener("storage", syncFromStorage);
    };
  }, []);

  useEffect(() => {
    const el = outputRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }, [activeTab.id, activeTab.output]);

  const updateTab = (tabId: string, updater: (tab: ShellTab) => ShellTab) => {
    setTabs((prev) => prev.map((tab) => (tab.id === tabId ? updater(tab) : tab)));
  };

  const getDecoder = (tabId: string): TextDecoder => {
    let decoder = decodersRef.current.get(tabId);
    if (!decoder) {
      decoder = new TextDecoder();
      decodersRef.current.set(tabId, decoder);
    }
    return decoder;
  };

  const startTab = async (tabId: string) => {
    updateTab(tabId, (tab) => ({ ...tab, busy: true }));
    try {
      const decoder = getDecoder(tabId);
      const id = await spawnLocalPty(cwd || undefined, 100, 22, (chunk) => {
        const text = decoder.decode(new Uint8Array(chunk.data), { stream: true });
        updateTab(tabId, (tab) => ({
          ...tab,
          output: (tab.output + text).slice(-MAX_OUTPUT_CHARS),
        }));
      });
      updateTab(tabId, (tab) => ({ ...tab, sessionId: id, output: "", busy: false }));
    } catch (err) {
      updateTab(tabId, (tab) => ({ ...tab, busy: false }));
      pushToast(err instanceof Error ? err.message : "Could not start integrated terminal", "bad");
    }
  };

  const stopTab = async (tabId: string) => {
    const target = tabsRef.current.find((tab) => tab.id === tabId);
    if (!target?.sessionId) return;
    await closeLocalPty(target.sessionId).catch(() => {});
    updateTab(tabId, (tab) => ({ ...tab, sessionId: null }));
  };

  const addTab = async () => {
    const newTab = createShellTab(nextTabIndexRef.current++);
    setTabs((prev) => [...prev, newTab]);
    setActiveTabId(newTab.id);
    await startTab(newTab.id);
  };

  const closeTab = async (tabId: string) => {
    const target = tabsRef.current.find((tab) => tab.id === tabId);
    if (target?.sessionId) {
      await closeLocalPty(target.sessionId).catch(() => {});
    }
    decodersRef.current.delete(tabId);

    const remaining = tabsRef.current.filter((tab) => tab.id !== tabId);
    if (remaining.length === 0) {
      const replacement = createShellTab(nextTabIndexRef.current++);
      setTabs([replacement]);
      setActiveTabId(replacement.id);
      return;
    }

    setTabs(remaining);
    if (activeTabId === tabId) {
      const closedIdx = tabsRef.current.findIndex((tab) => tab.id === tabId);
      const nextActive = remaining[Math.min(Math.max(closedIdx, 0), remaining.length - 1)];
      setActiveTabId(nextActive.id);
    }
  };

  const send = async () => {
    if (!activeTab.sessionId || !activeTab.cmd.trim()) return;
    const command = activeTab.cmd;
    const targetId = activeTab.id;
    try {
      await writeLocalPty(activeTab.sessionId, `${command}\r\n`);
      updateTab(targetId, (tab) => ({ ...tab, cmd: "" }));
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to send command to shell", "bad");
    }
  };

  const handleThemeChange = (next: string) => {
    if (!isTerminalThemeId(next)) return;
    setThemeId(next);
    saveTerminalTheme(next);
  };

  const handleFontSizeStep = (delta: number) => {
    const next = saveTerminalFontSize(fontSize + delta);
    setFontSize(next);
  };

  const clearOutput = () => {
    updateTab(activeTab.id, (tab) => ({ ...tab, output: "" }));
  };

  const copyOutput = async () => {
    if (!activeTab.output) {
      pushToast("Terminal output is empty", "info");
      return;
    }
    try {
      await navigator.clipboard.writeText(activeTab.output);
      pushToast("Copied terminal output", "good");
    } catch {
      pushToast("Could not copy terminal output", "bad");
    }
  };

  return (
    <section
      className={`ide-pane term-drawer ${activeTheme.cssClass}`}
      aria-label="Integrated Terminal"
    >
      <div className="ide-pane-head">
        <TerminalIcon size={13} />
        <strong>Integrated Terminal</strong>
        <span className="path">{cwd || "default"}</span>
        <span className="spacer" />
        <label className="row" aria-label="Terminal theme">
          <select
            className="input small"
            aria-label="Select terminal theme"
            value={themeId}
            onChange={(e) => handleThemeChange(e.target.value)}
          >
            {TERMINAL_THEMES.map((preset) => (
              <option key={preset.id} value={preset.id}>
                {preset.label}
              </option>
            ))}
          </select>
        </label>
        <div className="row" role="group" aria-label="Terminal font size">
          <button
            className="btn ghost small"
            type="button"
            aria-label="Decrease terminal font size"
            disabled={fontSize <= MIN_TERMINAL_FONT_SIZE}
            onClick={() => handleFontSizeStep(-1)}
          >
            <Minus size={11} />
          </button>
          <span className="muted" aria-live="polite">
            {fontSize}px
          </span>
          <button
            className="btn ghost small"
            type="button"
            aria-label="Increase terminal font size"
            disabled={fontSize >= MAX_TERMINAL_FONT_SIZE}
            onClick={() => handleFontSizeStep(1)}
          >
            <Plus size={11} />
          </button>
        </div>
        <button
          className="btn ghost small"
          type="button"
          aria-label="Clear terminal output"
          disabled={!activeTab.output}
          onClick={clearOutput}
        >
          <Eraser size={11} /> Clear
        </button>
        <button
          className="btn ghost small"
          type="button"
          aria-label="Copy terminal output"
          disabled={!activeTab.output}
          onClick={() => void copyOutput()}
        >
          <Copy size={11} /> Copy Output
        </button>
        {activeTab.sessionId ? (
          <button className="btn ghost small" type="button" onClick={() => void stopTab(activeTab.id)}>
            <Square size={11} /> Stop Shell
          </button>
        ) : (
          <button
            className="btn small"
            type="button"
            onClick={() => void startTab(activeTab.id)}
            disabled={activeTab.busy}
          >
            <TerminalIcon size={11} /> {activeTab.busy ? "Starting..." : "Start Shell"}
          </button>
        )}
      </div>

      <div className="tabs" role="tablist" aria-label="Terminal shells">
        {tabs.map((tab) => {
          const isActive = tab.id === activeTab.id;
          return (
            <div key={tab.id} className="row">
              <button
                type="button"
                role="tab"
                aria-selected={isActive}
                className={isActive ? "active" : ""}
                onClick={() => setActiveTabId(tab.id)}
              >
                {tab.title}
              </button>
              <button
                type="button"
                className="btn ghost small"
                aria-label={`Close ${tab.title}`}
                onClick={() => void closeTab(tab.id)}
              >
                <X size={11} />
              </button>
            </div>
          );
        })}
        <button
          type="button"
          className="btn ghost small"
          aria-label="New shell tab"
          onClick={() => void addTab()}
        >
          <Plus size={11} />
        </button>
      </div>

      {activeTab.sessionId ? (
        <div className="stack">
          <pre
            ref={outputRef}
            className={`ide-terminal ${activeTheme.cssClass} ${fontClass}`}
            aria-label="Integrated terminal output"
          >
            {activeTab.output ? renderTerminalOutput(activeTab.output) : "Shell ready. Type a command below."}
          </pre>
          <div className="row">
            <input
              id="local-terminal-cmd"
              name="terminal_cmd"
              aria-label="Local terminal command"
              className="grow"
              value={activeTab.cmd}
              onChange={(e) => updateTab(activeTab.id, (tab) => ({ ...tab, cmd: e.target.value }))}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  void send();
                }
              }}
              placeholder="Enter shell command..."
            />
            <button className="btn primary small" type="button" onClick={() => void send()}>
              <Send size={12} /> Run
            </button>
          </div>
        </div>
      ) : (
        <div className="muted pad-sm">
          Theme: {activeTheme.label} ({fontSize}px). Click Start Shell to open an interactive session.
        </div>
      )}
    </section>
  );
}

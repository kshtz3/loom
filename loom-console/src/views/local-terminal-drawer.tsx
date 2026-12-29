import { useEffect, useRef, useState } from "react";
import { Copy, Eraser, Minus, Plus, Send, Square, Terminal as TerminalIcon } from "lucide-react";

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
  getTerminalTheme,
  isTerminalThemeId,
  loadTerminalFontSize,
  loadTerminalTheme,
  saveTerminalFontSize,
  saveTerminalTheme,
  terminalFontSizeClass,
  type TerminalThemeId,
} from "../workbench/terminal-themes.ts";

export function LocalTerminalDrawer({ cwd }: { cwd: string }) {
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [output, setOutput] = useState<string>("");
  const [cmd, setCmd] = useState("");
  const [busy, setBusy] = useState(false);
  const [themeId, setThemeId] = useState<TerminalThemeId>(() => loadTerminalTheme());
  const [fontSize, setFontSize] = useState<number>(() => loadTerminalFontSize());
  const decoderRef = useRef(new TextDecoder());
  const sessionRef = useRef<string | null>(null);
  const outputRef = useRef<HTMLPreElement>(null);

  const activeTheme = getTerminalTheme(themeId);
  const fontClass = terminalFontSizeClass(fontSize);

  useEffect(() => {
    sessionRef.current = sessionId;
  }, [sessionId]);

  useEffect(() => {
    return () => {
      if (sessionRef.current) {
        void closeLocalPty(sessionRef.current);
      }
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
  }, [output]);

  const start = async () => {
    setBusy(true);
    try {
      const id = await spawnLocalPty(cwd || undefined, 100, 22, (chunk) => {
        const text = decoderRef.current.decode(new Uint8Array(chunk.data), { stream: true });
        setOutput((prev) => (prev + text).slice(-24_000));
      });
      setSessionId(id);
      setOutput("");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Could not start integrated terminal", "bad");
    } finally {
      setBusy(false);
    }
  };

  const stop = async () => {
    if (!sessionId) return;
    await closeLocalPty(sessionId).catch(() => {});
    setSessionId(null);
  };

  const send = async () => {
    if (!sessionId || !cmd.trim()) return;
    try {
      await writeLocalPty(sessionId, `${cmd}\r\n`);
      setCmd("");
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
    setOutput("");
  };

  const copyOutput = async () => {
    if (!output) {
      pushToast("Terminal output is empty", "info");
      return;
    }
    try {
      await navigator.clipboard.writeText(output);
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
          disabled={!output}
          onClick={clearOutput}
        >
          <Eraser size={11} /> Clear
        </button>
        <button
          className="btn ghost small"
          type="button"
          aria-label="Copy terminal output"
          disabled={!output}
          onClick={() => void copyOutput()}
        >
          <Copy size={11} /> Copy Output
        </button>
        {sessionId ? (
          <button className="btn ghost small" type="button" onClick={() => void stop()}>
            <Square size={11} /> Stop Shell
          </button>
        ) : (
          <button className="btn small" type="button" onClick={() => void start()} disabled={busy}>
            <TerminalIcon size={11} /> {busy ? "Starting..." : "Start Shell"}
          </button>
        )}
      </div>
      {sessionId ? (
        <div className="stack">
          <pre
            ref={outputRef}
            className={`ide-terminal ${activeTheme.cssClass} ${fontClass}`}
            aria-label="Integrated terminal output"
          >
            {output || "Shell ready. Type a command below."}
          </pre>
          <div className="row">
            <input
              id="local-terminal-cmd"
              name="terminal_cmd"
              aria-label="Local terminal command"
              className="grow"
              value={cmd}
              onChange={(e) => setCmd(e.target.value)}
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

import { useEffect, useRef, useState } from "react";
import { FitAddon } from "@xterm/addon-fit";
import { Terminal as XTerm } from "@xterm/xterm";
import "@xterm/xterm/css/xterm.css";
import { ShieldAlert, Terminal as TerminalIcon } from "lucide-react";
import {
  closeLocalPty,
  isDesktopApp,
  launchAdminTerminal,
  resizeLocalPty,
  spawnLocalPty,
  writeLocalPty,
} from "../core/desktop-bridge.ts";
import { pushToast } from "../core/store.ts";
import { Badge, Card } from "./shared.tsx";

export function PtyTerminalPane({ cwd }: { cwd?: string }) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [confirmAdmin, setConfirmAdmin] = useState(false);
  const [busy, setBusy] = useState(false);
  const desktop = isDesktopApp();

  useEffect(() => {
    if (!desktop || !hostRef.current) return;
    const term = new XTerm({ convertEol: true, cursorBlink: true, fontSize: 13 });
    const fit = new FitAddon();
    term.loadAddon(fit);
    term.open(hostRef.current);
    fit.fit();

    let activeId: string | null = null;
    void spawnLocalPty(cwd, term.cols, term.rows)
      .then((id) => {
        activeId = id;
        setSessionId(id);
      })
      .catch((err) => {
        term.writeln(`PTY unavailable: ${err instanceof Error ? err.message : String(err)}`);
      });

    const dataSub = term.onData((chunk) => {
      if (activeId) void writeLocalPty(activeId, chunk);
    });
    const resizeSub = term.onResize(({ cols, rows }) => {
      if (activeId) void resizeLocalPty(activeId, cols, rows);
    });

    return () => {
      dataSub.dispose();
      resizeSub.dispose();
      if (activeId) void closeLocalPty(activeId);
      term.dispose();
    };
  }, [cwd, desktop]);

  const openElevated = async () => {
    setBusy(true);
    try {
      const res = await launchAdminTerminal(cwd, true);
      pushToast(`Launched elevated terminal (${res.method})`, "good");
      setConfirmAdmin(false);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Elevation cancelled", "bad");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card
      title="Local Desktop PTY Terminal"
      sub={desktop ? `Connected (${sessionId || "initializing"})` : "Browser mode: launch Loom Desktop for native PTY & Admin elevation"}
      actions={
        <div className="row">
          <Badge tone={desktop ? "good" : "muted"}>{desktop ? "Tauri PTY" : "Web Fallback"}</Badge>
          {desktop && !confirmAdmin ? (
            <button type="button" className="btn small danger-outline" onClick={() => setConfirmAdmin(true)}>
              <ShieldAlert size={13} /> Admin Terminal
            </button>
          ) : null}
        </div>
      }
    >
      {confirmAdmin ? (
        <div className="row">
          <span className="muted small">Confirm OS-native administrator elevation (UAC / pkexec / osascript):</span>
          <button type="button" className="btn small danger" disabled={busy} onClick={() => void openElevated()}>
            {busy ? "Elevating..." : "Confirm Elevate"}
          </button>
          <button type="button" className="btn small" onClick={() => setConfirmAdmin(false)}>Cancel</button>
        </div>
      ) : null}
      {desktop ? (
        <div ref={hostRef} className="pty-host" />
      ) : (
        <div className="meta">
          <TerminalIcon size={14} /> Run <code>loom-desktop</code> to attach an interactive OS shell with optional admin elevation.
        </div>
      )}
    </Card>
  );
}

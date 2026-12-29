import { useEffect, useRef, useState } from "react";
import { FitAddon } from "@xterm/addon-fit";
import { Terminal as XTerm } from "@xterm/xterm";
import "@xterm/xterm/css/xterm.css";
import { Plus, ShieldAlert, Terminal as TerminalIcon, X } from "lucide-react";
import { api } from "../core/api-client.ts";
import {
  closeLocalPty,
  isDesktopApp,
  launchAdminTerminal,
  resizeLocalPty,
  spawnLocalPty,
  writeLocalPty,
  type PtyChunk,
} from "../core/desktop-bridge.ts";
import { pushToast } from "../core/store.ts";
import {
  addPtyTab,
  removePtyTab,
  setActivePtyTab,
  useWorkbenchStore,
} from "../core/workbench-store.ts";
import { Badge, Card, Modal } from "./shared.tsx";

function PtyInstance({
  tabId,
  cwd,
  active,
  desktop,
}: {
  tabId: string;
  cwd?: string;
  active: boolean;
  desktop: boolean;
}) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [statusNote, setStatusNote] = useState<string>("initializing");

  useEffect(() => {
    if (!desktop || !hostRef.current) return;
    let disposed = false;
    let activeId: string | null = null;
    let term: XTerm | null = null;
    let fit: FitAddon | null = null;
    let dataSub: { dispose: () => void } | null = null;
    let resizeSub: { dispose: () => void } | null = null;

    try {
      term = new XTerm({ convertEol: true, cursorBlink: true, fontSize: 13 });
      fit = new FitAddon();
      term.loadAddon(fit);
      term.open(hostRef.current);
      fit.fit();
    } catch (err) {
      setStatusNote(err instanceof Error ? err.message : "terminal unavailable");
      return;
    }

    const onChunk = (chunk: PtyChunk) => {
      if (disposed || !term) return;
      const bytes = new Uint8Array(chunk.data);
      term.write(bytes);
    };

    void spawnLocalPty(cwd, term.cols, term.rows, onChunk)
      .then((id) => {
        if (disposed) {
          void closeLocalPty(id);
          return;
        }
        activeId = id;
        setSessionId(id);
        setStatusNote(id);
      })
      .catch((err) => {
        const msg = err instanceof Error ? err.message : String(err);
        setStatusNote("unavailable");
        term?.writeln(`Terminal unavailable: ${msg}`);
      });

    dataSub = term.onData((chunk) => {
      if (activeId) void writeLocalPty(activeId, chunk);
    });
    resizeSub = term.onResize(({ cols, rows }) => {
      if (activeId) void resizeLocalPty(activeId, cols, rows);
    });

    return () => {
      disposed = true;
      dataSub?.dispose();
      resizeSub?.dispose();
      if (activeId) void closeLocalPty(activeId);
      term?.dispose();
    };
  }, [cwd, desktop, tabId]);

  return (
    <div
      className={`pty-tab-pane ${active ? "" : "wb-pane-hidden"}`}
      data-pty-tab={tabId}
      data-pty-session={sessionId || statusNote}
      aria-hidden={!active}
    >
      <div ref={hostRef} className="pty-host" />
    </div>
  );
}

async function auditDesktopElevation(
  action:
    | "desktop.terminal.elevated_requested"
    | "desktop.terminal.elevated"
    | "desktop.terminal.elevated_denied",
  cwd: string | undefined,
  details: Record<string, unknown>,
): Promise<void> {
  try {
    await api.post("/api/audit/desktop-event", {
      action,
      path: cwd || "",
      details,
    });
  } catch {
    // Audit endpoint errors should not crash the terminal UI.
  }
}

export function PtyTerminalPane({ cwd }: { cwd?: string }) {
  const { ptyTabIds, activePtyTabId, localWorkspaceRoot } = useWorkbenchStore();
  const [confirmAdmin, setConfirmAdmin] = useState(false);
  const [busy, setBusy] = useState(false);
  const desktop = isDesktopApp();
  const resolvedCwd =
    desktop && (!cwd || cwd.startsWith("/projects/"))
      ? localWorkspaceRoot || undefined
      : cwd;

  const requestElevate = () => {
    setConfirmAdmin(true);
    void auditDesktopElevation("desktop.terminal.elevated_requested", resolvedCwd, {
      source: "loom_console",
    });
  };

  const cancelElevate = () => {
    setConfirmAdmin(false);
    void auditDesktopElevation("desktop.terminal.elevated_denied", resolvedCwd, {
      reason: "operator_cancelled",
    });
  };

  const openElevated = async () => {
    setBusy(true);
    try {
      const res = await launchAdminTerminal(resolvedCwd, true);
      await auditDesktopElevation("desktop.terminal.elevated", resolvedCwd, {
        os: res.os,
        method: res.method,
        launched: res.launched,
      });
      pushToast(`Launched elevated terminal (${res.method})`, "good");
      setConfirmAdmin(false);
    } catch (err) {
      await auditDesktopElevation("desktop.terminal.elevated_denied", cwd, {
        reason: err instanceof Error ? err.message : "elevation_failed",
      });
      pushToast(err instanceof Error ? err.message : "Elevation cancelled", "bad");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card
      title="Integrated Terminal"
      sub={
        desktop
          ? `Loom Desktop connected (${ptyTabIds.length} persistent tab${ptyTabIds.length === 1 ? "" : "s"})`
          : "Browser mode: launch Loom Desktop for desktop shell & Admin elevation"
      }
      actions={
        <div className="row gap-sm">
          <Badge tone={desktop ? "good" : "muted"}>{desktop ? "Desktop shell" : "Web Fallback"}</Badge>
          {desktop ? (
            <>
              <button
                type="button"
                className="btn small ghost"
                onClick={() => addPtyTab()}
                aria-label="New terminal tab"
              >
                <Plus size={13} /> Tab
              </button>
              <button
                type="button"
                className="btn small danger-outline"
                onClick={requestElevate}
              >
                <ShieldAlert size={13} /> Admin Terminal
              </button>
            </>
          ) : null}
        </div>
      }
    >
      {desktop ? (
        <div className="stack gap-sm">
          <div className="pty-tab-strip" role="tablist" aria-label="Terminal sessions">
            {ptyTabIds.map((id, idx) => (
              <div
                key={id}
                className={`pty-tab-chip ${id === activePtyTabId ? "active" : ""}`}
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={id === activePtyTabId}
                  className="pty-tab-btn"
                  onClick={() => setActivePtyTab(id)}
                >
                  <TerminalIcon size={12} aria-hidden="true" />
                  <span>Shell {idx + 1}</span>
                </button>
                {ptyTabIds.length > 1 ? (
                  <button
                    type="button"
                    className="pty-tab-close"
                    aria-label={`Close Shell ${idx + 1}`}
                    onClick={() => removePtyTab(id)}
                  >
                    <X size={11} />
                  </button>
                ) : null}
              </div>
            ))}
          </div>
          {ptyTabIds.map((id) => (
            <PtyInstance
              key={id}
              tabId={id}
              cwd={resolvedCwd}
              active={id === activePtyTabId}
              desktop={desktop}
            />
          ))}
        </div>
      ) : (
        <div className="meta">
          <TerminalIcon size={14} /> Run <code>Loom Desktop</code> to attach persistent OS shells with human-only admin elevation.
        </div>
      )}

      {confirmAdmin ? (
        <Modal title="Confirm Administrator Terminal Elevation" onClose={cancelElevate}>
          <div className="form">
            <p className="muted">
              AIDE requires explicit human confirmation before launching an OS-native elevated shell
              (UAC / osascript / pkexec). This action is recorded in the immutable audit log.
            </p>
            <div className="item">
              <div className="grow">
                <div className="title">Target directory</div>
                <div className="meta mono">{cwd || "(default workspace)"}</div>
              </div>
              <Badge tone="warn">Human Only</Badge>
            </div>
            <div className="row end">
              <button type="button" className="btn ghost" onClick={cancelElevate}>
                Cancel
              </button>
              <button
                type="button"
                className="btn danger"
                disabled={busy}
                onClick={() => void openElevated()}
              >
                {busy ? "Elevating..." : "Confirm Elevate"}
              </button>
            </div>
          </div>
        </Modal>
      ) : null}
    </Card>
  );
}

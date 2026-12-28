import { useEffect, useRef, useState } from "react";
import { Send, Square, Terminal as TerminalIcon } from "lucide-react";

import { closeLocalPty, spawnLocalPty, writeLocalPty } from "../core/desktop-bridge.ts";
import { pushToast } from "../core/store.ts";

export function LocalTerminalDrawer({ cwd }: { cwd: string }) {
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [output, setOutput] = useState<string>("");
  const [cmd, setCmd] = useState("");
  const [busy, setBusy] = useState(false);
  const decoderRef = useRef(new TextDecoder());
  const sessionRef = useRef<string | null>(null);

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

  const start = async () => {
    setBusy(true);
    try {
      const id = await spawnLocalPty(cwd || undefined, 100, 22, (chunk) => {
        const text = decoderRef.current.decode(new Uint8Array(chunk.data), { stream: true });
        setOutput((prev) => (prev + text).slice(-16_000));
      });
      setSessionId(id);
      setOutput("");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Could not start local terminal", "bad");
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
      pushToast(err instanceof Error ? err.message : "Failed to write to terminal", "bad");
    }
  };

  return (
    <section className="ide-pane" aria-label="Local Offline Terminal">
      <div className="ide-pane-head">
        <TerminalIcon size={13} />
        <strong>Local Shell</strong>
        <span className="path">{cwd || "default"}</span>
        <span className="spacer" />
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
          <pre className="ide-terminal" aria-label="Local terminal output">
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
      ) : null}
    </section>
  );
}

import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Globe,
  ListChecks,
  Maximize2,
  Minimize2,
  Plus,
  Radio,
  RefreshCw,
  ScrollText,
  Terminal,
  X,
} from "lucide-react";
import { api } from "../core/api-client.ts";
import { relTime, shortId } from "../core/format.ts";
import { pushToast, useConsoleStore } from "../core/store.ts";
import {
  addPtyTab,
  setBottomTab,
  setWorkbenchState,
  toggleBottomPanel,
  useWorkbenchStore,
  type BottomDrawerTab,
} from "../core/workbench-store.ts";
import { navigate } from "../routes.ts";
import { PtyTerminalPane } from "../ui/pty-terminal-pane.tsx";
import { Badge, EmptyState } from "../ui/shared.tsx";

interface LedgerEntry {
  entry_id: string;
  status: string;
  combined_sha256?: string;
  file_paths?: string[];
  verified_at?: string | null;
  note?: string;
}

interface LedgerResponse {
  project_id?: string;
  ledger_path?: string;
  entries?: LedgerEntry[];
  verified_count?: number;
  stale_count?: number;
  total?: number;
}

interface RunSummary {
  id: string;
  kind?: string;
  status: string;
  result_text?: string;
  error?: string | null;
  created_at?: string;
}

interface RunLogEntry {
  id?: string | number;
  stream?: string;
  line?: string;
  text?: string;
}

const DRAWER_TABS: { id: BottomDrawerTab; label: string; icon: React.ReactNode }[] = [
  { id: "problems", label: "Problems", icon: <AlertTriangle size={12} /> },
  { id: "logs", label: "Output", icon: <Radio size={12} /> },
  { id: "sandbox", label: "Sandbox Logs", icon: <ScrollText size={12} /> },
  { id: "ledger", label: "Proof Ledger", icon: <ListChecks size={12} /> },
  { id: "pty", label: "Terminal", icon: <Terminal size={12} /> },
  { id: "activity", label: "Live Events", icon: <Radio size={12} /> },
];

export function BottomDrawer() {
  const { projectId, projects, liveEvents, streamTopics, health, token, desktopSessionActive } = useConsoleStore();
  const { bottomOpen, bottomTab, bottomTall, localWorkspaceRoot } = useWorkbenchStore();
  const activeProject = projects.find((p) => p.id === projectId);
  const authed = Boolean(token) || desktopSessionActive;

  const [ledger, setLedger] = useState<LedgerResponse | null>(null);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [selectedRunId, setSelectedRunId] = useState("");
  const [runLogs, setRunLogs] = useState<RunLogEntry[]>([]);
  const [entryIdInput, setEntryIdInput] = useState("");
  const [filePathsInput, setFilePathsInput] = useState("");
  const [busyVerify, setBusyVerify] = useState(false);

  const loadLedger = useCallback(async () => {
    if (!projectId || !authed) return;
    try {
      const res = await api.get<LedgerResponse>(
        `/api/projects/${encodeURIComponent(projectId)}/ledger`,
      );
      setLedger(res);
    } catch {
      setLedger(null);
    }
  }, [projectId, authed]);

  const loadRuns = useCallback(async () => {
    if (!authed) return;
    const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}&limit=15` : "?limit=15";
    try {
      const res = await api.get<RunSummary[]>(`/api/runs${qs}`);
      const list = Array.isArray(res) ? res : [];
      setRuns(list);
      setSelectedRunId((prev) => (prev && list.some((r) => r.id === prev) ? prev : list[0]?.id || ""));
    } catch {
      setRuns([]);
    }
  }, [projectId, authed]);

  useEffect(() => {
    if (!bottomOpen) return;
    if (bottomTab === "ledger" || bottomTab === "problems") void loadLedger();
    if (bottomTab === "sandbox" || bottomTab === "problems") void loadRuns();
  }, [bottomOpen, bottomTab, loadLedger, loadRuns]);

  useEffect(() => {
    if (!bottomOpen || bottomTab !== "sandbox" || !selectedRunId || !authed) return;
    void api
      .get<RunLogEntry[]>(`/api/runs/${encodeURIComponent(selectedRunId)}/logs`)
      .then((rows) => setRunLogs(Array.isArray(rows) ? rows : []))
      .catch(() => setRunLogs([]));
  }, [bottomOpen, bottomTab, selectedRunId, authed]);

  const verifyProof = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanId = entryIdInput.trim();
    const filePaths = filePathsInput.split(",").map((p) => p.trim()).filter(Boolean);
    if (!projectId || !cleanId || filePaths.length === 0) return;
    setBusyVerify(true);
    try {
      await api.post(`/api/projects/${encodeURIComponent(projectId)}/ledger/verify`, {
        entry_id: cleanId,
        file_paths: filePaths,
      });
      setEntryIdInput("");
      setFilePathsInput("");
      await loadLedger();
      pushToast(`Verified proof entry ${cleanId}`, "good");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Verification failed", "bad");
    } finally {
      setBusyVerify(false);
    }
  };

  if (!bottomOpen) return null;

  const entries = Array.isArray(ledger?.entries) ? ledger.entries : [];
  const staleEntries = entries.filter((e) => e.status === "stale");
  const failedRuns = runs.filter((r) => r.status === "failed" || r.status === "error");
  const sonarStatus = String(health?.sonar ?? health?.quality_gate ?? "unknown");
  const terminalCwd = localWorkspaceRoot || activeProject?.root_path;

  return (
    <section
      className={`wb-bottom-drawer glass ${bottomTall ? "tall" : ""}`}
      aria-label="Workbench Bottom Drawer"
    >
      <div className="wb-drawer-bar">
        <div className="wb-drawer-tabs" role="tablist" aria-label="Bottom drawer tabs">
          {DRAWER_TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={bottomTab === t.id}
              className={`wb-drawer-tab ${bottomTab === t.id ? "active" : ""}`}
              onClick={() => setBottomTab(t.id, true)}
            >
              {t.icon}
              <span>{t.label}</span>
              {t.id === "problems" && staleEntries.length + failedRuns.length > 0 ? (
                <Badge tone="warn">{staleEntries.length + failedRuns.length}</Badge>
              ) : null}
            </button>
          ))}
        </div>
        <div className="wb-drawer-actions">
          <button
            type="button"
            className="wb-tiny-btn"
            aria-label="New Terminal"
            title="New Terminal"
            onClick={() => {
              addPtyTab();
              setBottomTab("pty", true);
            }}
          >
            <Plus size={13} aria-hidden="true" />
          </button>
          <button
            type="button"
            className="wb-tiny-btn"
            aria-label="Browser"
            title="Integrated Browser Preview"
            onClick={() => navigate("/browser")}
          >
            <Globe size={12} aria-hidden="true" />
          </button>
          <button
            type="button"
            className="wb-tiny-btn"
            aria-label={bottomTall ? "Restore bottom drawer" : "Maximize bottom drawer"}
            title={bottomTall ? "Restore panel size" : "Maximize panel"}
            onClick={() => setWorkbenchState({ bottomTall: !bottomTall })}
          >
            {bottomTall ? <Minimize2 size={12} /> : <Maximize2 size={12} />}
          </button>
          <button
            type="button"
            className="wb-tiny-btn"
            aria-label="Collapse bottom drawer"
            title="Close Panel (Ctrl+J)"
            onClick={toggleBottomPanel}
          >
            <X size={13} />
          </button>
        </div>
      </div>

      <div className="wb-drawer-body">
        {bottomTab === "pty" ? <PtyTerminalPane cwd={terminalCwd} /> : null}

        {bottomTab === "sandbox" ? (
          <div className="stack gap-sm">
            <div className="row gap-sm">
              <div className="wb-run-chips">
                {runs.slice(0, 6).map((r) => (
                  <button
                    key={r.id}
                    type="button"
                    className={`wb-chip ${r.id === selectedRunId ? "active" : ""}`}
                    onClick={() => setSelectedRunId(r.id)}
                  >
                    {r.kind || "run"} {shortId(r.id)} ({r.status})
                  </button>
                ))}
              </div>
              <span className="spacer" />
              <button type="button" className="btn ghost small" onClick={() => void loadRuns()}>
                <RefreshCw size={12} /> Refresh
              </button>
            </div>
            {runLogs.length === 0 ? (
              <EmptyState title="No sandbox logs" how="Select a run or trigger an autonomous task." />
            ) : (
              <pre className="log wb-log-compact">
                {runLogs.slice(-80).map((entry, idx) => (
                  <div key={entry.id ?? idx} className={entry.stream === "stderr" ? "l-error" : "l-text"}>
                    {entry.line || entry.text || ""}
                  </div>
                ))}
              </pre>
            )}
          </div>
        ) : null}

        {bottomTab === "logs" ? (
          streamTopics.logs.length === 0 ? (
            <EmptyState title="No output logs yet" how="Live log frames from /api/v1/events appear here." />
          ) : (
            <div className="feed">
              {streamTopics.logs.map((ev) => (
                <div key={ev.id} className="feed-item">
                  <span className="feed-time">{relTime(ev.ts)}</span>
                  <span className="feed-kind">{ev.kind}</span>
                  <span className="feed-text">{ev.summary}</span>
                </div>
              ))}
            </div>
          )
        ) : null}

        {bottomTab === "problems" ? (
          <div className="stack gap-sm">
            <div className="row">
              <Badge tone={staleEntries.length > 0 ? "warn" : "good"}>{staleEntries.length} stale proof(s)</Badge>
              <Badge tone={failedRuns.length > 0 ? "bad" : "good"}>{failedRuns.length} failed run(s)</Badge>
              <Badge tone="info">Sonar: {sonarStatus}</Badge>
            </div>
            {staleEntries.length === 0 && failedRuns.length === 0 ? (
              <EmptyState title="Zero open problems" how="No stale proofs or failed runs detected." />
            ) : (
              <div className="list">
                {staleEntries.map((item) => (
                  <div key={item.entry_id} className="item">
                    <div className="grow">
                      <div className="title">Stale proof: {item.entry_id}</div>
                      <div className="meta mono">{(item.file_paths || []).join(", ")}</div>
                    </div>
                    <Badge tone="warn">stale</Badge>
                  </div>
                ))}
                {failedRuns.map((run) => (
                  <div key={run.id} className="item">
                    <div className="grow">
                      <div className="title">Run failed: {shortId(run.id)}</div>
                      <div className="meta">{run.error || run.result_text || "No error text"}</div>
                    </div>
                    <Badge tone="bad">{run.status}</Badge>
                  </div>
                ))}
              </div>
            )}
          </div>
        ) : null}

        {bottomTab === "ledger" ? (
          <div className="stack gap-sm">
            <div className="row">
              <span className="mono small">{ledger?.ledger_path || "verify/ledger.tsv"}</span>
              <Badge tone="good">{ledger?.verified_count ?? 0} verified</Badge>
              <Badge tone={(ledger?.stale_count ?? 0) > 0 ? "warn" : "muted"}>
                {ledger?.stale_count ?? 0} stale
              </Badge>
              <Badge tone="info">Sonar: {sonarStatus}</Badge>
              <span className="spacer" />
              <button type="button" className="btn ghost small" onClick={() => void loadLedger()}>
                <RefreshCw size={12} /> Refresh
              </button>
            </div>
            {projectId ? (
              <form className="row gap-sm" onSubmit={verifyProof}>
                <input
                  type="text"
                  value={entryIdInput}
                  onChange={(e) => setEntryIdInput(e.target.value)}
                  placeholder="entry_id (e.g. wave4-shell)"
                  aria-label="Proof entry id"
                />
                <input
                  type="text"
                  className="grow"
                  value={filePathsInput}
                  onChange={(e) => setFilePathsInput(e.target.value)}
                  placeholder="comma-separated file paths"
                  aria-label="Proof file paths"
                />
                <button type="submit" className="btn small primary" disabled={busyVerify}>
                  {busyVerify ? "Hashing..." : "Verify Proof"}
                </button>
              </form>
            ) : null}
            {entries.length === 0 ? (
              <EmptyState title="Ledger empty" how="Verify file hashes above to populate verify/ledger.tsv." />
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr><th>Entry</th><th>Status</th><th>Files</th><th>SHA-256</th><th>Verified</th></tr>
                  </thead>
                  <tbody>
                    {entries.map((item) => (
                      <tr key={item.entry_id}>
                        <td className="mono">{item.entry_id}</td>
                        <td><Badge tone={item.status === "verified" ? "good" : "warn"}>{item.status}</Badge></td>
                        <td className="mono small">{(item.file_paths || []).join(", ")}</td>
                        <td className="mono small">{shortId(item.combined_sha256)}</td>
                        <td className="small muted">{relTime(item.verified_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        ) : null}

        {bottomTab === "activity" ? (
          liveEvents.length === 0 ? (
            <EmptyState title="Awaiting live events" how="Multiplexed /api/v1/events frames appear in real time." />
          ) : (
            <div className="feed">
              {liveEvents.slice(0, 40).map((ev) => (
                <div key={ev.id} className="feed-item">
                  <span className="feed-time">{relTime(ev.ts)}</span>
                  <span className="feed-kind">{ev.topic || ev.kind}</span>
                  <span className="feed-text">{ev.summary}</span>
                </div>
              ))}
            </div>
          )
        ) : null}
      </div>
    </section>
  );
}

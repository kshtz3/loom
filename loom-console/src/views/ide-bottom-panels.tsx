import { useCallback, useEffect, useState } from "react";
import { RefreshCw, Search, Play } from "lucide-react";

import { api } from "../core/api-client.ts";

export interface QualityFinding {
  file: string;
  line: number;
  severity: string;
  rule: string;
  message: string;
  tool: string;
}

export interface QualityFindingsSummary {
  total: number;
  by_severity?: Record<string, number>;
  files?: Array<{ file: string; total: number; findings: QualityFinding[] }>;
}

interface TestRunRecord {
  id?: string;
  framework?: string;
  target?: string;
  status?: string;
  passed?: boolean;
  exit_code?: number;
  summary?: string;
  stdout?: string;
  recorded_at?: string;
}

interface DiscoverResponse {
  files?: string[];
  tests?: string[];
  count?: number;
}

export function formatQualityFindings(summary: QualityFindingsSummary | null): string {
  if (!summary || !summary.total) {
    return "0 lint/type/Sonar findings recorded for this project.";
  }
  const counts = summary.by_severity || {};
  const header = `${summary.total} finding(s) | blocker:${counts.blocker || 0} critical:${counts.critical || 0} major:${counts.major || 0} minor:${counts.minor || 0}`;
  const lines = (summary.files || []).flatMap((f) =>
    (f.findings || []).map((item) =>
      `[${item.severity}] ${item.tool} ${item.file}:${item.line} ${item.rule} ${item.message}`.trim(),
    ),
  );
  return [header, ...lines.slice(0, 40)].join("\n");
}

export function IdeProblemsPanel({
  projectId,
  initialSummary,
  onUpdated,
}: {
  projectId: string;
  initialSummary: QualityFindingsSummary | null;
  onUpdated?: (next: QualityFindingsSummary | null) => void;
}) {
  const [summary, setSummary] = useState<QualityFindingsSummary | null>(initialSummary);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setSummary(initialSummary);
  }, [initialSummary]);

  const refresh = useCallback(async () => {
    setBusy(true);
    try {
      const next = await api.get<QualityFindingsSummary>(
        `/api/projects/${encodeURIComponent(projectId)}/quality/findings`,
      );
      setSummary(next);
      onUpdated?.(next);
    } catch {
      // Preserve last known state on transient failure.
    } finally {
      setBusy(false);
    }
  }, [onUpdated, projectId]);

  return (
    <div className="ide-terminal">
      <div className="row wrap">
        <button className="btn ghost small" type="button" onClick={() => void refresh()} disabled={busy}>
          <RefreshCw size={12} /> {busy ? "Refreshing..." : "Refresh Findings"}
        </button>
      </div>
      <pre>{formatQualityFindings(summary)}</pre>
    </div>
  );
}

export function IdeTestsPanel({ projectId }: { projectId: string }) {
  const [results, setResults] = useState<TestRunRecord[]>([]);
  const [discovered, setDiscovered] = useState<string[]>([]);
  const [containerId, setContainerId] = useState("");
  const [target, setTarget] = useState(".");
  const [framework, setFramework] = useState<"pytest" | "vitest">("pytest");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  const loadResults = useCallback(async () => {
    try {
      const rows = await api.get<TestRunRecord[]>(
        `/api/projects/${encodeURIComponent(projectId)}/tests/results?limit=10`,
      );
      setResults(Array.isArray(rows) ? rows : []);
    } catch {
      setResults([]);
    }
  }, [projectId]);

  useEffect(() => {
    void loadResults();
  }, [loadResults]);

  async function discover() {
    setBusy(true);
    setMessage("");
    try {
      const res = await api.post<DiscoverResponse>(
        `/api/projects/${encodeURIComponent(projectId)}/tests/discover`,
        { path: target || "." },
      );
      const list = Array.isArray(res?.files) ? res.files : Array.isArray(res?.tests) ? res.tests : [];
      setDiscovered(list);
      setMessage(`Discovered ${list.length} test file(s).`);
    } catch (err) {
      setMessage(`Discover failed: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusy(false);
    }
  }

  async function runSuite() {
    if (!containerId.trim()) {
      setMessage("Enter a project container ID to execute tests.");
      return;
    }
    setBusy(true);
    setMessage("");
    try {
      const res = await api.post<TestRunRecord>(
        `/api/projects/${encodeURIComponent(projectId)}/tests/run`,
        { container_id: containerId.trim(), framework, target: target.trim() || "." },
      );
      setMessage(`Run finished (${res?.status || (res?.passed ? "passed" : "recorded")}).`);
      await loadResults();
    } catch (err) {
      setMessage(`Test run failed: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="ide-terminal">
      <div className="row wrap">
        <button className="btn ghost small" type="button" onClick={() => void discover()} disabled={busy}>
          <Search size={12} /> Discover Tests
        </button>
        <input
          aria-label="Test container ID"
          placeholder="Container ID"
          value={containerId}
          onChange={(e) => setContainerId(e.target.value)}
        />
        <input
          aria-label="Test target path"
          placeholder="Target (.)"
          value={target}
          onChange={(e) => setTarget(e.target.value)}
        />
        <button
          className="btn ghost small"
          type="button"
          onClick={() => setFramework((prev) => (prev === "pytest" ? "vitest" : "pytest"))}
        >
          {framework}
        </button>
        <button className="btn primary small" type="button" onClick={() => void runSuite()} disabled={busy}>
          <Play size={12} /> Run Tests
        </button>
        <button className="btn ghost small" type="button" onClick={() => void loadResults()} disabled={busy}>
          <RefreshCw size={12} /> Refresh
        </button>
      </div>
      {message ? <div className="muted">{message}</div> : null}
      {discovered.length > 0 ? (
        <pre>{`Discovered (${discovered.length}):\n${discovered.slice(0, 20).join("\n")}`}</pre>
      ) : null}
      {results.length === 0 ? (
        <div className="muted">No recorded test runs yet for this project.</div>
      ) : (
        <pre>
          {results
            .slice(0, 10)
            .map((r) => {
              const label = r.status || (r.passed ? "passed" : r.exit_code === 0 ? "passed" : "failed");
              return `[${label}] ${r.framework || "test"} ${r.target || "."} ${r.summary || ""}`.trim();
            })
            .join("\n")}
        </pre>
      )}
    </div>
  );
}

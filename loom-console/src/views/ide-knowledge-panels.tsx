import { useCallback, useEffect, useState } from "react";
import { BookOpen, CheckCircle2, RefreshCw, Search, ShieldCheck } from "lucide-react";
import { api } from "../core/api-client.ts";
import { relTime, shortId } from "../core/format.ts";
import { pushToast } from "../core/store.ts";
import { Badge, EmptyState, LoadingState } from "../ui/shared.tsx";

interface WikiOverview {
  project_id?: string;
  cache_key?: string;
  cache_hit?: boolean;
  total_pages?: number;
  total_records?: number;
  layers?: {
    raw_sources?: { workspace_count?: number; db_count?: number; items?: { title?: string; path?: string; id?: string }[] };
    compiled_wiki?: { workspace_count?: number; db_count?: number; page_count?: number; pages?: { title?: string; path?: string; id?: string }[] };
    schema?: { version?: string; cache_prefix?: string; ttl_seconds?: number; index?: { title?: string; ref?: string }[] };
  };
}

interface WikiQueryResult {
  question?: string;
  answer?: string;
  cache_hit?: boolean;
  sources?: { title?: string; path?: string; layer?: string; score?: number; snippet?: string }[];
}

interface WikiAuditResult {
  healthy?: boolean;
  broken_refs?: { source?: string; kind?: string; target?: string }[];
  stale_claims?: { source?: string; reason?: string }[];
  contradictions?: { topic?: string; reason?: string }[];
}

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

export function IdeWikiPanel({ projectId }: { projectId: string }) {
  const [overview, setOverview] = useState<WikiOverview | null>(null);
  const [question, setQuestion] = useState("");
  const [queryRes, setQueryRes] = useState<WikiQueryResult | null>(null);
  const [auditRes, setAuditRes] = useState<WikiAuditResult | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  const loadOverview = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.get<WikiOverview>(`/api/projects/${encodeURIComponent(projectId)}/wiki`);
      setOverview(res);
    } catch {
      setOverview(null);
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  const runQuery = async (e: React.FormEvent) => {
    e.preventDefault();
    const q = question.trim();
    if (!q) return;
    setBusy(true);
    try {
      const res = await api.post<WikiQueryResult>(`/api/projects/${encodeURIComponent(projectId)}/wiki/query`, {
        question: q,
      });
      setQueryRes(res);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Wiki query failed", "bad");
    } finally {
      setBusy(false);
    }
  };

  const runAudit = async () => {
    setBusy(true);
    try {
      const res = await api.post<WikiAuditResult>(`/api/projects/${encodeURIComponent(projectId)}/wiki/audit`, {});
      setAuditRes(res);
      pushToast(res?.healthy ? "Wiki audit passed" : "Wiki audit found issues", res?.healthy ? "good" : "info");
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Wiki audit failed", "bad");
    } finally {
      setBusy(false);
    }
  };

  if (loading) return <LoadingState label="Loading 3-Layer Wiki..." />;

  const rawCount =
    (overview?.layers?.raw_sources?.workspace_count ?? 0) + (overview?.layers?.raw_sources?.db_count ?? 0);
  const compiledCount = overview?.layers?.compiled_wiki?.page_count ?? 0;
  const schemaCount = overview?.layers?.schema?.index?.length ?? 0;

  return (
    <div className="ide-tree stack gap-sm" aria-label="3-Layer Wiki and Redis Cache">
      <div className="row gap-sm">
        <BookOpen size={14} />
        <strong>3-Layer Wiki &amp; Valkey Cache</strong>
        <Badge tone={overview?.cache_hit ? "good" : "info"}>
          {overview?.cache_hit ? "Cache Hit" : "Live Scan"}
        </Badge>
        <span className="spacer" />
        <button type="button" className="btn small" disabled={busy} onClick={() => void runAudit()}>
          <ShieldCheck size={13} /> Audit Wiki
        </button>
        <button type="button" className="btn ghost small" onClick={() => void loadOverview()}>
          <RefreshCw size={13} />
        </button>
      </div>

      <div className="row gap-sm">
        <Badge tone="muted">L1 Raw: {rawCount}</Badge>
        <Badge tone="violet">L2 Compiled: {compiledCount}</Badge>
        <Badge tone="info">L3 Schema Index: {schemaCount}</Badge>
        {overview?.cache_key ? <span className="entity-id small">{overview.cache_key}</span> : null}
      </div>

      <form className="row gap-sm" onSubmit={(e) => void runQuery(e)}>
        <input
          className="grow"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="Query 3-layer wiki (cached in Valkey/Redis)..."
          aria-label="Query project wiki"
        />
        <button type="submit" className="btn primary small" disabled={busy || !question.trim()}>
          <Search size={13} /> Query
        </button>
      </form>

      {queryRes ? (
        <div className="context-box stack gap-sm">
          <div className="row gap-sm">
            <strong>Query Answer</strong>
            <Badge tone={queryRes.cache_hit ? "good" : "muted"}>
              {queryRes.cache_hit ? "Valkey Hit" : "Computed"}
            </Badge>
          </div>
          <div className="meta">{queryRes.answer || "No answer returned."}</div>
          {Array.isArray(queryRes.sources) && queryRes.sources.length > 0 ? (
            <ul className="list">
              {queryRes.sources.map((src, i) => (
                <li key={`${src.path || src.title}-${i}`} className="item">
                  <div className="grow">
                    <div className="title">{src.title || src.path}</div>
                    <div className="meta">{src.snippet || src.path}</div>
                  </div>
                  {src.layer ? <Badge tone="info">{src.layer}</Badge> : null}
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}

      {auditRes ? (
        <div className="context-box stack gap-sm">
          <div className="row gap-sm">
            <strong>Wiki Integrity Audit</strong>
            <Badge tone={auditRes.healthy ? "good" : "warn"}>
              {auditRes.healthy ? "Healthy" : "Attention Needed"}
            </Badge>
          </div>
          <div className="meta">
            Broken refs: {auditRes.broken_refs?.length ?? 0} | Stale claims: {auditRes.stale_claims?.length ?? 0} | Contradictions: {auditRes.contradictions?.length ?? 0}
          </div>
        </div>
      ) : null}

      {!overview?.layers?.compiled_wiki?.pages?.length ? (
        <EmptyState title="No compiled wiki pages indexed" how="Add docs/*.md or knowledge records and refresh." />
      ) : (
        <ul className="list">
          {overview.layers.compiled_wiki.pages.slice(0, 12).map((p, idx) => (
            <li key={`${p.path || p.id || idx}`} className="item">
              <div className="grow">
                <div className="title">{p.title || p.path}</div>
                <div className="meta path">{p.path || p.id}</div>
              </div>
              <Badge tone="violet">compiled</Badge>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function IdeLedgerPanel({ projectId }: { projectId: string }) {
  const [ledger, setLedger] = useState<LedgerResponse | null>(null);
  const [entryId, setEntryId] = useState("");
  const [filePaths, setFilePaths] = useState("");
  const [note, setNote] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  const loadLedger = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.get<LedgerResponse>(`/api/projects/${encodeURIComponent(projectId)}/ledger`);
      setLedger(res);
    } catch {
      setLedger(null);
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void loadLedger();
  }, [loadLedger]);

  const verifyEntry = async (e: React.FormEvent) => {
    e.preventDefault();
    const id = entryId.trim();
    const paths = filePaths.split(",").map((p) => p.trim()).filter(Boolean);
    if (!id || paths.length === 0) return;
    setBusy(true);
    try {
      await api.post(`/api/projects/${encodeURIComponent(projectId)}/ledger/verify`, {
        entry_id: id,
        file_paths: paths,
        note: note.trim(),
      });
      pushToast(`Verified proof entry ${id}`, "good");
      setEntryId("");
      setFilePaths("");
      setNote("");
      await loadLedger();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Proof verification failed", "bad");
    } finally {
      setBusy(false);
    }
  };

  if (loading) return <LoadingState label="Loading Verifier Proof Ledger..." />;
  const entries = Array.isArray(ledger?.entries) ? ledger.entries : [];

  return (
    <div className="ide-tree stack gap-sm" aria-label="Verifier Proof Ledger">
      <div className="row gap-sm">
        <CheckCircle2 size={14} />
        <strong>Verifier Proof Ledger</strong>
        <Badge tone="good">{ledger?.verified_count ?? 0} verified</Badge>
        <Badge tone={(ledger?.stale_count ?? 0) > 0 ? "warn" : "muted"}>{ledger?.stale_count ?? 0} stale</Badge>
        <span className="spacer" />
        <button type="button" className="btn ghost small" onClick={() => void loadLedger()}>
          <RefreshCw size={13} />
        </button>
      </div>

      <form className="row gap-sm" onSubmit={(e) => void verifyEntry(e)}>
        <input
          value={entryId}
          onChange={(e) => setEntryId(e.target.value)}
          placeholder="Entry ID (e.g. proof-1)"
          aria-label="Proof entry ID"
        />
        <input
          className="grow"
          value={filePaths}
          onChange={(e) => setFilePaths(e.target.value)}
          placeholder="Comma-separated file paths..."
          aria-label="Proof file paths"
        />
        <input
          value={note}
          onChange={(e) => setNote(e.target.value)}
          placeholder="Optional note"
          aria-label="Proof note"
        />
        <button type="submit" className="btn primary small" disabled={busy || !entryId.trim() || !filePaths.trim()}>
          {busy ? "Verifying..." : "Verify Proof"}
        </button>
      </form>

      {entries.length === 0 ? (
        <EmptyState title="No proof ledger entries" how="Verify file hashes above to append to verify/ledger.tsv." />
      ) : (
        <ul className="list">
          {entries.map((entry) => (
            <li key={entry.entry_id} className="item">
              <div className="grow">
                <div className="row gap-sm">
                  <strong className="entity-id">{entry.entry_id}</strong>
                  <Badge tone={entry.status === "verified" ? "good" : "warn"}>{entry.status}</Badge>
                  {entry.combined_sha256 ? (
                    <span className="entity-id small">sha256:{shortId(entry.combined_sha256)}</span>
                  ) : null}
                  <span className="spacer" />
                  <span className="meta">{relTime(entry.verified_at || undefined)}</span>
                </div>
                <div className="meta path">{entry.file_paths?.join(", ") || "-"}</div>
                {entry.note ? <div className="meta">{entry.note}</div> : null}
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

import { useCallback, useEffect, useMemo, useState } from "react";
import { ArrowDown, ArrowUp, Plus, RefreshCw, Save, Trash2 } from "lucide-react";
import { api } from "../core/api-client.ts";
import { fmtNum, fmtUsd } from "../core/format.ts";
import { pushToast } from "../core/store.ts";
import { SearchableSelect, type SelectOption } from "../ui/searchable-select.tsx";
import { Badge, Card, EmptyState } from "../ui/shared.tsx";
import type { FallbackHop, PresetRow, ProviderMetricRow } from "./governance-types.ts";

export const FALLBACK_PROVIDER_OPTIONS: SelectOption[] = [
  { value: "nvidia", label: "nvidia (Nemotron)", subtitle: "NVIDIA NIM / Nemotron" },
  { value: "google", label: "google (Gemini)", subtitle: "Google Gemini 2.5 Pro / Flash" },
  { value: "github_copilot", label: "github_copilot", subtitle: "GitHub Copilot / GitHub Models" },
  { value: "kiro", label: "kiro (Claude / Bedrock)", subtitle: "Kiro Agentic Claude models" },
  { value: "anthropic", label: "anthropic", subtitle: "Claude models" },
  { value: "openai", label: "openai", subtitle: "GPT / o-series models" },
  { value: "openrouter", label: "openrouter", subtitle: "OpenRouter multi-model" },
  { value: "ollama", label: "ollama", subtitle: "Local / private inference" },
];

export interface FallbackChainEditorProps {
  projectId: string;
  presets: PresetRow[];
  metrics?: ProviderMetricRow[];
  onSaved?: (preset?: PresetRow) => void | Promise<void>;
}

interface NormalizedMetric {
  provider: string;
  latencyMs: number;
  latencySeries: number[];
  errorRatePct: number;
  errorSeries: number[];
  requests: number;
  errors: number;
  circuitState: string;
}

interface ProjectCapResponse {
  daily_spend_cap_cents?: number | null;
}

const SPARK_W = 120;
const SPARK_H = 28;
const SPARK_PAD = 3;

function toNumberArray(raw: unknown): number[] {
  if (!Array.isArray(raw)) return [];
  return raw.filter((v): v is number => typeof v === "number" && Number.isFinite(v) && v >= 0);
}

function toFiniteNumber(raw: unknown): number | null {
  return typeof raw === "number" && Number.isFinite(raw) ? raw : null;
}

function normalizeErrorPct(raw: number | null): number {
  if (raw === null || raw < 0) return 0;
  return raw <= 1 ? Number((raw * 100).toFixed(1)) : Number(raw.toFixed(1));
}

function normalizeMetricEntry(entry: ProviderMetricRow): NormalizedMetric | null {
  if (!entry || typeof entry.provider !== "string" || !entry.provider.trim()) return null;
  const rec = entry as unknown as Record<string, unknown>;
  const latArr = toNumberArray(entry.latency_series);
  const latencyRaw = latArr.length > 0 ? latArr : toNumberArray(rec.latency_history ?? rec.latency_samples);
  const errArr = toNumberArray(entry.error_series);
  const errorRaw = errArr.length > 0 ? errArr : toNumberArray(rec.error_history ?? rec.error_samples);
  const explicitPct = toFiniteNumber(rec.error_rate_pct);
  const explicitErr = toFiniteNumber(entry.error_rate);
  const errorIsFraction =
    explicitPct === null &&
    errorRaw.length > 0 &&
    errorRaw.every((v) => v <= 1) &&
    (explicitErr === null || explicitErr <= 1);
  const errorSeries = errorIsFraction ? errorRaw.map((v) => Number((v * 100).toFixed(2))) : errorRaw;
  const avgLat =
    toFiniteNumber(entry.latency_ms) ??
    toFiniteNumber(rec.avg_latency_ms) ??
    toFiniteNumber(rec.ewma_latency_ms) ??
    (latencyRaw.length > 0 ? latencyRaw[latencyRaw.length - 1] : 0);
  const reqs = Math.max(0, Math.round(toFiniteNumber(entry.requests) ?? 0));
  const errs = Math.max(0, Math.round(toFiniteNumber(entry.errors) ?? 0));
  const errPct =
    explicitPct !== null
      ? Number(Math.max(0, explicitPct).toFixed(1))
      : explicitErr !== null
        ? normalizeErrorPct(explicitErr)
        : reqs > 0
          ? Number(((errs / reqs) * 100).toFixed(1))
          : 0;
  return {
    provider: entry.provider.trim(),
    latencyMs: Math.max(0, Math.round(avgLat)),
    latencySeries: latencyRaw.length > 0 ? latencyRaw : avgLat > 0 ? [avgLat] : [],
    errorRatePct: errPct,
    errorSeries: errorSeries.length > 0 ? errorSeries : errPct > 0 ? [errPct] : [],
    requests: reqs,
    errors: errs,
    circuitState: typeof entry.circuit_state === "string" && entry.circuit_state ? entry.circuit_state : "closed",
  };
}

function extractMetricsList(payload: unknown): NormalizedMetric[] {
  let rows: unknown = payload;
  if (payload && typeof payload === "object" && !Array.isArray(payload)) {
    const obj = payload as Record<string, unknown>;
    rows = obj.providers ?? obj.metrics ?? obj.items ?? [];
  }
  if (!Array.isArray(rows)) return [];
  const out: NormalizedMetric[] = [];
  for (const item of rows) {
    if (item && typeof item === "object") {
      const normalized = normalizeMetricEntry(item as ProviderMetricRow);
      if (normalized) out.push(normalized);
    }
  }
  return out;
}

function buildSparkGeometry(values: number[]): { points: string; lastX: number; lastY: number } | null {
  if (values.length === 0) return null;
  const usableW = SPARK_W - SPARK_PAD * 2;
  const usableH = SPARK_H - SPARK_PAD * 2;
  if (values.length === 1) {
    const y = values[0] === 0 ? SPARK_H - SPARK_PAD : SPARK_H / 2;
    return {
      points: `${SPARK_PAD},${y.toFixed(1)} ${(SPARK_W - SPARK_PAD).toFixed(1)},${y.toFixed(1)}`,
      lastX: SPARK_W - SPARK_PAD,
      lastY: y,
    };
  }
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min;
  const coords = values.map((val, idx) => {
    const x = SPARK_PAD + (idx / (values.length - 1)) * usableW;
    const norm = span > 0 ? (val - min) / span : val === 0 ? 0 : 0.5;
    return { x, y: SPARK_PAD + (1 - norm) * usableH };
  });
  const last = coords[coords.length - 1];
  return { points: coords.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" "), lastX: last.x, lastY: last.y };
}

function Sparkline({ values, label, tone }: { values: number[]; label: string; tone: "latency" | "error" }) {
  const geom = buildSparkGeometry(values);
  return (
    <svg className={`fc-sparkline fc-sparkline-${tone}`} viewBox={`0 0 ${SPARK_W} ${SPARK_H}`} role="img" aria-label={label}>
      {geom ? (
        <>
          <polyline className="fc-sparkline-line" points={geom.points} />
          <circle className="fc-sparkline-dot" cx={geom.lastX} cy={geom.lastY} r={2.2} />
        </>
      ) : (
        <line
          className="fc-sparkline-baseline"
          x1={SPARK_PAD}
          y1={SPARK_H - SPARK_PAD - 2}
          x2={SPARK_W - SPARK_PAD}
          y2={SPARK_H - SPARK_PAD - 2}
        />
      )}
    </svg>
  );
}

function circuitTone(state: string): "good" | "warn" | "bad" | "muted" {
  if (state === "open") return "bad";
  if (state === "half_open") return "warn";
  return state === "closed" ? "good" : "muted";
}

function formatPrimaryRoute(route: Record<string, unknown> | undefined): string {
  if (!route) return "-";
  const provider = typeof route.provider === "string" ? route.provider : "";
  const model = typeof route.model === "string" ? route.model : "";
  if (provider && model) return `${provider} / ${model}`;
  return provider || model || "-";
}

function cloneHops(hops: FallbackHop[] | null | undefined): FallbackHop[] {
  if (!Array.isArray(hops)) return [];
  return hops
    .filter((h) => h && typeof h.provider === "string" && typeof h.model === "string")
    .map((h) => ({ provider: h.provider, model: h.model }));
}

function hopsEqual(a: FallbackHop[], b: FallbackHop[]): boolean {
  return a.length === b.length && a.every((h, idx) => h.provider === b[idx]?.provider && h.model === b[idx]?.model);
}

function ProviderMetricsPanel({
  metrics,
  loading,
  onRefresh,
}: {
  metrics: NormalizedMetric[];
  loading: boolean;
  onRefresh: () => void;
}) {
  return (
    <div className="fc-section">
      <div className="fc-section-head">
        <div>
          <h3 className="fc-subtitle">Provider Latency &amp; Error Telemetry</h3>
          <p className="muted small">Live gateway EWMA latency (ms) and error rate (%) sparklines</p>
        </div>
        <button className="btn ghost small" type="button" onClick={onRefresh} disabled={loading}>
          <RefreshCw size={13} />
          <span>{loading ? "Refreshing..." : "Refresh Metrics"}</span>
        </button>
      </div>
      {metrics.length === 0 ? (
        <EmptyState
          title="No provider metrics recorded yet"
          how="Gateway latency and error sparklines populate automatically once inference traffic runs."
        />
      ) : (
        <div className="fc-metrics-grid">
          {metrics.map((row) => (
            <div key={row.provider} className="fc-metric-card">
              <div className="fc-metric-head">
                <strong>{row.provider}</strong>
                <Badge tone={circuitTone(row.circuitState)}>{row.circuitState}</Badge>
              </div>
              <div className="fc-spark-row">
                <div className="fc-spark-meta">
                  <span className="muted small">Latency</span>
                  <strong className="entity-id">{fmtNum(row.latencyMs)} ms</strong>
                </div>
                <Sparkline values={row.latencySeries} label={`${row.provider} latency sparkline ${row.latencyMs} ms`} tone="latency" />
              </div>
              <div className="fc-spark-row">
                <div className="fc-spark-meta">
                  <span className="muted small">Error rate</span>
                  <strong className="entity-id">{row.errorRatePct.toFixed(1)}%</strong>
                </div>
                <Sparkline values={row.errorSeries} label={`${row.provider} error rate sparkline ${row.errorRatePct.toFixed(1)}%`} tone="error" />
              </div>
              <div className="meta">
                Requests: {fmtNum(row.requests)} | Errors: {fmtNum(row.errors)}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function FallbackHopList({
  hops,
  onMove,
  onRemove,
}: {
  hops: FallbackHop[];
  onMove: (index: number, delta: -1 | 1) => void;
  onRemove: (index: number) => void;
}) {
  if (hops.length === 0) {
    return <EmptyState title="No fallback hops in chain" how="Add a provider and model hop below to enable automatic failover." />;
  }
  return (
    <ol className="fc-hop-list" aria-label="Fallback hops">
      {hops.map((hop, idx) => (
        <li key={`${hop.provider}-${hop.model}-${idx}`} className="fc-hop-item">
          <Badge tone="violet">#{idx + 1}</Badge>
          <div className="grow">
            <div className="row">
              <strong>{hop.provider}</strong>
              <span className="entity-id">{hop.model}</span>
            </div>
          </div>
          <div className="fc-hop-actions">
            <button type="button" className="btn ghost small" aria-label={`Move hop ${idx + 1} up`} disabled={idx === 0} onClick={() => onMove(idx, -1)}>
              <ArrowUp size={13} />
            </button>
            <button type="button" className="btn ghost small" aria-label={`Move hop ${idx + 1} down`} disabled={idx === hops.length - 1} onClick={() => onMove(idx, 1)}>
              <ArrowDown size={13} />
            </button>
            <button type="button" className="btn ghost small" aria-label={`Remove hop ${idx + 1}`} onClick={() => onRemove(idx)}>
              <Trash2 size={13} />
            </button>
          </div>
        </li>
      ))}
    </ol>
  );
}

function FallbackAddHopForm({ onAdd }: { onAdd: (hop: FallbackHop) => void }) {
  const [provider, setProvider] = useState("anthropic");
  const [model, setModel] = useState("");
  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = model.trim();
    if (!provider.trim() || !cleaned) return;
    onAdd({ provider: provider.trim(), model: cleaned });
    setModel("");
  };
  return (
    <form className="fc-add-hop" onSubmit={submit}>
      <div className="field">
        <span>Provider</span>
        <SearchableSelect ariaLabel="Fallback provider" value={provider} onChange={setProvider} options={FALLBACK_PROVIDER_OPTIONS} />
      </div>
      <label className="field grow">
        <span>Model</span>
        <input value={model} onChange={(e) => setModel(e.target.value)} placeholder="e.g. gemini-2.5-pro or claude-sonnet-4" aria-label="Fallback model" />
      </label>
      <button className="btn small fc-add-btn" type="submit" disabled={!model.trim()}>
        <Plus size={13} />
        <span>Add Hop</span>
      </button>
    </form>
  );
}

function DailySpendCapPanel({ projectId, onSaved }: { projectId: string; onSaved?: (preset?: PresetRow) => void | Promise<void> }) {
  const [input, setInput] = useState("");
  const [capError, setCapError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let cancelled = false;
    if (!projectId) {
      setInput("");
      return;
    }
    setCapError(null);
    api
      .get<ProjectCapResponse>(`/api/projects/${encodeURIComponent(projectId)}`)
      .then((proj) => {
        if (!cancelled) {
          const cap = proj?.daily_spend_cap_cents;
          setInput(typeof cap === "number" && Number.isFinite(cap) ? String(cap) : "");
        }
      })
      .catch(() => {
        if (!cancelled) setInput("");
      });
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!projectId || saving) return;
    const trimmed = input.trim();
    let payloadValue: number | null = null;
    if (trimmed !== "") {
      const parsed = Number(trimmed);
      if (!Number.isFinite(parsed) || !Number.isInteger(parsed) || parsed < 0) {
        setCapError("Enter a non-negative integer amount in cents, or leave blank to clear.");
        return;
      }
      payloadValue = parsed;
    }
    setCapError(null);
    setSaving(true);
    try {
      await api.patch(`/api/projects/${encodeURIComponent(projectId)}`, { daily_spend_cap_cents: payloadValue });
      pushToast("Daily spend cap updated", "good");
      await onSaved?.();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to update daily spend cap", "bad");
    } finally {
      setSaving(false);
    }
  };

  const preview = input.trim() === "" ? null : Number(input);
  const hint = preview !== null && Number.isFinite(preview) && preview >= 0 ? `${fmtUsd(preview)} / day` : "No daily cap set";

  return (
    <div className="fc-section fc-cap-box">
      <div className="fc-section-head">
        <div>
          <h3 className="fc-subtitle">Project Daily Spend Cap</h3>
          <p className="muted small">Hard ceiling applied across all credential cells for this project</p>
        </div>
      </div>
      <form className="form" noValidate onSubmit={(e) => void submit(e)}>
        <label className="field">
          <span>Daily Spend Cap (cents)</span>
          <input
            type="number"
            min={0}
            max={2000000000}
            step={1}
            value={input}
            onChange={(e) => {
              setInput(e.target.value);
              if (capError) setCapError(null);
            }}
            placeholder="e.g. 2500 ($25.00)"
            disabled={!projectId}
          />
          <small className="muted">{projectId ? hint : "Select a project workspace above"}</small>
        </label>
        {capError ? (
          <div className="error-state" role="alert">
            <span>{capError}</span>
          </div>
        ) : null}
        <button className="btn primary small" type="submit" disabled={!projectId || saving}>
          <Save size={13} />
          <span>{saving ? "Saving Cap..." : "Save Spend Cap"}</span>
        </button>
      </form>
    </div>
  );
}

function FallbackChainPanel({ presets, onSaved }: { presets: PresetRow[]; onSaved?: (preset?: PresetRow) => void | Promise<void> }) {
  const [selectedId, setSelectedId] = useState(presets[0]?.id ?? "");
  const [hops, setHops] = useState<FallbackHop[]>(() => cloneHops(presets[0]?.fallback_chain));
  const [lastSaved, setLastSaved] = useState<{ id: string; hops: FallbackHop[] } | null>(null);
  const [saving, setSaving] = useState(false);

  const selected = useMemo(() => presets.find((p) => p.id === selectedId) ?? presets[0] ?? null, [presets, selectedId]);
  const selectedKey = selected ? `${selected.id}:${selected.version}:${JSON.stringify(selected.fallback_chain ?? [])}` : "";

  useEffect(() => {
    if (!selected) {
      setSelectedId("");
      setHops([]);
      setLastSaved(null);
      return;
    }
    if (selected.id !== selectedId) setSelectedId(selected.id);
    setHops(cloneHops(selected.fallback_chain));
    setLastSaved(null);
    // Sync draft only when the selected preset identity, version, or fallback_chain changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedKey]);

  const baseline = lastSaved && selected && lastSaved.id === selected.id ? lastSaved.hops : cloneHops(selected?.fallback_chain);
  const isDirty = selected ? !hopsEqual(hops, baseline) : false;

  const moveHop = (index: number, delta: -1 | 1) => {
    const target = index + delta;
    if (target < 0 || target >= hops.length) return;
    setHops((prev) => {
      const next = [...prev];
      const temp = next[index];
      next[index] = next[target];
      next[target] = temp;
      return next;
    });
  };

  const saveChain = async () => {
    if (!selected || saving) return;
    setSaving(true);
    try {
      const snapshot = cloneHops(hops);
      const updated = await api.put<PresetRow>(`/api/presets/${encodeURIComponent(selected.id)}`, { fallback_chain: snapshot });
      setLastSaved({ id: selected.id, hops: snapshot });
      pushToast(`Fallback chain saved for ${selected.name}`, "good");
      await onSaved?.(updated);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to save fallback chain", "bad");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fc-section">
      <div className="fc-section-head">
        <div>
          <h3 className="fc-subtitle">Model Preset Fallback Chain</h3>
          <p className="muted small">Ordered hops tried after 429, 5xx, timeout, or open circuit breaker</p>
        </div>
        {isDirty ? <Badge tone="warn">Unsaved changes</Badge> : null}
      </div>
      {presets.length === 0 ? (
        <EmptyState title="No Model Presets configured" how="Create a Model Preset for this project or globally to edit its fallback chain." />
      ) : (
        <div className="stack">
          <div className="fc-preset-row">
            <div className="field grow">
              <span>Model Preset</span>
              <SearchableSelect
                ariaLabel="Model Preset"
                value={selected?.id ?? ""}
                onChange={(id) => {
                  setSelectedId(id);
                  setHops(cloneHops(presets.find((p) => p.id === id)?.fallback_chain));
                  setLastSaved(null);
                }}
                options={presets.map((p) => ({ value: p.id, label: p.name, subtitle: `${p.role_id} | v${p.version} | ${formatPrimaryRoute(p.model_route)}` }))}
              />
            </div>
            {selected ? (
              <div className="fc-preset-meta">
                <Badge tone="info">v{selected.version}</Badge>
                <span className="muted small entity-id">Primary: {formatPrimaryRoute(selected.model_route)}</span>
              </div>
            ) : null}
          </div>
          <FallbackHopList hops={hops} onMove={moveHop} onRemove={(idx) => setHops((prev) => prev.filter((_, i) => i !== idx))} />
          <FallbackAddHopForm onAdd={(hop) => setHops((prev) => [...prev, hop])} />
          <div className="row fc-save-row">
            <button className="btn primary small" type="button" disabled={saving || !selected} onClick={() => void saveChain()}>
              <Save size={13} />
              <span>{saving ? "Saving..." : "Save Fallback Chain"}</span>
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

export function FallbackChainEditor({ projectId, presets, metrics, onSaved }: FallbackChainEditorProps) {
  const [fetchedMetrics, setFetchedMetrics] = useState<NormalizedMetric[] | null>(null);
  const [metricsLoading, setMetricsLoading] = useState(false);

  const loadMetrics = useCallback(async () => {
    setMetricsLoading(true);
    try {
      const payload = await api.get<unknown>("/api/orchestrator/provider-metrics");
      setFetchedMetrics(extractMetricsList(payload));
    } catch {
      setFetchedMetrics([]);
    } finally {
      setMetricsLoading(false);
    }
  }, []);

  useEffect(() => {
    if (metrics !== undefined) return;
    void loadMetrics();
  }, [metrics, loadMetrics]);

  const activeMetrics = useMemo(() => {
    if (fetchedMetrics !== null) return fetchedMetrics;
    return metrics !== undefined ? extractMetricsList(metrics) : [];
  }, [fetchedMetrics, metrics]);

  return (
    <Card
      title="Fallback Chain & Spend Controls"
      sub="Configure ordered provider fallback hops per Model Preset, live telemetry sparklines, and daily project spend caps"
    >
      <div className="stack fc-root">
        <ProviderMetricsPanel metrics={activeMetrics} loading={metricsLoading} onRefresh={() => void loadMetrics()} />
        <div className="fc-divider" />
        <div className="split fc-editor-split">
          <FallbackChainPanel presets={presets} onSaved={onSaved} />
          <DailySpendCapPanel projectId={projectId} onSaved={onSaved} />
        </div>
      </div>
    </Card>
  );
}

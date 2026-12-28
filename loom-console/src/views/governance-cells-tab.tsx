import { useCallback, useEffect, useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import { api } from "../core/api-client.ts";
import { fmtNum, fmtUsd } from "../core/format.ts";
import type { ProjectSummary } from "../core/store.ts";
import { SearchableSelect } from "../ui/searchable-select.tsx";
import { Badge, Card, EmptyState } from "../ui/shared.tsx";
import { FallbackChainEditor } from "./fallback-chain-editor.tsx";
import { AuthHubPanel } from "./auth-hub-panel.tsx";
import type {
  CredentialRow,
  CredentialUsageRow,
  PoolRow,
  PresetRow,
  ProviderMetricRow,
} from "./governance-types.ts";

interface GovernanceCellsTabProps {
  credentials: CredentialRow[];
  usageById: Record<string, CredentialUsageRow>;
  pools: PoolRow[];
  projects: ProjectSummary[];
  activePoolProject: string;
  onChangePoolProject: (projectId: string) => void;
  onCreateCredential: (provider: string, secret: string, budgetCents: string) => Promise<void>;
  onDeleteCredential: (id: string) => Promise<void>;
  onCreatePool: (name: string) => Promise<void>;
  onBindCredential: (poolId: string, credentialId: string) => Promise<void>;
  presets?: PresetRow[];
  metrics?: ProviderMetricRow[];
  onPresetSaved?: (preset?: PresetRow) => void | Promise<void>;
}

export function GovernanceCellsTab({
  credentials,
  usageById,
  pools,
  projects,
  activePoolProject,
  onChangePoolProject,
  onCreateCredential,
  onDeleteCredential,
  onCreatePool,
  onBindCredential,
  presets: presetsProp,
  metrics,
  onPresetSaved,
}: GovernanceCellsTabProps) {
  const [newProvider, setNewProvider] = useState("anthropic");
  const [newSecret, setNewSecret] = useState("");
  const [newBudgetCents, setNewBudgetCents] = useState("5000");
  const [newPoolName, setNewPoolName] = useState("");
  const [bindPoolId, setBindPoolId] = useState("");
  const [bindCredId, setBindCredId] = useState("");
  const [loadedPresets, setLoadedPresets] = useState<PresetRow[]>([]);

  const loadPresets = useCallback(async () => {
    const qs = activePoolProject ? `?project_id=${encodeURIComponent(activePoolProject)}` : "";
    try {
      const list = await api.get<PresetRow[]>(`/api/presets${qs}`);
      setLoadedPresets(Array.isArray(list) ? list : []);
    } catch {
      setLoadedPresets([]);
    }
  }, [activePoolProject]);

  useEffect(() => {
    if (presetsProp !== undefined) return;
    void loadPresets();
  }, [presetsProp, loadPresets]);

  const resolvedPresets = presetsProp !== undefined ? presetsProp : loadedPresets;

  const handlePresetSaved = async (preset?: PresetRow) => {
    if (presetsProp === undefined) {
      await loadPresets();
    }
    await onPresetSaved?.(preset);
  };

  const submitCredential = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newProvider.trim() || !newSecret.trim()) return;
    await onCreateCredential(newProvider.trim(), newSecret.trim(), newBudgetCents);
    setNewSecret("");
  };

  const submitPool = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activePoolProject || !newPoolName.trim()) return;
    await onCreatePool(newPoolName.trim());
    setNewPoolName("");
  };

  const submitBind = async (e: React.FormEvent) => {
    e.preventDefault();
    const pid = bindPoolId || pools[0]?.id;
    const cid = bindCredId || credentials[0]?.id;
    if (!pid || !cid) return;
    await onBindCredential(pid, cid);
  };

  return (
    <div className="stack">
      <div className="split">
        <Card title="Encrypted API Key Cells" sub="Secrets encrypted at rest; masked to last 4 characters">
          {credentials.length === 0 ? (
            <EmptyState
              title="No API key credentials configured"
              how="Register a provider credential on the right to isolate spend and rate quotas."
            />
          ) : (
            <div className="list">
              {credentials.map((c) => {
                const usage = usageById[c.id];
                const spent = usage?.cost_cents ?? 0;
                const budget = c.budget_cents ?? 0;
                const pct = budget > 0 ? Math.min(100, Math.round((spent / budget) * 100)) : 0;
                return (
                  <div key={c.id} className="item">
                    <div className="grow">
                      <div className="row">
                        <strong>{c.provider}</strong>
                        <span className="entity-id">{c.masked}</span>
                        <Badge tone="good">Encrypted</Badge>
                      </div>
                      <div className="meta">
                        Requests: {fmtNum(usage?.requests ?? 0)} | Tokens: {fmtNum(usage?.tokens ?? 0)} | Spend:{" "}
                        {fmtUsd(spent)}
                        {budget > 0 ? ` / ${fmtUsd(budget)}` : ""}
                      </div>
                      {budget > 0 ? (
                        <progress className="progress-meter slim mt-xs" value={pct} max={100} aria-label={c.provider} />
                      ) : null}
                    </div>
                    <button
                      type="button"
                      className="btn ghost small"
                      aria-label={`Delete ${c.provider}`}
                      onClick={() => void onDeleteCredential(c.id)}
                    >
                      <Trash2 size={13} />
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </Card>

        <Card title="Register Credential Cell" sub="Add a provider key with optional budget cap">
          <form className="form" onSubmit={(e) => void submitCredential(e)}>
            <div className="field">
              <span>Provider</span>
              <SearchableSelect
                ariaLabel="Credential provider"
                value={newProvider}
                onChange={(val) => setNewProvider(val)}
                options={[
                  { value: "nvidia", label: "nvidia (Nemotron)", subtitle: "NVIDIA NIM / Nemotron" },
                  { value: "google", label: "google (Gemini)", subtitle: "Google Gemini 2.5 Pro / Flash" },
                  { value: "github_copilot", label: "github_copilot", subtitle: "GitHub Copilot / GitHub Models" },
                  { value: "kiro", label: "kiro (Claude / Bedrock)", subtitle: "Kiro Agentic Claude models" },
                  { value: "anthropic", label: "anthropic", subtitle: "Claude models" },
                  { value: "openai", label: "openai", subtitle: "GPT / o-series models" },
                  { value: "openrouter", label: "openrouter", subtitle: "OpenRouter multi-model" },
                  { value: "ollama", label: "ollama", subtitle: "Local / private inference" },
                ]}
              />
            </div>
            <label className="field" htmlFor="cred-api-secret">
              <span>API Secret</span>
              <input
                id="cred-api-secret"
                name="api_secret"
                type="password"
                autoComplete="new-password"
                value={newSecret}
                onChange={(e) => setNewSecret(e.target.value)}
                placeholder="nvapi-... or sk-..."
                required
              />
            </label>
            <label className="field" htmlFor="cred-budget-cents">
              <span>Budget Cap (cents)</span>
              <input
                id="cred-budget-cents"
                name="budget_cents"
                type="number"
                min={0}
                max={2000000000}
                value={newBudgetCents}
                onChange={(e) => setNewBudgetCents(e.target.value)}
              />
            </label>
            <button className="btn primary" type="submit">
              <Plus size={14} />
              <span>Add Encrypted Key</span>
            </button>
          </form>
        </Card>
      </div>

      <Card
        title="Project-Scoped Credential Pools"
        sub="Segregate credential cells per project workspace"
        actions={
          <SearchableSelect
            ariaLabel="Pool workspace"
            value={activePoolProject}
            onChange={onChangePoolProject}
            placeholder="Select project"
            options={projects.map((p) => ({
              value: p.id,
              label: p.name,
              subtitle: p.root_path,
            }))}
          />
        }
      >
        <div className="stack">
          {pools.length === 0 ? (
            <EmptyState title="No pools in selected project" how="Create a pool below to bind credentials." />
          ) : (
            <div className="list">
              {pools.map((pool) => (
                <div key={pool.id} className="item">
                  <div className="grow">
                    <div className="title">{pool.name}</div>
                    <div className="meta entity-id">
                      {pool.id} | {pool.credential_ids.length} bound key(s)
                    </div>
                  </div>
                  <Badge tone="violet">{pool.project_id}</Badge>
                </div>
              ))}
            </div>
          )}

          <div className="grid cols-2">
            <form className="row" onSubmit={(e) => void submitPool(e)}>
              <input
                id="new-pool-name"
                name="pool_name"
                aria-label="New pool name"
                className="grow"
                value={newPoolName}
                onChange={(e) => setNewPoolName(e.target.value)}
                placeholder="New pool name (e.g. primary-cell)"
                required
              />
              <button className="btn primary small" type="submit" disabled={!activePoolProject}>
                Create Pool
              </button>
            </form>

            {pools.length > 0 && credentials.length > 0 ? (
              <form className="row" onSubmit={(e) => void submitBind(e)}>
                <SearchableSelect
                  ariaLabel="Target pool"
                  value={bindPoolId || pools[0].id}
                  onChange={(val) => setBindPoolId(val)}
                  options={pools.map((p) => ({ value: p.id, label: p.name }))}
                />
                <SearchableSelect
                  ariaLabel="Credential to bind"
                  value={bindCredId || credentials[0].id}
                  onChange={(val) => setBindCredId(val)}
                  options={credentials.map((c) => ({ value: c.id, label: `${c.provider} (${c.masked})` }))}
                />
                <button className="btn small" type="submit">Bind Key</button>
              </form>
            ) : null}
          </div>
        </div>
      </Card>

      <AuthHubPanel projectId={activePoolProject} />

      <FallbackChainEditor
        projectId={activePoolProject}
        presets={resolvedPresets}
        metrics={metrics}
        onSaved={handlePresetSaved}
      />
    </div>
  );
}

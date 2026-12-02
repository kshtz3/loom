import { useEffect, useMemo, useState } from "react";
import { api } from "../core/api-client.ts";
import { pushToast } from "../core/store.ts";
import { Modal } from "../ui/shared.tsx";
import { SearchableSelect, type SelectOption } from "../ui/searchable-select.tsx";

export interface AgentProfile {
  id: string;
  display_name: string;
  runtime: string;
  project_id?: string | null;
  role_id?: string | null;
  credential_pool_id?: string | null;
  model_preset?: string;
  skills?: string[];
  budget_cents?: number | null;
  max_children?: number | null;
  max_concurrency?: number;
}

export type EditorMode = "create" | "edit" | "clone";

interface Named {
  id: string;
  name?: string;
  display_name?: string;
  enabled?: boolean;
}

const RUNTIMES: SelectOption[] = [
  { value: "loom_agent", label: "Sandbox agent" },
  { value: "cline_cli", label: "CLI runner" },
  { value: "ide_panel", label: "IDE panel" },
];
const NONE = "";

function toOptions(rows: Named[]): SelectOption[] {
  return [{ value: NONE, label: "None" }, ...rows.map((r) => ({ value: r.id, label: r.name || r.display_name || r.id }))];
}

function centsToDollars(cents: number | null | undefined): string {
  return cents === null || cents === undefined ? "" : String(cents / 100);
}

function parseLimit(text: string): number | null {
  const trimmed = text.trim();
  if (!trimmed) return null;
  const value = Number(trimmed);
  return Number.isFinite(value) && value >= 0 ? value : null;
}

interface Props {
  mode: EditorMode;
  source: AgentProfile | null;
  projects: Named[];
  onClose: () => void;
  onSaved: () => void;
}

/** Form to create, edit or clone one agent: role, preset, skills, credential pool, budget and spawn limits. */
export function AgentEditor({ mode, source, projects, onClose, onSaved }: Props) {
  const [id, setId] = useState(mode === "clone" ? "" : source?.id ?? "");
  const [name, setName] = useState(mode === "clone" ? "" : source?.display_name ?? "");
  const [runtime, setRuntime] = useState(source?.runtime ?? "loom_agent");
  const [projectId, setProjectId] = useState(source?.project_id ?? NONE);
  const [roleId, setRoleId] = useState(source?.role_id ?? NONE);
  const [poolId, setPoolId] = useState(source?.credential_pool_id ?? NONE);
  const [preset, setPreset] = useState(source?.model_preset ?? NONE);
  const [skills, setSkills] = useState<string[]>(source?.skills ?? []);
  const [budget, setBudget] = useState(centsToDollars(source?.budget_cents));
  const [children, setChildren] = useState(source?.max_children === null || source?.max_children === undefined ? "" : String(source.max_children));
  const [concurrency, setConcurrency] = useState(String(source?.max_concurrency ?? 1));
  const [roles, setRoles] = useState<Named[]>([]);
  const [presets, setPresets] = useState<Named[]>([]);
  const [skillRows, setSkillRows] = useState<Named[]>([]);
  const [pools, setPools] = useState<Named[]>([]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const qs = projectId ? `?project_id=${encodeURIComponent(projectId)}` : "";
    void Promise.all([
      api.get<Named[]>(`/api/agent-roles${qs}`).catch(() => []),
      api.get<Named[]>(`/api/presets${qs}`).catch(() => []),
      api.get<Named[]>("/api/skills").catch(() => []),
      projectId
        ? api.get<Named[]>(`/api/projects/${encodeURIComponent(projectId)}/credential-pools`).catch(() => [])
        : Promise.resolve([] as Named[]),
    ]).then(([r, p, s, c]) => {
      setRoles(Array.isArray(r) ? r : []);
      setPresets(Array.isArray(p) ? p : []);
      setSkillRows(Array.isArray(s) ? s.filter((row) => row.enabled !== false) : []);
      setPools(Array.isArray(c) ? c : []);
    });
  }, [projectId]);

  const projectOptions = useMemo(() => toOptions(projects), [projects]);
  const title = mode === "create" ? "New agent" : mode === "clone" ? `Clone ${source?.display_name ?? "agent"}` : `Edit ${source?.display_name ?? "agent"}`;
  const valid = name.trim().length > 0 && (mode === "edit" || /^[A-Za-z0-9][A-Za-z0-9_.-]{1,63}$/.test(id));

  const toggleSkill = (skillId: string) =>
    setSkills((cur) => (cur.includes(skillId) ? cur.filter((s) => s !== skillId) : [...cur, skillId]));

  const budgetDollars = parseLimit(budget);
  const profile = {
    display_name: name.trim(),
    role_id: roleId || null,
    credential_pool_id: poolId || null,
    model_preset: preset,
    skills,
    budget_cents: budgetDollars === null ? null : Math.round(budgetDollars * 100),
    max_children: parseLimit(children),
    max_concurrency: Math.min(16, Math.max(1, Number(concurrency) || 1)),
  };

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      if (mode === "edit" && source) {
        await api.patch(`/api/agents/${encodeURIComponent(source.id)}`, profile);
      } else if (mode === "clone" && source) {
        await api.post(`/api/agents/${encodeURIComponent(source.id)}/clone`, { id, display_name: name.trim() });
      } else {
        await api.post("/api/agents", { id, runtime, project_id: projectId || null, ...profile });
      }
      pushToast(`Agent ${name.trim()} saved`, "good");
      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save the agent");
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal title={title} onClose={onClose}>
      <form className="form" onSubmit={(e) => { e.preventDefault(); if (valid) void save(); }}>
        {mode !== "edit" ? (
          <label className="field">
            <span>Agent id</span>
            <input value={id} onChange={(e) => setId(e.target.value)} aria-label="Agent id" />
            <small>Letters, digits, dot, dash and underscore.</small>
          </label>
        ) : null}
        <label className="field">
          <span>Display name</span>
          <input value={name} onChange={(e) => setName(e.target.value)} aria-label="Display name" />
        </label>
        {mode === "create" ? (
          <>
            <div className="field"><span>Runtime</span>
              <SearchableSelect value={runtime} options={RUNTIMES} onChange={setRuntime} ariaLabel="Runtime" />
            </div>
            <div className="field"><span>Project</span>
              <SearchableSelect value={projectId} options={projectOptions} onChange={(v) => { setProjectId(v); setPoolId(NONE); setRoleId(NONE); }} ariaLabel="Project" />
            </div>
          </>
        ) : null}
        {mode !== "clone" ? (
          <>
            <div className="field"><span>Role</span>
              <SearchableSelect value={roleId} options={toOptions(roles)} onChange={setRoleId} ariaLabel="Role" />
            </div>
            <div className="field"><span>Model preset</span>
              <SearchableSelect value={preset} options={toOptions(presets)} onChange={setPreset} ariaLabel="Model preset" />
            </div>
            <div className="field"><span>Credential pool</span>
              <SearchableSelect value={poolId} options={toOptions(pools)} onChange={setPoolId} ariaLabel="Credential pool" />
              {projectId ? null : <small>Pick a project to choose a credential pool.</small>}
            </div>
            <fieldset className="field">
              <legend>Skills</legend>
              {skillRows.length === 0 ? <small>No enabled skills.</small> : null}
              {skillRows.map((row) => (
                <label key={row.id} className="check">
                  <input type="checkbox" checked={skills.includes(row.id)} onChange={() => toggleSkill(row.id)} />
                  <span>{row.name || row.id}</span>
                </label>
              ))}
            </fieldset>
            <label className="field">
              <span>Budget (USD)</span>
              <input inputMode="decimal" value={budget} onChange={(e) => setBudget(e.target.value)} aria-label="Budget in dollars" />
              <small>Empty means no agent-level cap.</small>
            </label>
            <label className="field">
              <span>Max sub-agents</span>
              <input inputMode="numeric" value={children} onChange={(e) => setChildren(e.target.value)} aria-label="Max sub-agents" />
              <small>Empty means the project limit applies.</small>
            </label>
            <label className="field">
              <span>Max concurrency</span>
              <input inputMode="numeric" value={concurrency} onChange={(e) => setConcurrency(e.target.value)} aria-label="Max concurrency" />
            </label>
          </>
        ) : (
          <small>The clone copies the role, preset, skills, pool, budget and limits of the source agent. Edit it afterwards to change them.</small>
        )}
        {error ? <div className="banner bad" role="alert">{error}</div> : null}
        <div className="entity-actions">
          <button className="btn primary" type="submit" disabled={!valid || saving}>{saving ? "Saving..." : "Save agent"}</button>
          <button className="btn ghost" type="button" onClick={onClose}>Cancel</button>
        </div>
      </form>
    </Modal>
  );
}

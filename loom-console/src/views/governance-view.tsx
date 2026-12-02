import { useCallback, useEffect, useMemo, useState } from "react";
import {
  BookOpen,
  Check,
  CheckCircle2,
  Copy,
  Cpu,
  KeyRound,
  Layers,
  Pause,
  Play,
  Plug,
  Plus,
  RefreshCw,
  Settings,
  Shield,
  Timer,
  Trash2,
  Users,
  XCircle,
} from "lucide-react";
import { api } from "../core/api-client.ts";
import { fmtNum, fmtUsd, relTime, shortId } from "../core/format.ts";
import { pushToast, useConsoleStore } from "../core/store.ts";
import { SearchableSelect } from "../ui/searchable-select.tsx";
import { Badge, Card, EmptyState, ErrorState, LoadingState } from "../ui/shared.tsx";
import { SettingsView } from "./settings-view.tsx";

type GovernanceTab = "cells" | "mcp-keys" | "skills" | "roles" | "scheduler" | "settings";

interface McpKeyRow {
  id: string;
  name: string;
  project_ids?: string[];
  allowed_tools?: string[];
  rate_limit?: number | null;
  expires_at?: string | null;
  revoked_at?: string | null;
  created_at?: string | null;
  prefix?: string | null;
  masked?: string | null;
}

interface McpKeyCreateResponse extends Partial<McpKeyRow> {
  token?: string;
  key?: string;
  raw_key?: string;
  api_key?: string;
  secret?: string;
  item?: Partial<McpKeyRow>;
}

interface CreatedMcpKeyBanner {
  id?: string;
  name: string;
  token: string;
  project_ids: string[];
  allowed_tools: string[];
}

interface CredentialRow {
  id: string;
  provider: string;
  masked: string;
  request_limit?: number | null;
  token_limit?: number | null;
  budget_cents?: number | null;
  created_at?: string;
}

interface CredentialUsageRow {
  credential_id: string;
  requests: number;
  tokens: number;
  cost_cents: number;
  headroom?: {
    requests?: number | null;
    tokens?: number | null;
    budget_cents?: number | null;
  };
}

interface PoolRow {
  id: string;
  project_id: string;
  name: string;
  credential_ids: string[];
}

interface SkillRow {
  id: string;
  name: string;
  description: string;
  license?: string | null;
  in_house: boolean;
  source_url?: string | null;
  enabled: boolean;
  latest_version?: number | null;
}

interface SkillProposalRow {
  id: string;
  skill_id: string;
  skill_name: string;
  version: number;
  status: string;
  checksum: string;
}

interface PresetRow {
  id: string;
  name: string;
  project_id?: string | null;
  role_id: string;
  model_route: Record<string, unknown>;
  token_budget: number;
  version: number;
  skill_ids: string[];
}

interface JobRow {
  name: string;
  description?: string;
  interval_seconds?: number;
  enabled?: boolean;
  paused?: boolean;
  next_run_at?: string | null;
  last_run_at?: string | null;
  last_duration_ms?: number | null;
  last_outcome?: string | null;
  running?: boolean;
}

interface OrchestratorStatusRow {
  model?: string;
  policy_version?: string;
  policy?: string;
}

interface AgentRow {
  id: string;
  display_name: string;
  role_id?: string | null;
  state?: string;
  status?: string;
}

interface SdlcRoleProfile {
  id: string;
  department: string;
  title: string;
  sdlcPhases: string;
  writeScope: string;
  modelTier: string;
  rulebooks: string[];
}

const RULEBOOK_TIERS: { tier: number; name: string; summary: string }[] = [
  {
    tier: 1,
    name: "Non-Overridable Platform Invariants",
    summary: "Zero plaintext secrets in sandboxes, no test deletion, strict project isolation, human approval gates.",
  },
  {
    tier: 2,
    name: "Target-Project Engineering Conventions",
    summary: "Repository tech stack, directory boundaries, dependency register, and formatting rules (isolated from Loom UI).",
  },
  {
    tier: 3,
    name: "Role-Specific Rulebooks",
    summary: "Role-bound safety rules such as linear Alembic migrations, typed API contracts, and WCAG checks.",
  },
  {
    tier: 4,
    name: "Task-Specific 4-Part Delegation Brief",
    summary: "Objective, Output Format / Artifact Schema, Permitted Tools, and Explicit File Ownership & Stop Conditions.",
  },
  {
    tier: 5,
    name: "Progressive Open Agent Skills (SKILL.md)",
    summary: "Pinned SHA-256 procedural bundles loaded on demand with negative boundary rules.",
  },
];

const SDLC_ROLES_13: SdlcRoleProfile[] = [
  {
    id: "global-orchestrator",
    department: "1. Executive & Delivery",
    title: "Global Orchestrator (Sentinel)",
    sdlcPhases: "Portfolio Intake, Policy, Resource Allocation",
    writeScope: "Orchestration DB, Budget Locks, Kill Switch (no repo code writes)",
    modelTier: "Frontier Reasoning (pro)",
    rulebooks: ["Core Platform Policy", "FinOps & Quota Policy", "Safety Approval Matrix"],
  },
  {
    id: "project-manager",
    department: "1. Executive & Delivery",
    title: "Project Orchestrator (EM/PM)",
    sdlcPhases: "Mission Scoping, DAG Planning, Delegation",
    writeScope: "Mission Plan, Task Graph, Subagent Dispatch",
    modelTier: "Frontier Reasoning",
    rulebooks: ["SDLC Lifecycle Standards", "Delegation Brief Contract", "Worktree Partitioning"],
  },
  {
    id: "architect",
    department: "2. Architecture & Research",
    title: "Systems Architect",
    sdlcPhases: "Technical Design, ADR Authoring, API Contracts",
    writeScope: "docs/adr/**, OpenAPI/JSON Schema contracts (read-only on app code)",
    modelTier: "Frontier Reasoning",
    rulebooks: ["Architectural Decision Standards", "API Design & Versioning", "Modular Monolith Rules"],
  },
  {
    id: "researcher",
    department: "2. Architecture & Research",
    title: "Explorer / Codebase Researcher",
    sdlcPhases: "Repo Discovery, Call-Chain Tracing, Docs Research",
    writeScope: "Strictly Read-Only (Quarantined Explorer mode)",
    modelTier: "Fast Search (flash)",
    rulebooks: ["Evidence-First Research Standards", "Untrusted Input Quarantine Rules"],
  },
  {
    id: "database-engineer",
    department: "3. Core Engineering",
    title: "Database & Migration Owner",
    sdlcPhases: "Schema Design, SQLAlchemy Models, Migrations",
    writeScope: "Single-Writer Exclusive Lock on models/** and migrations/**",
    modelTier: "Frontier Reasoning",
    rulebooks: ["Database Engineering Standards", "Zero-Downtime & Linear Migration Safety"],
  },
  {
    id: "backend-engineer",
    department: "3. Core Engineering",
    title: "Backend Engineer",
    sdlcPhases: "FastAPI Services, Domain Logic, Gateway, MCP Tools",
    writeScope: "Assigned backend service worktree paths only",
    modelTier: "Frontier / Mid-Tier Coding",
    rulebooks: ["Backend Python/FastAPI Standards", "Typed Pydantic Contracts", "TDD Principles"],
  },
  {
    id: "frontend-engineer",
    department: "3. Core Engineering",
    title: "Frontend & UX Engineer",
    sdlcPhases: "Console UI, State Management, Authenticated SSE",
    writeScope: "loom-console/** worktree paths only",
    modelTier: "Frontier / Mid-Tier Coding",
    rulebooks: ["Frontend TypeScript/Accessibility Standards", "Real-Data-Only Policy"],
  },
  {
    id: "devops-engineer",
    department: "4. Infrastructure & Ops",
    title: "DevOps / Container SRE",
    sdlcPhases: "Dockerfiles, CetusGuard Policies, CI, OTel, Backups",
    writeScope: "infra/**, Dockerfile*, .github/**, observability configs",
    modelTier: "Frontier / Mid-Tier Coding",
    rulebooks: ["Container Hardening Standards", "Default-Deny Egress", "Observability OTel Rules"],
  },
  {
    id: "test-engineer",
    department: "5. Quality & Security",
    title: "QA / Test Automation Engineer",
    sdlcPhases: "Unit, Property-Based, Integration, Isolation Tests",
    writeScope: "tests/** worktree paths only",
    modelTier: "Mid-Tier / Fast Coding",
    rulebooks: ["Testing & TDD Standards", "Anti-Mocking Integrity Standards"],
  },
  {
    id: "security-reviewer",
    department: "5. Quality & Security",
    title: "AppSec / Red-Team Reviewer",
    sdlcPhases: "Threat Modeling, OWASP ASI/AST10, SSRF/Auth Audits",
    writeScope: "Read-only repo + isolated adversarial test harness",
    modelTier: "Frontier Reasoning",
    rulebooks: ["Security Engineering Standards", "OWASP Agentic & MCP Security Checklists"],
  },
  {
    id: "code-reviewer",
    department: "6. Independent Verification",
    title: "Critic & Challenger",
    sdlcPhases: "Independent Diff Review, Edge-Case Stress Tests",
    writeScope: "Read-only on target branch + temporary adversarial runner",
    modelTier: "Cross-Family Frontier Model",
    rulebooks: ["Code Review Standards", "Adversarial Testing & Defect Verification"],
  },
  {
    id: "independent-verifier",
    department: "6. Independent Verification",
    title: "Integrity & Success Auditor",
    sdlcPhases: "Command-Output Verification, Anti-Mocking, Sign-Off",
    writeScope: "Read-only audit + Evidence Vault write",
    modelTier: "Frontier Reasoning",
    rulebooks: ["Definition of Done", "Anti-Mocking Verification Protocol", "Sonar Quality Gates"],
  },
  {
    id: "git-operator",
    department: "7. Release & Knowledge",
    title: "Git Integrator & Tech Writer",
    sdlcPhases: "Serialized Rebase-and-Verify Merge Queue, Changelogs",
    writeScope: "Merge Queue branch integration, docs/** (approval for release tags)",
    modelTier: "Mid-Tier Coding",
    rulebooks: ["Git & Release Safety", "Alembic Linear Head Gate", "Technical Documentation Rules"],
  },
];

export function GovernanceView() {
  const { projectId, projects } = useConsoleStore();
  const [tab, setTab] = useState<GovernanceTab>("cells");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Cells state
  const [credentials, setCredentials] = useState<CredentialRow[]>([]);
  const [usageById, setUsageById] = useState<Record<string, CredentialUsageRow>>({});
  const [pools, setPools] = useState<PoolRow[]>([]);
  const [poolProjectId, setPoolProjectId] = useState(projectId || projects[0]?.id || "");
  const [newProvider, setNewProvider] = useState("anthropic");
  const [newSecret, setNewSecret] = useState("");
  const [newBudgetCents, setNewBudgetCents] = useState("5000");
  const [newPoolName, setNewPoolName] = useState("");
  const [bindPoolId, setBindPoolId] = useState("");
  const [bindCredId, setBindCredId] = useState("");

  // External MCP Keys state
  const [mcpKeys, setMcpKeys] = useState<McpKeyRow[]>([]);
  const [mcpKeyName, setMcpKeyName] = useState("");
  const [mcpProjectScope, setMcpProjectScope] = useState(projectId || projects[0]?.id || "*");
  const [mcpAllowedTools, setMcpAllowedTools] = useState("tasks, board, files");
  const [createdMcpKey, setCreatedMcpKey] = useState<CreatedMcpKeyBanner | null>(null);
  const [copiedMcpToken, setCopiedMcpToken] = useState(false);

  // Skills & Rulebooks state
  const [skills, setSkills] = useState<SkillRow[]>([]);
  const [proposals, setProposals] = useState<SkillProposalRow[]>([]);
  const [presets, setPresets] = useState<PresetRow[]>([]);
  const [orchStatus, setOrchStatus] = useState<OrchestratorStatusRow | null>(null);

  // Roles state
  const [agents, setAgents] = useState<AgentRow[]>([]);

  // Scheduler state
  const [jobs, setJobs] = useState<JobRow[]>([]);
  const [lastTickAge, setLastTickAge] = useState<number | null>(null);

  const activePoolProject = poolProjectId || projectId || projects[0]?.id || "";

  const load = useCallback(async () => {
    setError(null);
    try {
      const qs = activePoolProject ? `?project_id=${encodeURIComponent(activePoolProject)}` : "";
      const [credRes, poolRes, mcpKeyRes, skillRes, propRes, presetRes, statusRes, agentRes, schedRes] =
        await Promise.all([
          api.get<CredentialRow[]>("/api/credentials").catch(() => []),
          activePoolProject
            ? api.get<PoolRow[]>(`/api/projects/${encodeURIComponent(activePoolProject)}/credential-pools`).catch(() => [])
            : Promise.resolve([]),
          api.get<McpKeyRow[] | { items?: McpKeyRow[]; keys?: McpKeyRow[] }>("/api/mcp-keys").catch(() => []),
          api.get<SkillRow[]>("/api/skills").catch(() => []),
          api.get<SkillProposalRow[]>("/api/skills/proposals").catch(() => []),
          api.get<PresetRow[]>(`/api/presets${qs}`).catch(() => []),
          api.get<OrchestratorStatusRow>("/api/orchestrator/status").catch(() => null),
          api.get<AgentRow[]>("/api/agents").catch(() => []),
          api
            .get<{ jobs?: JobRow[]; last_tick_age_seconds?: number | null } | JobRow[]>("/api/scheduler/jobs")
            .catch((): { jobs?: JobRow[]; last_tick_age_seconds?: number | null } => ({
              jobs: [],
              last_tick_age_seconds: null,
            })),
        ]);

      const credList = Array.isArray(credRes) ? credRes : [];
      const mcpKeyList = Array.isArray(mcpKeyRes)
        ? mcpKeyRes
        : Array.isArray(mcpKeyRes?.items)
          ? mcpKeyRes.items
          : Array.isArray(mcpKeyRes?.keys)
            ? mcpKeyRes.keys
            : [];
      setCredentials(credList);
      setPools(Array.isArray(poolRes) ? poolRes : []);
      setMcpKeys(mcpKeyList);
      setSkills(Array.isArray(skillRes) ? skillRes : []);
      setProposals(Array.isArray(propRes) ? propRes : []);
      setPresets(Array.isArray(presetRes) ? presetRes : []);
      setOrchStatus(statusRes);
      setAgents(Array.isArray(agentRes) ? agentRes : []);

      if (Array.isArray(schedRes)) {
        setJobs(schedRes);
        setLastTickAge(null);
      } else {
        setJobs(Array.isArray(schedRes?.jobs) ? schedRes.jobs : []);
        setLastTickAge(typeof schedRes?.last_tick_age_seconds === "number" ? schedRes.last_tick_age_seconds : null);
      }

      if (credList.length > 0) {
        const usagePairs = await Promise.all(
          credList.slice(0, 12).map(async (c) => {
            const u = await api
              .get<CredentialUsageRow>(`/api/credentials/${encodeURIComponent(c.id)}/usage`)
              .catch(() => null);
            return [c.id, u] as const;
          }),
        );
        const nextMap: Record<string, CredentialUsageRow> = {};
        usagePairs.forEach(([id, u]) => {
          if (u) nextMap[id] = u;
        });
        setUsageById(nextMap);
      } else {
        setUsageById({});
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load governance data");
    } finally {
      setLoading(false);
    }
  }, [activePoolProject]);

  useEffect(() => {
    void load();
  }, [load]);

  const createCredential = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newProvider.trim() || !newSecret.trim()) return;
    try {
      const budgetNum = Number(newBudgetCents);
      await api.post("/api/credentials", {
        provider: newProvider.trim(),
        secret: newSecret.trim(),
        budget_cents: Number.isFinite(budgetNum) && budgetNum > 0 ? budgetNum : undefined,
      });
      pushToast(`Encrypted credential added for ${newProvider.trim()}`, "good");
      setNewSecret("");
      await load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to add credential", "bad");
    }
  };

  const deleteCredential = async (id: string) => {
    try {
      await api.del(`/api/credentials/${encodeURIComponent(id)}`);
      pushToast(`Credential ${shortId(id)} deleted`, "info");
      await load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Delete failed", "bad");
    }
  };

  const createPool = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activePoolProject || !newPoolName.trim()) return;
    try {
      await api.post(`/api/projects/${encodeURIComponent(activePoolProject)}/credential-pools`, {
        name: newPoolName.trim(),
      });
      pushToast(`Pool "${newPoolName.trim()}" created`, "good");
      setNewPoolName("");
      await load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Pool creation failed", "bad");
    }
  };

  const bindCredential = async (e: React.FormEvent) => {
    e.preventDefault();
    const pid = bindPoolId || pools[0]?.id;
    const cid = bindCredId || credentials[0]?.id;
    if (!pid || !cid) return;
    try {
      await api.post(`/api/credential-pools/${encodeURIComponent(pid)}/members`, {
        credential_id: cid,
      });
      pushToast("Credential bound to cell pool", "good");
      await load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Bind failed", "bad");
    }
  };

  const createMcpKey = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmedName = mcpKeyName.trim();
    if (!trimmedName) return;
    const allowedTools = mcpAllowedTools
      .split(/[\s,]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    const projectIds = mcpProjectScope && mcpProjectScope !== "*" ? [mcpProjectScope] : [];
    try {
      const res = await api.post<McpKeyCreateResponse>("/api/mcp-keys", {
        name: trimmedName,
        project_ids: projectIds,
        allowed_tools: allowedTools,
      });
      const item = res?.item ?? res;
      const tokenValue =
        res?.token ?? res?.key ?? res?.raw_key ?? res?.api_key ?? res?.secret ?? "";
      setCopiedMcpToken(false);
      if (tokenValue) {
        setCreatedMcpKey({
          id: item?.id,
          name: item?.name || trimmedName,
          token: tokenValue,
          project_ids: Array.isArray(item?.project_ids) ? item.project_ids : projectIds,
          allowed_tools: Array.isArray(item?.allowed_tools) ? item.allowed_tools : allowedTools,
        });
      }
      setMcpKeyName("");
      pushToast(`External MCP key "${trimmedName}" issued`, "good");
      await load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to issue MCP key", "bad");
    }
  };

  const deleteMcpKey = async (id: string) => {
    try {
      await api.del(`/api/mcp-keys/${encodeURIComponent(id)}`);
      pushToast(`External MCP key ${shortId(id)} revoked`, "info");
      if (createdMcpKey?.id === id) {
        setCreatedMcpKey(null);
      }
      await load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to revoke MCP key", "bad");
    }
  };

  const copyMcpToken = async () => {
    if (!createdMcpKey?.token) return;
    try {
      await navigator.clipboard?.writeText(createdMcpKey.token);
      setCopiedMcpToken(true);
      pushToast("MCP key token copied to clipboard", "good");
    } catch {
      pushToast("Copy failed, please select and copy the token manually", "info");
    }
  };

  const toggleSkill = async (skill: SkillRow) => {
    try {
      await api.put(`/api/skills/${encodeURIComponent(skill.id)}/enabled`, {
        enabled: !skill.enabled,
      });
      pushToast(`${skill.name} ${skill.enabled ? "disabled" : "enabled"}`, "good");
      await load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Skill toggle failed", "bad");
    }
  };

  const decideProposal = async (id: string, action: "approve" | "reject") => {
    try {
      await api.post(`/api/skills/proposals/${encodeURIComponent(id)}/${action}`, {
        reason: `Governance ${action}`,
      });
      pushToast(`Skill proposal ${action}d`, "good");
      await load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Proposal decision failed", "bad");
    }
  };

  const runJobNow = async (name: string) => {
    try {
      await api.post(`/api/scheduler/jobs/${encodeURIComponent(name)}/run`);
      pushToast(`Triggered job ${name}`, "good");
      await load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to trigger job", "bad");
    }
  };

  const toggleJobPause = async (job: JobRow) => {
    try {
      await api.patch(`/api/scheduler/jobs/${encodeURIComponent(job.name)}`, {
        paused: !job.paused,
      });
      pushToast(`Job ${job.name} ${job.paused ? "resumed" : "paused"}`, "good");
      await load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to update job", "bad");
    }
  };

  const roleDepartments = useMemo(() => {
    const map = new Map<string, SdlcRoleProfile[]>();
    SDLC_ROLES_13.forEach((role) => {
      const list = map.get(role.department) || [];
      list.push(role);
      map.set(role.department, list);
    });
    return Array.from(map.entries());
  }, []);

  if (loading) return <LoadingState label="Loading Governance & Cells..." />;
  if (error) return <ErrorState message={error} onRetry={() => void load()} />;

  return (
    <div className="stack section-gap">
      <div className="view-head">
        <div>
          <h1>Governance &amp; Cells</h1>
          <p className="muted small">
            API Key Credential Cells, External MCP Keys, 5-Tier Rulebooks &amp; Skills, 13 SDLC Role Profiles, Scheduler, and Settings.
          </p>
        </div>
        <div className="row">
          <button className="btn small" type="button" onClick={() => void load()}>
            <RefreshCw size={13} />
            <span>Refresh</span>
          </button>
        </div>
      </div>

      <div className="tabs gov-tabs" role="tablist" aria-label="Governance sections">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "cells"}
          className={tab === "cells" ? "active" : ""}
          onClick={() => setTab("cells")}
        >
          <KeyRound size={14} /> Credential Cells ({credentials.length})
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "mcp-keys"}
          className={tab === "mcp-keys" ? "active" : ""}
          onClick={() => setTab("mcp-keys")}
        >
          <Plug size={14} /> External MCP Keys ({mcpKeys.length})
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "skills"}
          className={tab === "skills" ? "active" : ""}
          onClick={() => setTab("skills")}
        >
          <BookOpen size={14} /> Skills &amp; Rulebooks ({skills.length})
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "roles"}
          className={tab === "roles" ? "active" : ""}
          onClick={() => setTab("roles")}
        >
          <Users size={14} /> 13 SDLC Roles
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "scheduler"}
          className={tab === "scheduler" ? "active" : ""}
          onClick={() => setTab("scheduler")}
        >
          <Timer size={14} /> Scheduler ({jobs.length})
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "settings"}
          className={tab === "settings" ? "active" : ""}
          onClick={() => setTab("settings")}
        >
          <Settings size={14} /> Settings
        </button>
      </div>

      {tab === "cells" ? (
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
                          onClick={() => void deleteCredential(c.id)}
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
              <form className="form" onSubmit={createCredential}>
                <div className="field">
                  <span>Provider</span>
                  <SearchableSelect
                    ariaLabel="Credential provider"
                    value={newProvider}
                    onChange={(val) => setNewProvider(val)}
                    options={[
                      { value: "nvidia", label: "nvidia (Nemotron)", subtitle: "NVIDIA NIM / Nemotron" },
                      { value: "anthropic", label: "anthropic", subtitle: "Claude models" },
                      { value: "openai", label: "openai", subtitle: "GPT / o-series models" },
                      { value: "google", label: "google", subtitle: "Gemini models" },
                      { value: "openrouter", label: "openrouter", subtitle: "OpenRouter multi-model" },
                      { value: "ollama", label: "ollama", subtitle: "Local / private inference" },
                    ]}
                  />
                </div>
                <label className="field">
                  <span>API Secret</span>
                  <input
                    type="password"
                    autoComplete="new-password"
                    value={newSecret}
                    onChange={(e) => setNewSecret(e.target.value)}
                    placeholder="nvapi-... or sk-..."
                    required
                  />
                </label>
                <label className="field">
                  <span>Budget Cap (cents)</span>
                  <input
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
                onChange={(val) => setPoolProjectId(val)}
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
                <form className="row" onSubmit={createPool}>
                  <input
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
                  <form className="row" onSubmit={bindCredential}>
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
        </div>
      ) : null}

      {tab === "mcp-keys" ? (
        <div className="stack">
          {createdMcpKey ? (
            <Card
              title="New External MCP Key Token"
              sub="Copy this token now. It is shown only once and hashed at rest."
              actions={
                <div className="row">
                  <button type="button" className="btn primary small" onClick={() => void copyMcpToken()}>
                    {copiedMcpToken ? <Check size={13} /> : <Copy size={13} />}
                    <span>{copiedMcpToken ? "Copied" : "Copy Token"}</span>
                  </button>
                  <button
                    type="button"
                    className="btn ghost small"
                    onClick={() => setCreatedMcpKey(null)}
                  >
                    Dismiss
                  </button>
                </div>
              }
            >
              <div className="stack">
                <div className="row">
                  <strong>{createdMcpKey.name}</strong>
                  <Badge tone="good">Created once</Badge>
                  <Badge tone="info">
                    {createdMcpKey.project_ids.length > 0
                      ? createdMcpKey.project_ids.join(", ")
                      : "All projects"}
                  </Badge>
                </div>
                <pre className="log" aria-label="Created MCP API token">{createdMcpKey.token}</pre>
                {createdMcpKey.allowed_tools.length > 0 ? (
                  <div className="chips">
                    {createdMcpKey.allowed_tools.map((tool) => (
                      <Badge key={tool} tone="violet">{tool}</Badge>
                    ))}
                  </div>
                ) : null}
              </div>
            </Card>
          ) : null}

          <div className="split">
            <Card
              title="External MCP API Keys"
              sub="Layer 1 Bearer keys scoped to projects and allowed Streamable HTTP tools"
            >
              {mcpKeys.length === 0 ? (
                <EmptyState
                  title="No external MCP keys issued"
                  how="Create a project- and tool-scoped key on the right for external MCP clients."
                />
              ) : (
                <div className="list">
                  {mcpKeys.map((k) => {
                    const revoked = Boolean(k.revoked_at);
                    const scopes = Array.isArray(k.project_ids) && k.project_ids.length > 0
                      ? k.project_ids.join(", ")
                      : "All projects";
                    const tools = Array.isArray(k.allowed_tools) ? k.allowed_tools : [];
                    return (
                      <div key={k.id} className="item">
                        <div className="grow">
                          <div className="row">
                            <strong>{k.name || shortId(k.id)}</strong>
                            <span className="entity-id">{k.masked || k.prefix || shortId(k.id)}</span>
                            <Badge tone={revoked ? "bad" : "good"}>
                              {revoked ? "Revoked" : "Active"}
                            </Badge>
                          </div>
                          <div className="meta">
                            Projects: {scopes}
                            {k.rate_limit ? ` | Rate limit: ${k.rate_limit}/min` : ""}
                            {k.created_at ? ` | Created: ${relTime(k.created_at)}` : ""}
                          </div>
                          {tools.length > 0 ? (
                            <div className="chips mt-xs">
                              {tools.map((tool) => (
                                <Badge key={tool} tone="info">{tool}</Badge>
                              ))}
                            </div>
                          ) : (
                            <div className="meta">Allowed tools: None</div>
                          )}
                        </div>
                        <button
                          type="button"
                          className="btn ghost small"
                          aria-label={`Delete MCP key ${k.name || k.id}`}
                          onClick={() => void deleteMcpKey(k.id)}
                        >
                          <Trash2 size={13} />
                        </button>
                      </div>
                    );
                  })}
                </div>
              )}
            </Card>

            <Card
              title="Issue External MCP Key"
              sub="Bind a Layer 1 Bearer key to a project scope and allowed tool groups"
            >
              <form className="form" onSubmit={createMcpKey}>
                <label className="field">
                  <span>Key Name</span>
                  <input
                    value={mcpKeyName}
                    onChange={(e) => setMcpKeyName(e.target.value)}
                    placeholder="e.g. external-ci-mcp"
                    required
                  />
                </label>
                <div className="field">
                  <span>Project Scope</span>
                  <SearchableSelect
                    ariaLabel="MCP key project scope"
                    value={mcpProjectScope}
                    onChange={(val) => setMcpProjectScope(val)}
                    options={[
                      { value: "*", label: "All projects", subtitle: "Combined workspace access" },
                      ...projects.map((p) => ({
                        value: p.id,
                        label: p.name,
                        subtitle: p.root_path,
                      })),
                    ]}
                  />
                </div>
                <label className="field">
                  <span>Allowed Tools</span>
                  <input
                    value={mcpAllowedTools}
                    onChange={(e) => setMcpAllowedTools(e.target.value)}
                    placeholder="tasks, board, files, git"
                  />
                  <small>Comma-separated MCP tool groups or tool names</small>
                </label>
                <button className="btn primary" type="submit">
                  <Plus size={14} />
                  <span>Issue MCP Key</span>
                </button>
              </form>
            </Card>
          </div>

          <Card
            title="Connect External Clients &amp; IDEs via Streamable HTTP MCP"
            sub="Paste this config into Antigravity, Cline, Claude Code, or Cursor (mcp_config.json) using a scoped Layer 1 key above"
            actions={
              <button
                type="button"
                className="btn small"
                onClick={() => {
                  const mcpUrl = typeof window !== "undefined"
                    ? `${window.location.protocol}//${window.location.hostname}:7063/mcp/`
                    : "http://localhost:7063/mcp/";
                  const snippet = JSON.stringify({
                    mcpServers: {
                      "loom-mcp": {
                        serverUrl: mcpUrl,
                        headers: { Authorization: "Bearer ${LOOM_MCP_API_KEY}" },
                        timeoutSeconds: 300,
                        disabled: false,
                      },
                    },
                  }, null, 2);
                  void navigator.clipboard?.writeText(snippet).then(
                    () => pushToast("Copied MCP client config", "good"),
                    () => pushToast("Copy from snippet box below", "info"),
                  );
                }}
              >
                <Copy size={13} /> Copy Config
              </button>
            }
          >
            <pre className="log" aria-label="External MCP client config">
{`{
  "mcpServers": {
    "loom-mcp": {
      "serverUrl": "http://localhost:7063/mcp/",
      "headers": {
        "Authorization": "Bearer \${LOOM_MCP_API_KEY}"
      },
      "timeoutSeconds": 300,
      "disabled": false
    }
  }
}`}
            </pre>
          </Card>
        </div>
      ) : null}

      {tab === "skills" ? (
        <div className="stack">
          <Card
            title="5-Tier Rulebook &amp; Assignment Compiler"
            sub={
              orchStatus?.policy_version
                ? `Active Policy Version: ${orchStatus.policy_version} | Model: ${orchStatus.model || "default"}`
                : "Immutable precedence hierarchy compiled before every Task Attempt"
            }
          >
            <div className="tier-stack">
              {RULEBOOK_TIERS.map((item) => (
                <div key={item.tier} className="tier-row">
                  <Badge tone="violet">Tier {item.tier}</Badge>
                  <div className="grow">
                    <div className="title">{item.name}</div>
                    <div className="meta">{item.summary}</div>
                  </div>
                </div>
              ))}
            </div>
          </Card>

          <div className="split">
            <Card title="Pinned Open Agent Skills" sub="License-gated and checksum-pinned SKILL.md bundles">
              {skills.length === 0 ? (
                <EmptyState title="No skills imported" how="Import Open Agent Skills packages via API or CLI." />
              ) : (
                <div className="list">
                  {skills.map((sk) => (
                    <div key={sk.id} className="item">
                      <div className="grow">
                        <div className="row">
                          <strong>{sk.name}</strong>
                          {sk.latest_version ? <Badge tone="muted">v{sk.latest_version}</Badge> : null}
                          {sk.license ? <Badge tone="info">{sk.license}</Badge> : null}
                        </div>
                        <div className="meta">{sk.description}</div>
                      </div>
                      <button
                        type="button"
                        className={`btn small ${sk.enabled ? "" : "primary"}`}
                        onClick={() => void toggleSkill(sk)}
                      >
                        {sk.enabled ? "Disable" : "Enable"}
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </Card>

            <div className="stack">
              <Card title="Skill Promotion Proposals" sub="Pending version promotions awaiting governance review">
                {proposals.length === 0 ? (
                  <EmptyState title="No pending skill proposals" />
                ) : (
                  <div className="list">
                    {proposals.map((prop) => (
                      <div key={prop.id} className="item">
                        <div className="grow">
                          <div className="title">{prop.skill_name} (v{prop.version})</div>
                          <div className="meta entity-id">sha256:{shortId(prop.checksum)}</div>
                        </div>
                        <div className="row">
                          <button
                            type="button"
                            className="btn primary small"
                            onClick={() => void decideProposal(prop.id, "approve")}
                          >
                            <CheckCircle2 size={12} /> Approve
                          </button>
                          <button
                            type="button"
                            className="btn danger small"
                            onClick={() => void decideProposal(prop.id, "reject")}
                          >
                            <XCircle size={12} /> Reject
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </Card>

              <Card title="Role Model Presets" sub={`${presets.length} versioned preset(s)`}>
                {presets.length === 0 ? (
                  <EmptyState title="No model presets defined" />
                ) : (
                  <div className="list">
                    {presets.map((pr) => (
                      <div key={pr.id} className="item">
                        <div className="grow">
                          <div className="title">{pr.name} (v{pr.version})</div>
                          <div className="meta">
                            Role: <span className="entity-id">{pr.role_id}</span> | Budget:{" "}
                            {fmtNum(pr.token_budget)} tokens | Skills: {pr.skill_ids.length}
                          </div>
                        </div>
                        <Badge tone="info">{pr.project_id || "global"}</Badge>
                      </div>
                    ))}
                  </div>
                )}
              </Card>
            </div>
          </div>
        </div>
      ) : null}

      {tab === "roles" ? (
        <div className="stack">
          <Card
            title="13-Role Virtual Engineering Company Matrix"
            sub="7 departments with strict write scopes, model tiers, and downward-only privilege attenuation"
            actions={<Badge tone="violet">13 Standard Roles</Badge>}
          >
            <div className="stack">
              {roleDepartments.map(([dept, roles]) => (
                <div key={dept} className="stack">
                  <div className="group-title">{dept}</div>
                  <div className="role-grid">
                    {roles.map((role) => {
                      const activeAgents = agents.filter((a) => a.role_id === role.id);
                      const rolePresets = presets.filter((p) => p.role_id === role.id);
                      return (
                        <div key={role.id} className="role-card">
                          <div className="row">
                            <Shield size={14} aria-hidden="true" />
                            <strong>{role.title}</strong>
                            <span className="spacer" />
                            <Badge tone={activeAgents.length > 0 ? "good" : "muted"}>
                              {activeAgents.length} agent(s)
                            </Badge>
                          </div>
                          <div className="entity-id">{role.id}</div>
                          <div className="meta">
                            <strong>Phases:</strong> {role.sdlcPhases}
                          </div>
                          <div className="meta">
                            <strong>Write Scope:</strong> {role.writeScope}
                          </div>
                          <div className="row">
                            <Badge tone="info">
                              <Cpu size={11} /> {role.modelTier}
                            </Badge>
                            {rolePresets.length > 0 ? (
                              <Badge tone="violet">{rolePresets.length} preset(s)</Badge>
                            ) : null}
                          </div>
                          <div className="chips">
                            {role.rulebooks.map((rb) => (
                              <Badge key={rb} tone="muted">
                                <Layers size={10} /> {rb}
                              </Badge>
                            ))}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>
          </Card>
        </div>
      ) : null}

      {tab === "scheduler" ? (
        <Card
          title="Background Scheduler Jobs"
          sub={
            lastTickAge !== null
              ? `Last scheduler tick: ${lastTickAge}s ago`
              : "Watchdog, Mission Planner, Dispatcher, and Monitor loops"
          }
        >
          {jobs.length === 0 ? (
            <EmptyState title="No scheduler jobs registered" />
          ) : (
            <div className="list">
              {jobs.map((job) => (
                <div key={job.name} className="item">
                  <div className="grow">
                    <div className="row">
                      <strong>{job.name}</strong>
                      <Badge tone={job.paused ? "warn" : job.running ? "info" : "good"}>
                        {job.paused ? "paused" : job.running ? "running" : "active"}
                      </Badge>
                      {job.last_outcome ? <Badge tone="muted">{job.last_outcome}</Badge> : null}
                    </div>
                    {job.description ? <div className="meta">{job.description}</div> : null}
                    <div className="meta">
                      Interval: {job.interval_seconds ?? "-"}s | Last run:{" "}
                      {job.last_run_at ? relTime(job.last_run_at) : "never"} | Next run:{" "}
                      {job.next_run_at ? relTime(job.next_run_at) : "-"}
                    </div>
                  </div>
                  <div className="row">
                    <button
                      type="button"
                      className="btn small"
                      onClick={() => void toggleJobPause(job)}
                    >
                      {job.paused ? <Play size={12} /> : <Pause size={12} />}
                      <span>{job.paused ? "Resume" : "Pause"}</span>
                    </button>
                    <button
                      type="button"
                      className="btn small"
                      onClick={() => void runJobNow(job.name)}
                    >
                      Run Now
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </Card>
      ) : null}

      {tab === "settings" ? <SettingsView embedded /> : null}
    </div>
  );
}

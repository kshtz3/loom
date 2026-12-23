import { useCallback, useEffect, useMemo, useState } from "react";
import { BookOpen, KeyRound, Plug, RefreshCw, Settings, Timer, Users } from "lucide-react";
import { api } from "../core/api-client.ts";
import { shortId } from "../core/format.ts";
import { pushToast, useConsoleStore } from "../core/store.ts";
import { ErrorState, LoadingState } from "../ui/shared.tsx";
import { GovernanceCellsTab } from "./governance-cells-tab.tsx";
import { GovernanceMcpTab } from "./governance-mcp-tab.tsx";
import { GovernanceRolesTab, GovernanceSchedulerTab } from "./governance-roles-tab.tsx";
import { GovernanceSkillsTab } from "./governance-skills-tab.tsx";
import {
  SDLC_ROLES_13,
  type AgentRow,
  type CreatedMcpKeyBanner,
  type CredentialRow,
  type CredentialUsageRow,
  type GovernanceTab,
  type JobRow,
  type McpKeyCreateResponse,
  type McpKeyRow,
  type OrchestratorStatusRow,
  type PoolRow,
  type PresetRow,
  type SdlcRoleProfile,
  type SkillProposalRow,
  type SkillRow,
} from "./governance-types.ts";
import { SettingsView } from "./settings-view.tsx";

function initialGovernanceTab(): GovernanceTab {
  if (typeof window === "undefined") return "cells";
  const qs = window.location.hash.split("?")[1] || "";
  const requested = new URLSearchParams(qs).get("tab");
  if (requested === "mcp-keys" || requested === "skills" || requested === "roles" || requested === "scheduler" || requested === "settings") {
    return requested;
  }
  return "cells";
}

export function GovernanceView() {
  const { projectId, projects } = useConsoleStore();
  const [tab, setTab] = useState<GovernanceTab>(initialGovernanceTab);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [credentials, setCredentials] = useState<CredentialRow[]>([]);
  const [usageById, setUsageById] = useState<Record<string, CredentialUsageRow>>({});
  const [pools, setPools] = useState<PoolRow[]>([]);
  const [poolProjectId, setPoolProjectId] = useState(projectId || projects[0]?.id || "");
  const [mcpKeys, setMcpKeys] = useState<McpKeyRow[]>([]);
  const [createdMcpKey, setCreatedMcpKey] = useState<CreatedMcpKeyBanner | null>(null);
  const [copiedMcpToken, setCopiedMcpToken] = useState(false);
  const [skills, setSkills] = useState<SkillRow[]>([]);
  const [proposals, setProposals] = useState<SkillProposalRow[]>([]);
  const [presets, setPresets] = useState<PresetRow[]>([]);
  const [orchStatus, setOrchStatus] = useState<OrchestratorStatusRow | null>(null);
  const [agents, setAgents] = useState<AgentRow[]>([]);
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
            .catch((): { jobs?: JobRow[]; last_tick_age_seconds?: number | null } => ({ jobs: [], last_tick_age_seconds: null })),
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
            const u = await api.get<CredentialUsageRow>(`/api/credentials/${encodeURIComponent(c.id)}/usage`).catch(() => null);
            return [c.id, u] as const;
          }),
        );
        const nextMap: Record<string, CredentialUsageRow> = {};
        usagePairs.forEach(([id, u]) => { if (u) nextMap[id] = u; });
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

  const createCredential = async (provider: string, secret: string, budgetCents: string) => {
    try {
      const budgetNum = Number(budgetCents);
      await api.post("/api/credentials", {
        provider,
        secret,
        budget_cents: Number.isFinite(budgetNum) && budgetNum > 0 ? budgetNum : undefined,
      });
      pushToast(`Encrypted credential added for ${provider}`, "good");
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

  const createPool = async (name: string) => {
    if (!activePoolProject) return;
    try {
      await api.post(`/api/projects/${encodeURIComponent(activePoolProject)}/credential-pools`, { name });
      pushToast(`Pool "${name}" created`, "good");
      await load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Pool creation failed", "bad");
    }
  };

  const bindCredential = async (pid: string, cid: string) => {
    try {
      await api.post(`/api/credential-pools/${encodeURIComponent(pid)}/members`, { credential_id: cid });
      pushToast("Credential bound to cell pool", "good");
      await load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Bind failed", "bad");
    }
  };

  const createMcpKey = async (name: string, projectScope: string, toolsInput: string) => {
    const allowedTools = toolsInput.split(/[\s,]+/).map((s) => s.trim()).filter(Boolean);
    const projectIds = projectScope && projectScope !== "*" ? [projectScope] : [];
    try {
      const res = await api.post<McpKeyCreateResponse>("/api/mcp-keys", {
        name,
        project_ids: projectIds,
        allowed_tools: allowedTools,
      });
      const item = res?.item ?? res;
      const tokenValue = res?.token ?? res?.key ?? res?.raw_key ?? res?.api_key ?? res?.secret ?? "";
      setCopiedMcpToken(false);
      if (tokenValue) {
        setCreatedMcpKey({
          id: item?.id,
          name: item?.name || name,
          token: tokenValue,
          project_ids: Array.isArray(item?.project_ids) ? item.project_ids : projectIds,
          allowed_tools: Array.isArray(item?.allowed_tools) ? item.allowed_tools : allowedTools,
        });
      }
      pushToast(`External MCP key "${name}" issued`, "good");
      await load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to issue MCP key", "bad");
    }
  };

  const deleteMcpKey = async (id: string) => {
    try {
      await api.del(`/api/mcp-keys/${encodeURIComponent(id)}`);
      pushToast(`External MCP key ${shortId(id)} revoked`, "info");
      if (createdMcpKey?.id === id) setCreatedMcpKey(null);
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
      await api.put(`/api/skills/${encodeURIComponent(skill.id)}/enabled`, { enabled: !skill.enabled });
      pushToast(`${skill.name} ${skill.enabled ? "disabled" : "enabled"}`, "good");
      await load();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Skill toggle failed", "bad");
    }
  };

  const decideProposal = async (id: string, action: "approve" | "reject") => {
    try {
      await api.post(`/api/skills/proposals/${encodeURIComponent(id)}/${action}`, { reason: `Governance ${action}` });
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
      await api.patch(`/api/scheduler/jobs/${encodeURIComponent(job.name)}`, { paused: !job.paused });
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
        <button type="button" role="tab" aria-selected={tab === "cells"} className={tab === "cells" ? "active" : ""} onClick={() => setTab("cells")}>
          <KeyRound size={14} /> Credential Cells ({credentials.length})
        </button>
        <button type="button" role="tab" aria-selected={tab === "mcp-keys"} className={tab === "mcp-keys" ? "active" : ""} onClick={() => setTab("mcp-keys")}>
          <Plug size={14} /> External MCP Keys ({mcpKeys.length})
        </button>
        <button type="button" role="tab" aria-selected={tab === "skills"} className={tab === "skills" ? "active" : ""} onClick={() => setTab("skills")}>
          <BookOpen size={14} /> Skills &amp; Rulebooks ({skills.length})
        </button>
        <button type="button" role="tab" aria-selected={tab === "roles"} className={tab === "roles" ? "active" : ""} onClick={() => setTab("roles")}>
          <Users size={14} /> 13 SDLC Roles
        </button>
        <button type="button" role="tab" aria-selected={tab === "scheduler"} className={tab === "scheduler" ? "active" : ""} onClick={() => setTab("scheduler")}>
          <Timer size={14} /> Scheduler ({jobs.length})
        </button>
        <button type="button" role="tab" aria-selected={tab === "settings"} className={tab === "settings" ? "active" : ""} onClick={() => setTab("settings")}>
          <Settings size={14} /> Settings
        </button>
      </div>

      {tab === "cells" ? (
        <GovernanceCellsTab
          credentials={credentials}
          usageById={usageById}
          pools={pools}
          projects={projects}
          activePoolProject={activePoolProject}
          onChangePoolProject={setPoolProjectId}
          onCreateCredential={createCredential}
          onDeleteCredential={deleteCredential}
          onCreatePool={createPool}
          onBindCredential={bindCredential}
          presets={presets}
          onPresetSaved={() => void load()}
        />
      ) : null}

      {tab === "mcp-keys" ? (
        <GovernanceMcpTab
          mcpKeys={mcpKeys}
          projects={projects}
          defaultProjectScope={projectId || projects[0]?.id || "*"}
          createdMcpKey={createdMcpKey}
          copiedMcpToken={copiedMcpToken}
          onCreateKey={createMcpKey}
          onDeleteKey={deleteMcpKey}
          onCopyToken={copyMcpToken}
          onDismissBanner={() => setCreatedMcpKey(null)}
        />
      ) : null}

      {tab === "skills" ? (
        <GovernanceSkillsTab
          orchStatus={orchStatus}
          skills={skills}
          proposals={proposals}
          presets={presets}
          onToggleSkill={toggleSkill}
          onDecideProposal={decideProposal}
        />
      ) : null}

      {tab === "roles" ? <GovernanceRolesTab roleDepartments={roleDepartments} agents={agents} presets={presets} /> : null}
      {tab === "scheduler" ? <GovernanceSchedulerTab jobs={jobs} lastTickAge={lastTickAge} onTogglePause={toggleJobPause} onRunNow={runJobNow} /> : null}
      {tab === "settings" ? <SettingsView embedded /> : null}
    </div>
  );
}

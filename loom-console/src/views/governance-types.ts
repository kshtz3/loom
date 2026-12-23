export type GovernanceTab = "cells" | "mcp-keys" | "skills" | "roles" | "scheduler" | "settings";

export interface McpKeyRow {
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

export interface McpKeyCreateResponse extends Partial<McpKeyRow> {
  token?: string;
  key?: string;
  raw_key?: string;
  api_key?: string;
  secret?: string;
  item?: Partial<McpKeyRow>;
}

export interface CreatedMcpKeyBanner {
  id?: string;
  name: string;
  token: string;
  project_ids: string[];
  allowed_tools: string[];
}

export interface CredentialRow {
  id: string;
  provider: string;
  masked: string;
  request_limit?: number | null;
  token_limit?: number | null;
  budget_cents?: number | null;
  rpm_limit?: number | null;
  tpm_limit?: number | null;
  daily_cost_micro?: number | null;
  allowed_roles?: string[] | null;
  created_at?: string;
}

export interface CredentialUsageRow {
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

export interface PoolRow {
  id: string;
  project_id: string;
  name: string;
  credential_ids: string[];
}

export interface SkillRow {
  id: string;
  name: string;
  description: string;
  license?: string | null;
  in_house: boolean;
  source_url?: string | null;
  enabled: boolean;
  latest_version?: number | null;
}

export interface SkillProposalRow {
  id: string;
  skill_id: string;
  skill_name: string;
  version: number;
  status: string;
  checksum: string;
}

export interface FallbackHop {
  provider: string;
  model: string;
}

export interface ProviderMetricRow {
  provider: string;
  latency_ms?: number | null;
  avg_latency_ms?: number | null;
  p95_latency_ms?: number | null;
  latency_series?: number[] | null;
  error_rate?: number | null;
  error_series?: number[] | null;
  requests?: number | null;
  errors?: number | null;
  tokens?: number | null;
  cost_cents?: number | null;
  circuit_state?: string | null;
}

export interface PresetRow {
  id: string;
  name: string;
  project_id?: string | null;
  role_id: string;
  model_route: Record<string, unknown>;
  fallback_chain?: FallbackHop[] | null;
  token_budget: number;
  version: number;
  skill_ids: string[];
}

export interface JobRow {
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

export interface OrchestratorStatusRow {
  model?: string;
  policy_version?: string;
  policy?: string;
}

export interface AgentRow {
  id: string;
  display_name: string;
  role_id?: string | null;
  state?: string;
  status?: string;
}

export interface SdlcRoleProfile {
  id: string;
  department: string;
  title: string;
  sdlcPhases: string;
  writeScope: string;
  modelTier: string;
  rulebooks: string[];
}

export const RULEBOOK_TIERS: { tier: number; name: string; summary: string }[] = [
  {
    tier: 1,
    name: "Non-Overridable Platform Invariants",
    summary: "Zero plaintext secrets in sandboxes, no test deletion, strict project isolation, human approval gates.",
  },
  {
    tier: 2,
    name: "Target-Project Engineering Conventions",
    summary: "Repository tech stack, directory boundaries, dependency register, and formatting rules (isolated from AIDE UI).",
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

export const SDLC_ROLES_13: SdlcRoleProfile[] = [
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

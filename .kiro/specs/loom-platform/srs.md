# System Requirements Specification: Loom Self-Coding Platform

**Project:** loom
**Version:** 1.0
**Status:** Draft — derived from approved BRD v0.2
**Source:** BRD (operator-approved 2026-12-02), design.md, requirements.md, LOOM_AUTONOMOUS_SDLC_BLUEPRINT.md
**Milestone:** M11 — Self-Coding Platform Activation

---

## 1. Purpose

This SRS translates the approved BRD into system-level requirements for the Loom self-coding, self-learning, self-auditing control plane. Loom shall generate its own tools and functionalities within this workspace, improve from execution and audit feedback, audit its own outputs, and provide a supervisor dashboard — all under approval-gated governance.

The BRD → SRS → SVS → Missions/Tasks workflow is mandatory (BR-F6). No implementation code exists for M11 yet. All M11 tasks must pass independent 4-gate verification (Critic, Challenger, Auditor, Success Auditor) before merge (BR-F7).

---

## 2. Scope

### In Scope

| Area | Description |
|------|-------------|
| Self-coding tool generation | Loom generates new tools, skills, routers, services, and console views for itself within the `loom/` workspace |
| Self-learning loop | Execution evidence, skill outcomes, and audit results feed back into capability improvement via the meta-skill proposal workflow and knowledge store |
| Self-auditing | 4-gate independent verification (Critic, Challenger, Auditor, Success Auditor) on every self-generated artifact |
| Supervisor dashboard | Informational, ease-of-use dashboard for monitoring, approving, and steering self-coding work |
| External AI integrations | Project-scoped API keys (CLINE_API_KEY_1 and others) routed through loom-gateway only; never passed to agents as plaintext |
| Approval governance | Branch creation, source changes, and autonomy transitions require human approval |
| Component boundaries | Worktree file ownership enforcement; no cross-component file writes |

### Out of Scope

- Loom visual branding (explicitly excluded per Loom rules)
- External IDE integrations (all external communication via loom-mcp Streamable HTTP only)
- General-purpose AI platform features unrelated to Loom self-improvement
- Implementation before SRS and SVS approval


---

## 3. System Architecture

### 3.1 Component Boundaries (flat layout per RULES §12)

| Component | Responsibility | Owns |
|-----------|---------------|------|
| `loom-api` | Orchestrator, registry, scheduler, dispatcher, skill router, loop engine, approvals, RBAC, audit | `src/{lib,models,routers,services,scheduler,orchestrator,swarm,skills,credentials,workspace,git,knowledge,approvals,killswitch,containers,events,audit,rbac,system}` |
| `loom-mcp` | Streamable HTTP MCP server; tool groups as packages under `src/` | `src/{config,registry,lib,<toolgroup>}` |
| `loom-gateway` | Provider adapters, model router, SSRF guard, credential proxy, SSO | `src:{config,router,ssrf,providers,routers}` |
| `loom-agent` | Native agent harness; calls gateway and MCP with Session_Token only | `src:{config,loop,mcp_client,gateway_client}` |
| `loom-console` | Supervisor dashboard; vanilla ES modules, zero inline CSS | `src/{core,shell,ui,views}, css/, index.html` |
| `loom-common` | Shared config, logging, redaction, SSRF guard, structured exceptions | `src/loom_common/` |

No component may import another component's `src/`. `loom-common` is the only shared importable package.

### 3.2 Self-Coding Data Flow

```
Supervisor (dashboard) → loom-api (approval gate) → orchestrator (loop engine)
                              ↓
                      mission planner → task graph → swarm sizing
                              ↓
                      agent selection (13 SDLC roles) → worktree + sandbox
                              ↓
                      loom-agent calls loom-gateway + loom-mcp (Session_Token only)
                              ↓
                      generated artifact → 4-gate verification (Critic/Challenger/Auditor/Success Auditor)
                              ↓
                      evidence recorded → merge queue → knowledge store + skill outcomes
                              ↓
                      supervisor notified via SSE → dashboard updated
```

### 3.3 API Requirements

All API routes live under `routers/` (RULES §4.1). Every route has a summary and response schema. Responses use the shared envelope `{"data": ..., "error": ...}`.

New M11 API routes:

| Route | Method | Summary | Auth |
|-------|--------|---------|------|
| `/api/self-coding/tools/generate` | POST | Request a new self-coding tool/skill | Admin + Approval |
| `/api/self-coding/tools/{id}/verify` | POST | Trigger 4-gate verification on a generated tool | Admin |
| `/api/self-coding/skills/{id}/propose` | POST | Propose a meta-skill improvement from skill outcomes | Admin + Approval |
| `/api/self-coding/audit/report` | GET | Self-audit report (outputs, security, quality) | Admin/Viewer |
| `/api/self-coding/loop/start` | POST | Start autonomous self-improvement loop | Admin + Approval |
| `/api/self-coding/loop/status` | GET | Loop status and checkpoints | Admin/Viewer |


### 3.4 MCP Tool Requirements

All MCP tools live in `loom-mcp/src/` under one package per tool group. Every tool has a description and JSON schema (RULES §4.3, checked by `hygiene/check_mcp_docs.py`).

New M11 MCP tools (Streamable HTTP, Layer 1 API key scoped):

| Tool | Description | Scope |
|------|-------------|-------|
| `self-coding.generate_tool` | Generate a new Loom tool or skill from a natural-language objective | Project-scoped |
| `self-coding.verify_artifact` | Run 4-gate verification on a generated artifact | Project-scoped |
| `self-coding.audit_outputs` | Audit Loom's own outputs for quality and security | Project-scoped |
| `self-coding.propose_skill` | Propose a meta-skill from skill outcome evidence | Project-scoped |

Agents never receive provider API keys. They call loom-gateway and loom-mcp with a Session_Token only (RULES §5).

### 3.5 Data Requirements

Every project-owned table carries `project_id` (RULES §3). New M11 tables:

| Table | Purpose |
|-------|---------|
| `self_coding_tools` | Generated tools/skills: id, name, kind, source, generated_by, status, project_id, evidence_checksum, created_at |
| `self_audit_reports` | Self-audit results: id, scope, findings, risk_level, auditor, project_id, created_at |
| `four_gate_verdicts` | 4-gate verification results: id, artifact_id, gate, verdict, reasoning, reviewer, project_id, created_at |
| `skill_outcomes` (existing) | Extended with self-coding improvement flags |
| `meta_skill_proposals` | Pending skill improvements awaiting approval |

Schema changes go through Alembic migrations only (RULES §3). `create_all` is forbidden outside throwaway test databases.

### 3.6 Self-Learning Requirements

| ID | Requirement |
|----|-------------|
| SRS-LRN-01 | Every Task Attempt that activates one or more Skills writes a `skill_outcomes` row (Quality_Gate pass/fail, tokens, cost, retries) |
| SRS-LRN-02 | A meta-skill reads aggregated `skill_outcomes` evidence and proposes a pending `Skill_Version` |
| SRS-LRN-03 | Pending `Skill_Version` is never selected by `route_skills` until an operator Approval promotes it |
| SRS-LRN-04 | Knowledge store records repository findings, task findings, and consolidation; retrieval is project-scoped and truncated to token budget |
| SRS-LRN-05 | The autonomous loop engine supports `Manual`, `Assisted`, `Supervised_Autonomous`, and `Autonomous_Within_Policy` modes |

### 3.7 Self-Auditing Requirements

| ID | Requirement |
|----|-------------|
| SRS-AUD-01 | 4-gate verification on every self-generated artifact: Critic (design/correctness), Challenger (adversarial/edge-case), Auditor (stdout vs Integrity Mode), Success Auditor (end-to-end acceptance) |
| SRS-AUD-02 | Audit log is append-only; no code path updates or deletes audit rows (RULES §3) |
| SRS-AUD-03 | Self-audit report covers outputs, security posture, and task quality (BR-F3) |
| SRS-AUD-04 | Every approval decision (approver, time, reason) is recorded in audit |
| SRS-AUD-05 | 4-gate verification is independent: gates are executed by different roles/models than the implementer |


### 3.8 Dashboard Requirements

| ID | Requirement |
|----|-------------|
| SRS-DSH-01 | Command Center surface: portfolio health, active Missions, per-key Credential Cell spend/quota gauges, Parallel Agent Map, urgent Approval banner, global Kill Switch |
| SRS-DSH-02 | Project Autopilot surface: objective composer, Supervisor Steering, live Step Checklist, AI Chat & A2A Stream, Swarm Roster, Inter-Agent Message Board, Trajectory Timeline |
| SRS-DSH-03 | Approvals & Evidence surface: risk-tiered Human-in-the-Loop inbox, immutable Evidence Vault |
| SRS-DSH-04 | Governance & Cells surface: API Key Credential Cells, 5-Tier Rulebooks, Open Agent Skills, 13 SDLC Role Profiles, external loom-mcp scoped keys, Scheduler |
| SRS-DSH-05 | Zero inline CSS; uses `loom-console/css/` design tokens (RULES §12, skills/frontend-design-system/SKILL.md) |
| SRS-DSH-06 | Real-time authenticated SSE with `fetch()` and `Authorization: Bearer` headers; no native EventSource; no query-string tokens |

### 3.9 Integration Requirements

| ID | Requirement |
|----|-------------|
| SRS-INT-01 | External AI agent API keys are usable exclusively within this project (BR-F5) |
| SRS-INT-02 | Provider credentials resolved server-side by loom-gateway; agents/prompts never receive plaintext keys (RULES §5) |
| SRS-INT-03 | All external communication via loom-mcp Streamable HTTP only (RULES §5, ADR-011) |
| SRS-INT-04 | Outbound fetches use the shared SSRF guard in loom-common (RULES §5) |
| SRS-INT-05 | No Docker socket inside any sandbox; container access via CetusGuard proxy (RULES §5, ADR-012) |

### 3.10 Governance Requirements

| ID | Requirement |
|----|-------------|
| SRS-GOV-01 | Branch creation and source changes require approval (BR-F9) |
| SRS-GOV-02 | High-risk operations create a pending Approval, pause the workflow, publish a notification event |
| SRS-GOV-03 | Default 24-hour expiry aborts the operation |
| SRS-GOV-04 | Separation of duties: implementer cannot approve their own change |
| SRS-GOV-05 | Autonomy transitions (`autonomous=False` → `True`) require supervisor approval (BR-F10) |
| SRS-GOV-06 | Kill switch at agent, project, and platform scope; hot-path check rejects while active |


---

## 4. Non-Functional Requirements

| ID | Requirement |
|----|-------------|
| SRS-NF-01 | Execution capacity (host runner slots) > 0 before tasks can be dispatched (BR-NF1) |
| SRS-NF-02 | No premature code: implementation only after SRS and SVS approval (BR-NF2) |
| SRS-NF-03 | All work adheres to Loom rules (.agents/rules/) (BR-NF3) |
| SRS-NF-04 | Skills looked up before coding for every applicable project (BR-NF4) |
| SRS-NF-05 | Hygiene: 0 findings from `python -m hygiene.run_all` |
| SRS-NF-06 | SonarQube gate: zero new bugs/vulnerabilities/blockers, 80% coverage on new code, 3% max duplication, cognitive complexity ≤ 15 |
| SRS-NF-07 | Every public class/function has a docstring stating what it does |
| SRS-NF-08 | Plain hyphens only; no em-dash or en-dash in any tracked file |

---

## 5. Acceptance Criteria (M11 Definition of Done)

1. SRS approved by supervisor
2. SVS approved by supervisor
3. M11 missions decomposed into tasks with acceptance criteria and assigned to 13 SDLC roles
4. First self-coding task passes independent 4-gate verification
5. `python -m hygiene.run_all` reports 0 findings
6. Supervisor dashboard is usable and informational (all 4 surfaces render)
7. External AI integrations confirmed project-scoped only
8. Host runner capacity restored (> 0 slots)

---

## 6. Traceability

| BR ID | SRS Section | SVS Section | M11 Task |
|-------|-------------|-------------|----------|
| BR-F1 | §3.2, §3.3 | — | 11.1, 11.2 |
| BR-F2 | §3.6 | — | 11.4 |
| BR-F3 | §3.7 | §4 | 11.5 |
| BR-F4 | §3.8 | — | 11.3 |
| BR-F5 | §3.9 | §4.3 | 11.6 |
| BR-F6 | §1 | — | All |
| BR-F7 | §3.7 | §4.1 | 11.5 |
| BR-F8 | §3.1 | §4.2 | 11.7 |
| BR-F9 | §3.10 | §4.4 | 11.8 |
| BR-F10 | §3.10 | §4.5 | 11.9 |

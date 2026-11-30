# Requirements Document

## Introduction

Loom is a full in-place rebuild and rebrand of the existing legacy system (repository `ai-engineering-control-plane`) into a dashboard-first, multi-project autonomous engineering platform. A user creates a project, connects a Git repository, supplies AI provider credentials, selects an autonomy mode, states an objective, and Loom plans, executes, verifies, repairs and integrates the work through role-based agents running in isolated containers. The Loom dashboard is the primary engineering interface. No IDE is required.

This document defines business-level requirements. Each requirement has a unique identifier of the form `BR-<AREA>-NNN` shown in its heading, a user story, and EARS acceptance criteria. Requirements are implementation-agnostic. Technology selection (framework, workflow engine, vector store, front-end approach) is decided in the design phase. Where a technology is named below, it is named because the user fixed it as a binding decision (Postgres, Redis, Docker, MCP, Nemotron, Ollama, pgvector).

The source brief is `prompt.md` at the repository root (titled NexusForge there, renamed Loom). The earlier `conductor-rebuild` spec is history only and is not carried forward.

### Binding decisions

1. Product and service names: Loom, `loom-api`, `loom-console`, `loom-mcp`, `loom-gateway`, `loom-agent`, database `loom`. The old name appears only in CHANGELOG history.
2. Everything runs with `docker compose up`, including a sandbox image for agent execution.
3. Provider credentials are bound to agent pools, with capacity, rate limits and budget tracked per credential and failover on 429 and 5xx.
4. Sub-agents run inside a single agent, bounded by depth and budget, spawned over MCP.
5. MCP uses short-lived scoped per-agent session tokens and server-side project scope enforcement.
6. NVIDIA Nemotron via API serves the dashboard orchestrator and vision analysis. Local Ollama (qwen2.5) is the offline fallback. Any open-source local model may be used as a fallback. Providers are modular.
7. OneDev is a benchmark only. Loom has its own Git, Kanban board and authentication.
8. Postgres is the durable task registry. Redis holds leases, owner-checked locks, rate counters, pub/sub fan-out and the persisted kill switch.
9. A Loom `.agents/` rulebook governs agents and CI enforces hygiene.
10. Code is written originally. Open-source projects are inspiration only, with license and adopt/adapt/avoid decisions recorded.
11. Execution sandbox uses per-project worktrees, per-task branches and per-agent containers.
12. RBAC, risk-classified approvals, a global kill switch, audit log and cost tracking are backend-enforced.
13. The dashboard is vanilla JS ES modules with no build step unless design-phase research justifies otherwise.
14. The autonomous loop has ten phases and four autonomy modes with stopping conditions.
15. Each project has isolated knowledge and memory.

### Known legacy system defects the requirements must prevent

| ID | Legacy system defect | Preventing requirements |
|----|------------------|-------------------------|
| D-01 | IDE tasks consume two attempts | BR-REG-001 |
| D-02 | Cancelling a run strands its task | BR-REG-001 |
| D-03 | Failed tasks prevent mission completion | BR-ORCH-001 |
| D-04 | Mission cancel during planning is overwritten | BR-ORCH-001, BR-WF-001 |
| D-05 | Subtasks deadlock on parent file overlap | BR-REG-001 |
| D-06 | Unauthenticated MCP with self-asserted agent ids | BR-MCP-001 |
| D-07 | Shared operator token, default tokens in config | BR-RBAC-001, BR-SEC-001 |
| D-08 | Unvalidated project mount path | BR-WS-002 |
| D-09 | Agents run with auto-approve directly on host repos | BR-SBX-001 |
| D-10 | Migrations use create_all | BR-DATA-001 |
| D-11 | Single-process in-memory event hub | BR-OBS-001 |
| D-12 | Scheduler marker reclaimable after 1800 s while inference can run 3600 s | BR-SCHED-001 |
| D-13 | Console actions that error on success | BR-UI-001 |

## Glossary

- **Loom**: The platform defined by this document.
- **Loom_API**: The control plane service (`loom-api`) that owns projects, users, policies, registry, scheduling and audit.
- **Loom_Console**: The web dashboard (`loom-console`).
- **Loom_MCP**: The MCP server (`loom-mcp`) through which agents call platform tools.
- **Loom_Gateway**: The AI gateway (`loom-gateway`) that routes model calls to providers.
- **Loom_Agent**: The agent runtime (`loom-agent`) that executes a task inside a sandbox container.
- **Operator**: A human user of the dashboard, holding one or more roles.
- **Project**: An isolated unit of work with its own repository, workspace, tasks, knowledge, agents, budgets and policies.
- **Workspace**: The per-project execution environment configuration, including clone, worktrees, container profiles and limits.
- **Execution_Profile**: A configurable workspace definition (image, CPU, memory, disk, egress policy, tools).
- **Sandbox**: A container created for one agent, mounting only that agent's worktree.
- **Worktree**: A Git working directory belonging to exactly one task branch.
- **Task_Registry**: The Postgres-backed durable store of tasks, dependencies, claims, attempts and evidence.
- **Task**: A unit of work in the Task_Registry with a status, acceptance criteria and evidence.
- **Attempt**: One execution try of a Task by one agent.
- **Claim**: An exclusive, time-limited right of one agent to work a Task, backed by a Lease.
- **Lease**: A time-limited ownership record held in Redis, renewed by heartbeat.
- **Owner_Checked_Lock**: A Redis lock whose release or renewal succeeds only for the holder token that acquired it.
- **Mission**: An operator objective that the orchestrator decomposes into Tasks.
- **Orchestrator**: The component that plans, decomposes, assigns, supervises and replans a Mission. It exists at global and per-project levels.
- **Agent**: A role-based worker that executes Tasks using a model and tools.
- **Agent_Role**: A configurable definition (responsibilities, restrictions, tools, model preferences, limits, outputs, quality criteria).
- **Agent_Pool**: A named set of agents sharing one or more Credentials.
- **Sub_Agent**: An agent spawned by another agent over MCP, attributed to and rolled up into the parent.
- **Swarm**: The set of agents active for one Mission.
- **Credential**: A provider API key or endpoint configuration, encrypted at rest.
- **Credential_Headroom**: Remaining request, token and budget capacity of a Credential in the current window, as tracked by Loom.
- **Provider**: A model backend (openai, anthropic, gemini, openrouter, nvidia, openai-compatible, ollama).
- **Model_Registry**: The catalogue of models and their recorded capabilities.
- **Session_Token**: A short-lived token issued by Loom_API to one agent attempt for MCP access, scoped to one project and one set of tools.
- **Approval**: A recorded human decision on a risk-classified operation.
- **Risk_Class**: Low, Medium or High classification of an operation.
- **Kill_Switch**: The persisted global, project or agent stop control.
- **Autonomy_Mode**: Manual, Assisted, Supervised_Autonomous or Autonomous_Within_Policy.
- **Quality_Gate**: An independent verification step whose result is stored as evidence.
- **Verifier**: An agent or deterministic pipeline that is independent of the implementing agent, using a different credential or model, or tests only.
- **Evidence**: Stored artifacts proving a Task result (test output, diffs, screenshots, logs).
- **Knowledge_Store**: The per-project memory (structured records, full-text index, pgvector embeddings).
- **Screenshot_Asset**: An image stored as a project asset with metadata and links.
- **Audit_Log**: An append-only record of security-relevant and state-changing actions.
- **Rulebook**: The `.agents/` directory of governance documents.
- **Hygiene_CI**: The CI jobs that enforce Rulebook rules.
- **Measured_Latency**: For any "within N seconds" criterion, the elapsed wall-clock time from the moment Loom_API receives the triggering request (or the trigger event timestamp) to the moment the last required effect is observed by an external test harness through the public API, Redis state or container runtime. The 95th percentile over at least 20 runs on the reference deployment must meet N.
- **Reference_Deployment**: A single host with 8 CPU cores, 32 GB RAM and 100 GB SSD running the full Docker Compose stack.
- **Skill**: A directory in the Open Agent Skills format (one `SKILL.md` with YAML frontmatter `name`, `description`, and optional `license`, `compatibility`, `metadata`, `allowed-tools`, plus a Markdown body and optional `scripts/`, `references/`, `assets/` subfolders) that teaches an agent a reusable procedure.
- **Skill_Registry**: The Loom_API component that imports, validates, versions and stores Skills.
- **Skill_Version**: One immutable, checksummed revision of a Skill's frontmatter, body and resources.
- **Model_Preset**: A named, versioned binding of Agent_Role, model/Credential route, default Skill set and token budget, scoped globally or to one project.
- **Skill_Activation**: A recorded decision by the Orchestrator to load a specific Skill_Version for a specific Attempt.
- **Skill_Outcome**: Recorded per-Skill-Activation result data (Quality_Gate pass or fail, tokens consumed, cost, retry count) used for routing and effectiveness learning.
- **Progressive_Disclosure**: The three-level Skill loading pattern: name and description (metadata) available for routing over every enabled Skill, full body loaded only for an activated Skill, and `references/`/`assets/`/`scripts/` content loaded only on explicit request one level deep.
- **Skill_Router**: The Orchestrator function that selects which Skills, and how many, to activate for a given Task and agent.

## Requirements

### Requirement 1: [BR-PLAT-001] Rebrand and naming

**User Story:** As a product owner, I want the platform to carry the Loom name everywhere, so that the legacy system identity does not leak into the product.

#### Acceptance Criteria

1. THE Loom repository SHALL name its services `loom-api`, `loom-console`, `loom-mcp`, `loom-gateway` and `loom-agent`, and its Postgres database `loom`.
2. WHEN a case-insensitive search for the legacy system's product name is run over all tracked files except CHANGELOG history, THE Hygiene_CI SHALL report zero matches.
3. THE Loom_Console SHALL display the name Loom in the page title, header and login screen.
4. WHEN an existing legacy system database is present, THE migration tooling SHALL migrate it to the `loom` database with row counts of projects, tasks and users equal before and after migration.
5. IF a legacy environment variable with the legacy system's prefix is detected at startup, THEN THE Loom_API SHALL log a deprecation warning naming the replacement `LOOM_` variable and continue to start.

### Requirement 2: [BR-DOCK-001] One-command Docker deployment

**User Story:** As an operator, I want to start the whole platform with one command, so that setup needs no manual installation.

#### Acceptance Criteria

1. WHEN `docker compose up` is run on a host with Docker and a populated `.env` file, THE Loom stack SHALL start Postgres, Redis, Loom_API, Loom_Console, Loom_MCP, Loom_Gateway and the scheduler.
2. WHEN the stack has started on the Reference_Deployment, THE Loom_API health endpoint SHALL report healthy within 120 seconds.
3. THE Loom stack SHALL include a buildable sandbox image used for Loom_Agent execution.
4. THE Loom stack SHALL declare health checks for every long-running service and start dependent services only after their dependencies report healthy.
5. IF a required environment variable is missing or equals a documented insecure default, THEN THE Loom_API SHALL refuse to start and print the name of the variable.
6. WHEN `docker compose down` is run without the volume removal flag, THE Loom stack SHALL retain Postgres data, Redis persisted state and project worktrees.
7. THE Loom stack SHALL publish no database or cache port to the host by default.

### Requirement 3: [BR-PROJ-001] Multi-project isolation

**User Story:** As an operator, I want every project isolated from every other project, so that agents and data never cross project boundaries.

#### Acceptance Criteria

1. THE Loom_API SHALL assign every project-owned record (tasks, assets, knowledge, runs, messages, credentials bindings) a project identifier and reject cross-project references.
2. WHEN a request carries an identity that lacks membership in the target project, THE Loom_API SHALL return an authorization error and write an Audit_Log entry.
3. THE Loom_API SHALL give each project its own repository clone, worktree root, container network, environment variables, Knowledge_Store partition, board and budget.
4. WHEN two projects run agents concurrently, THE Loom stack SHALL show in an automated test that no file written under one project's worktree root is readable from the other project's Sandbox.
5. WHEN a project is archived, THE Loom_API SHALL stop its agents and containers within 30 seconds (Measured_Latency) and retain its data.
6. WHEN a project is deleted, THE Loom_API SHALL require a High-risk Approval and remove its worktrees, containers and volumes, and retain its Audit_Log entries.

### Requirement 4: [BR-WS-001] Workspace configuration and profiles

**User Story:** As an operator, I want configurable workspace profiles per project, so that different work types get suitable environments.

#### Acceptance Criteria

1. THE Loom_API SHALL let an operator define Execution_Profiles with image, CPU limit, memory limit, disk limit, egress policy, environment variables and tool set.
2. THE Loom_API SHALL ship at least these editable example profiles: research, general development, full-stack, heavy build and test, browser automation, documentation.
3. WHERE a project selects a remote Docker host, THE Loom_API SHALL run that project's containers on that host and apply the same isolation rules.
4. WHEN a profile is changed, THE Loom_API SHALL apply the change to containers created afterward and leave running containers unchanged until restarted.
5. THE Loom_API SHALL store each project's workspace configuration as versioned records and retain the previous 10 versions.

### Requirement 5: [BR-WS-002] Mount path and filesystem validation

**User Story:** As a security owner, I want all host paths validated, so that no project can mount or read arbitrary host locations.

#### Acceptance Criteria

1. WHEN a project path is submitted, THE Loom_API SHALL resolve symlinks and require the resolved path to lie inside the configured Loom workspace root.
2. IF a submitted path resolves outside the workspace root or contains a parent traversal segment, THEN THE Loom_API SHALL reject it with a structured validation error.
3. THE Loom_API SHALL refuse to mount the Docker socket, the host root, the home directory or any other project's directory into a Sandbox.
4. WHEN a repository is connected by URL, THE Loom_API SHALL clone it into the project's managed directory, and SHALL NOT bind-mount any other host path.
5. FOR ALL submitted path strings, validation SHALL return the same accept or reject decision on repeated evaluation (idempotence property).

### Requirement 6: [BR-CTR-001] Container lifecycle management

**User Story:** As an operator, I want full container lifecycle control from the dashboard, so that I can run and inspect project environments without a shell on the host.

#### Acceptance Criteria

1. THE Loom_API SHALL support create, start, stop, restart, pause, destroy, rebuild and inspect operations on project containers.
2. WHEN a container is created, THE Loom_API SHALL apply the CPU, memory and disk limits of its Execution_Profile and expose the effective values through inspect.
3. THE Loom_Console SHALL stream container logs and display CPU, memory, disk and port usage refreshed at least every 5 seconds.
4. WHEN a container health check fails 3 consecutive times, THE Loom_API SHALL restart it and record an event, and SHALL leave the control plane running.
5. IF a project container exits unexpectedly while holding a Claim, THEN THE Loom_API SHALL release the Claim and return the Task to ready within 60 seconds (Measured_Latency).
6. WHERE container pooling is enabled for a profile, THE Loom_API SHALL reuse warm containers only within the same project and reset their worktree mount before reuse.
7. WHEN a port, volume or network is configured, THE Loom_API SHALL validate it against project policy and reject conflicts with other projects.

### Requirement 7: [BR-SBX-001] Execution sandbox

**User Story:** As a security owner, I want every agent to run in a bounded container on its own worktree, so that agents cannot damage hosts or other work.

#### Acceptance Criteria

1. WHEN a Claim is granted, THE Loom_API SHALL create a Worktree on a new per-task branch and a Sandbox that mounts only that Worktree.
2. THE Sandbox SHALL run as a non-root user with CPU, memory and process-count limits and a read-only root filesystem except the Worktree and a temporary directory.
3. THE Sandbox SHALL apply the egress policy of its Execution_Profile, with default deny except the Loom_Gateway, Loom_MCP and listed package mirrors.
4. IF an agent process tries to read or write a path outside its Worktree and temporary directory, THEN THE Sandbox SHALL deny the operation.
5. THE Loom_Agent SHALL run under the tool permission set of its Agent_Role and SHALL NOT run with auto-approve against a host repository.
6. WHEN an Attempt ends, THE Loom_API SHALL destroy the Sandbox or return it to a pool after reset, and retain logs and Evidence.
7. WHEN a Sandbox exceeds its memory limit, THE Sandbox SHALL terminate the process, and THE Loom_API SHALL record an out-of-memory Attempt failure with the limit and peak usage.

### Requirement 8: [BR-REG-001] Durable task registry

**User Story:** As an operator, I want a durable registry of all tasks, so that work survives restarts and later work runs as claimable registry tasks.

#### Acceptance Criteria

1. THE Task_Registry SHALL persist every Task with id, project, parent, status, role, priority, dependencies, file scope, acceptance criteria, attempts, budget and Evidence references in Postgres.
2. THE Task_Registry SHALL enforce the status set: backlog, ready, claimed, running, blocked, in_review, verifying, done, failed, cancelled.
3. WHEN an Attempt ends for a reason attributable to the platform or an IDE or external tool failure, THE Task_Registry SHALL NOT count it against the Task's retry limit.
4. WHEN a run is cancelled, THE Task_Registry SHALL set the associated Task to cancelled or ready, per the cancel request, within 5 seconds (Measured_Latency), and SHALL leave no Task in claimed or running without a live Lease.
5. WHEN two agents request a Claim on the same Task concurrently, THE Task_Registry SHALL grant exactly one Claim.
6. WHEN a parent Task and its subtask declare overlapping file scope, THE Task_Registry SHALL schedule them without deadlock by treating parent scope as inherited and sibling overlap as a serialized dependency.
7. FOR ALL sequences of valid Task transitions, THE Task_Registry SHALL keep the invariant that a Task in done has all required acceptance criteria evidenced (invariant property).
8. THE Task_Registry SHALL expose Tasks to role-based agents so that each agent may claim only Tasks whose role and project it is permitted to serve.

### Requirement 9: [BR-LOCK-001] Leases, locks and Redis state

**User Story:** As a platform engineer, I want ownership coordination in Redis with safe semantics, so that agents never conflict or hold stale ownership.

#### Acceptance Criteria

1. THE Loom_API SHALL store Leases and locks in Redis with a time-to-live and a unique holder token.
2. WHEN a holder renews or releases a lock, THE Loom_API SHALL perform the check and change atomically and SHALL succeed only if the supplied token matches.
3. IF a holder does not heartbeat within the Lease interval, THEN THE Loom_API SHALL expire the Lease and reclaim the Task within one Lease interval plus 10 seconds (Measured_Latency).
4. THE Loom_API SHALL keep per-Credential rate counters in Redis using sliding windows.
5. THE Loom_API SHALL publish event fan-out through Redis pub/sub so that any Loom_API instance can deliver events to any connected client.
6. WHEN Redis restarts, THE Loom_API SHALL rebuild Leases from the Task_Registry and persisted kill switch state within 60 seconds and SHALL fail closed on dispatch until rebuilt.

### Requirement 10: [BR-WF-001] Durable and resumable workflows

**User Story:** As an operator, I want workflows that resume after crashes and bound their retries, so that long runs do not lose progress or loop forever.

#### Acceptance Criteria

1. THE Loom_API SHALL persist a workflow checkpoint at the end of every phase and every Task state change.
2. WHEN a Loom service restarts, THE Loom_API SHALL resume each interrupted workflow from its last checkpoint within 120 seconds (Measured_Latency) without repeating completed steps.
3. THE Loom_API SHALL apply a bounded retry policy per Task with a default of 3 counted attempts and exponential backoff, configurable per project.
4. WHEN a workflow reaches an approval step, THE Loom_API SHALL pause it, persist the pause, and resume only after a recorded Approval.
5. WHEN a workflow is cancelled, THE Loom_API SHALL stop in-flight Attempts, release Claims, and mark the workflow cancelled, and SHALL NOT allow a later planner write to override the cancelled state.
6. FOR ALL workflows, replaying a completed step from its checkpoint SHALL produce no additional side effects (idempotence property).

### Requirement 11: [BR-SCHED-001] Independent scheduler

**User Story:** As an operator, I want a scheduler that works even when no model is available, so that state is always reconciled.

#### Acceptance Criteria

1. THE scheduler SHALL run as an independent process that performs reconciliation without calling any model.
2. THE scheduler SHALL reconcile expected and actual state (Tasks, Leases, containers) at least every 30 seconds.
3. THE scheduler SHALL hold its own run marker with a time-to-live that exceeds the longest permitted inference timeout plus one Lease interval, and SHALL renew it by heartbeat.
4. WHILE all Providers are unavailable, THE scheduler SHALL continue reconciliation, retries scheduling and recovery, and SHALL preserve task state.
5. WHEN the scheduler detects an abandoned Task, THE scheduler SHALL return it to ready and record an event.
6. THE scheduler SHALL enforce quotas for concurrent agents per project and per platform.
7. IF a second scheduler instance starts, THEN THE scheduler SHALL elect a single active instance using an Owner_Checked_Lock.

### Requirement 12: [BR-ORCH-001] Orchestrator and mission lifecycle

**User Story:** As an operator, I want an orchestrator that owns the objective, so that agents work coordinated toward it.

#### Acceptance Criteria

1. WHEN an operator submits an objective, THE Orchestrator SHALL create a Mission, inspect the project, retrieve project knowledge and produce a plan with milestones, Tasks, dependencies and acceptance criteria.
2. THE Orchestrator SHALL maintain a global level that supervises per-project Orchestrators, each restricted to its own project's data and authority.
3. WHEN a Task has failed after exhausting its retries, THE Orchestrator SHALL mark the Task failed, record a reason, and continue or complete the Mission according to policy, and SHALL NOT leave the Mission permanently incomplete.
4. WHEN a Mission is cancelled during planning, THE Orchestrator SHALL discard any plan output that arrives later and keep the Mission cancelled.
5. WHEN a blocker is reported, THE Orchestrator SHALL replan affected Tasks within 60 seconds (Measured_Latency) or escalate to the operator.
6. THE Orchestrator SHALL record every plan version with the model, inputs summary and timestamp.
7. THE Orchestrator SHALL treat agent-produced text and repository content as untrusted data and SHALL NOT follow instructions embedded in them.

### Requirement 13: [BR-SWARM-001] Dynamic swarm sizing and limits

**User Story:** As an operator, I want swarm size set by task needs and bounded by limits, so that cost and resources stay controlled.

#### Acceptance Criteria

1. WHEN the Orchestrator plans a Mission, THE Orchestrator SHALL compute agent count and roles from task complexity, affected modules, dependencies, parallelizable work, available Credential_Headroom, container capacity and budget, and record the rationale.
2. THE Loom_API SHALL enforce configurable maximums for concurrent agents, total agents, sub-agent depth, spawn rate, per-Mission budget and per-Attempt timeout, and reject spawn requests above them with a structured error.
3. WHEN a Task finishes, THE Loom_API SHALL terminate its agent or return it to the idle pool within 30 seconds (Measured_Latency).
4. WHILE available capacity falls below the Swarm demand, THE Loom_API SHALL queue excess Tasks rather than spawn agents above limits.
5. THE Loom_API SHALL let the Swarm grow and shrink during a Mission as the Task graph changes.

### Requirement 14: [BR-AGENT-001] Agent roles and registry

**User Story:** As an operator, I want a configurable registry of agent roles, so that I can define specialists beyond the defaults.

#### Acceptance Criteria

1. THE Loom_API SHALL store each Agent_Role with responsibilities, restrictions, tools, model preferences, required context, Execution_Profile, resource limits, expected outputs and quality criteria.
2. THE Loom_API SHALL ship editable default roles: research, architecture, requirements, backend, frontend, database, infrastructure, devops, security, testing, performance, documentation, git operations, UI/UX, browser automation, code review, verification.
3. WHEN an operator creates a custom role, THE Loom_API SHALL validate it against the role schema and make it available for assignment on the next dispatch.
4. THE Loom_API SHALL restrict each agent to the tools listed in its role and reject calls to other tools.
5. THE Loom_Console SHALL show each agent's identity, role, project, current Task, status, model, Credential label, container, duration, tokens, resource usage, recent actions, blockers and tool calls.

### Requirement 15: [BR-MSG-001] Agent communication and handoff

**User Story:** As an orchestrator, I want structured agent messages, so that coordination is traceable and not free-form chat.

#### Acceptance Criteria

1. THE Loom_API SHALL define typed messages for assignment, progress, finding, question, blocker, dependency, handoff, review request, approval request, completion and failure.
2. WHEN an agent sends a message, THE Loom_API SHALL validate it against its type schema and store it with sender, project, Task and timestamp.
3. IF a message fails validation, THEN THE Loom_API SHALL reject it with a structured error that names the failing fields.
4. THE Loom_Console SHALL show the message trail of a Task in time order.
5. WHEN two agents propose changes to overlapping file scope, THE Loom_API SHALL serialize them through the Task dependency mechanism and record the conflict resolution.

### Requirement 16: [BR-CRED-001] Credential pools and segregation

**User Story:** As an operator, I want API keys bound to agent pools with tracked capacity, so that load and spend are controlled per key.

#### Acceptance Criteria

1. THE Loom_API SHALL store each Credential encrypted at rest and SHALL return only a masked form (last 4 characters) in API responses, logs, events and Audit_Log entries.
2. THE Loom_API SHALL bind each Credential to one or more Agent_Pools and record per-Credential request limit, token limit and budget.
3. THE Loom_API SHALL track per-Credential usage (requests, tokens, cost) in real time.
4. WHEN the dispatcher assigns work, THE Loom_API SHALL select only a Credential in the agent's pool with Credential_Headroom remaining.
5. WHEN a provider call returns HTTP 429 or a 5xx status, THE Loom_Gateway SHALL fail over to another eligible Credential in the pool within 2 seconds (Measured_Latency) and record the failover event.
6. IF no Credential in the pool has headroom, THEN THE Loom_API SHALL queue the Task and notify the operator, and SHALL NOT use a Credential outside the pool.
7. WHEN a Credential is rotated or revoked, THE Loom_API SHALL apply the change to new calls within 10 seconds (Measured_Latency) and keep prior usage history.
8. THE Loom_API SHALL NOT include any plaintext Credential in the dashboard, agent-visible environment, prompt, tool result or log.

### Requirement 17: [BR-SUB-001] Sub-agents

**User Story:** As an agent, I want to spawn bounded sub-agents, so that I can parallelize my own work without escaping limits.

#### Acceptance Criteria

1. WHEN an agent calls the spawn tool over MCP, THE Loom_MCP SHALL create a Sub_Agent only if the parent's remaining depth, budget and spawn-rate limits allow it.
2. THE Loom_API SHALL set a default maximum Sub_Agent depth of 2 and allow a lower or higher configured value per project up to 4.
3. THE Loom_API SHALL attribute every Sub_Agent action, token and cost to the Sub_Agent and roll the totals up into its parent and Mission.
4. WHERE a spawn request names a different Credential, THE Loom_API SHALL allow it only if that Credential belongs to a pool permitted for the parent's project.
5. WHEN a parent agent ends or is stopped, THE Loom_API SHALL stop its Sub_Agents within 10 seconds (Measured_Latency).
6. IF a spawn request exceeds depth, budget or rate limits, THEN THE Loom_MCP SHALL return a structured error with the exceeded limit and its value.
7. THE Sub_Agent SHALL receive a Session_Token scoped to a subset of its parent's project and tools.

### Requirement 18: [BR-MCP-001] MCP server design

**User Story:** As an agent developer, I want a secure, well-structured MCP server, so that agents get the right tools with no spoofing.

#### Acceptance Criteria

1. THE Loom_MCP SHALL reject every request that lacks a valid Session_Token.
2. THE Loom_MCP SHALL derive agent identity, project and Task from the Session_Token and SHALL ignore or reject any agent id supplied in a request body.
3. THE Loom_API SHALL issue a Session_Token per Attempt with a lifetime no longer than the Attempt timeout, limited to one project and to the tools of the agent's role.
4. WHEN an Attempt ends or an agent is stopped, THE Loom_API SHALL revoke its Session_Token within 5 seconds (Measured_Latency).
5. THE Loom_MCP SHALL enforce project scope on the server side for every tool call, so that arguments naming another project's resources are rejected.
6. THE Loom_MCP SHALL group tools into named groups (for example tasks, board, knowledge, git, files, spawn, messages) and expose only the groups allowed to the caller.
7. IF a tool call fails, THEN THE Loom_MCP SHALL return a structured error containing a stable code, a human-readable message, the failing parameter and a retryable flag.
8. THE Loom_API SHALL generate MCP tool documentation from the tool definitions and fail the build if any tool lacks a description or schema.

### Requirement 19: [BR-MODEL-001] Model provider modularity and routing

**User Story:** As an operator, I want modular providers and per-role routing, so that each task uses a suitable model and local fallback keeps work going.

#### Acceptance Criteria

1. THE Loom_Gateway SHALL support providers openai, anthropic, gemini, openrouter, nvidia, openai-compatible and ollama behind one provider interface, with no provider-specific logic outside provider modules.
2. THE Loom_API SHALL route the dashboard orchestrator and screenshot/vision analysis to NVIDIA Nemotron via API by default when a nvidia Credential is configured.
3. IF the preferred provider is unavailable or unconfigured, THEN THE Loom_Gateway SHALL fall back to local Ollama running qwen2.5 and record the fallback.
4. WHERE an operator configures another open-source local model, THE Loom_Gateway SHALL accept it as a fallback target.
5. THE Loom_API SHALL record in the Model_Registry, per model, provider, identifier, context window, tool-calling support, structured-output support, vision support, price where known and local or remote execution, and SHALL NOT record capabilities that are unverified.
6. THE Loom_Gateway SHALL apply routing by role, project preference, budget, context length and model health.
7. THE Loom_Gateway SHALL operate without any external provider when Ollama is available locally.
8. WHEN a model health check fails 3 consecutive times, THE Loom_Gateway SHALL mark the model unhealthy and exclude it from routing until a check succeeds.
9. THE Loom_Gateway SHALL record tokens, latency and cost for every call, attributed to project, Task, agent and Credential.

### Requirement 20: [BR-LOOP-001] Autonomous development loop

**User Story:** As an operator, I want a persistent, bounded autonomous loop, so that Loom can keep improving a project within my policy.

#### Acceptance Criteria

1. THE Orchestrator SHALL execute the phases understand, research, requirements, plan, execute, verify, repair, integrate, evaluate and continue, persisting a checkpoint per phase.
2. THE Loom_API SHALL provide Autonomy_Modes Manual, Assisted, Supervised_Autonomous and Autonomous_Within_Policy, selectable per project.
3. WHILE the mode is Manual, THE Orchestrator SHALL start no phase without an explicit operator action.
4. WHILE the mode is Supervised_Autonomous, THE Orchestrator SHALL pause for Approval at every Medium and High-risk step.
5. WHILE the mode is Autonomous_Within_Policy, THE Orchestrator SHALL pause only for High-risk steps and for any step outside the configured policy.
6. WHEN a stopping condition occurs (budget exhausted, iteration limit reached, no measurable progress over the configured number of iterations, repeated failure threshold, kill switch), THE Orchestrator SHALL stop the loop and escalate to the operator with a summary.
7. WHEN the Evaluate phase finds no remaining accepted requirements, THE Orchestrator SHALL end the loop with a completion report.

### Requirement 21: [BR-VER-001] Independent verification and evidence

**User Story:** As an operator, I want work verified independently with stored evidence, so that agent claims alone never close a task.

#### Acceptance Criteria

1. THE Task_Registry SHALL move a Task to done only after every required acceptance criterion has linked Evidence.
2. WHEN a Task needs verification, THE Loom_API SHALL assign a Verifier that uses a different Credential or model than the implementing agent, or a deterministic test pipeline.
3. THE Loom_API SHALL run applicable Quality_Gates for a change: unit, integration, end-to-end, static analysis, type check, security check, build and runtime validation.
4. IF a Quality_Gate fails, THEN THE Orchestrator SHALL create a repair Task linked to the failure Evidence and return the original Task to in_review.
5. THE Loom_API SHALL store Evidence with checksum, creator, timestamp and Task link.
6. THE Loom_Console SHALL show the Evidence list and gate results on each Task.

### Requirement 22: [BR-KAN-001] Kanban control surface

**User Story:** As an operator, I want the board to be the live control surface, so that I can steer the autonomous system through it.

#### Acceptance Criteria

1. THE Loom_Console SHALL render a per-project Kanban board whose columns map to Task statuses and may be customized with labels and priorities.
2. THE Loom_Console SHALL support dependencies, subtasks, milestones, epics, agent and human assignees, due dates, acceptance criteria, attachments, Screenshot_Asset links, Git links and review history on every Task.
3. WHEN a Task changes state, THE Loom_Console SHALL show the change on open boards within 2 seconds (Measured_Latency).
4. WHEN an operator drags a Task to a column, THE Loom_API SHALL apply the transition only if it is valid, and return a structured error otherwise.
5. THE Loom_MCP SHALL allow agents to create, update, decompose and complete Tasks only within their Session_Token scope.
6. THE Loom_Console SHALL display backlog, sprint, blocked, review, approval and testing states and Task history.

### Requirement 23: [BR-GIT-001] Git management

**User Story:** As an operator, I want complete Git workflows in the dashboard, so that no external Git client is needed.

#### Acceptance Criteria

1. THE Loom_API SHALL support connecting a repository by URL with credentials stored as masked Credentials.
2. THE Loom_Console SHALL show repository status, branches, commits, diffs, file changes, releases and conflicts.
3. THE Loom_API SHALL support stage, commit, pull, push, merge, branch create and delete, and rollback operations.
4. WHEN an agent commits, THE Loom_API SHALL record the agent, Task and Attempt as commit attribution.
5. IF a merge would overwrite unrelated changes or conflicts, THEN THE Loom_API SHALL stop the merge, mark the Task blocked and report the conflicting files, and SHALL NOT overwrite them silently.
6. WHERE a Git provider supports pull requests, THE Loom_API SHALL create and track pull requests and reviews for task branches.
7. WHEN a rollback is requested, THE Loom_API SHALL create a revert commit and require Approval according to the project's policy.
8. THE Loom_API SHALL provide its own Git and board features and SHALL NOT depend on OneDev or any other external forge product.

### Requirement 24: [BR-TERM-001] Terminal and file browser

**User Story:** As an operator, I want terminals and files scoped to the right container, so that I never act on the wrong project.

#### Acceptance Criteria

1. THE Loom_Console SHALL provide multiple persistent terminal sessions per project, each attached to a selected container and working directory.
2. WHEN an operator opens a terminal, THE Loom_API SHALL show the project and container name in the terminal header and bind the session to that container only.
3. WHEN the browser disconnects, THE Loom_API SHALL keep the terminal session for at least 10 minutes and replay buffered output on reconnect.
4. THE Loom_API SHALL stream terminal output and keep command history per session.
5. THE Loom_Console SHALL provide a file browser and viewer limited to the project's worktrees, applying the same path validation as BR-WS-002.
6. WHEN an operator terminates a session, THE Loom_API SHALL close its process within 5 seconds (Measured_Latency).
7. THE Loom_API SHALL write an Audit_Log entry for every terminal session opened and for every write operation through the file browser.

### Requirement 25: [BR-SHOT-001] Screenshot intelligence

**User Story:** As an operator, I want screenshots to be first-class assets that become tasks, so that visual issues turn into verified work.

#### Acceptance Criteria

1. THE Loom_API SHALL store Screenshot_Assets per project in collections with upload source, timestamp, linked Task, annotations and history.
2. WHEN an operator selects a screenshot and requests analysis, THE Loom_Gateway SHALL send it to the vision-capable routed model and return findings.
3. WHEN findings are returned, THE Loom_Console SHALL let the operator convert each finding into a Task with visual acceptance criteria.
4. THE Loom_API SHALL support before and after comparison of two Screenshot_Assets with a pixel difference ratio and a highlighted difference image.
5. WHEN an agent attaches a screenshot as Evidence, THE Loom_API SHALL link it to the Task and Attempt.
6. IF no vision-capable model is available, THEN THE Loom_API SHALL return a structured error stating that analysis is unavailable, and SHALL keep the asset stored.

### Requirement 26: [BR-MEM-001] Knowledge and memory

**User Story:** As an orchestrator, I want per-project memory, so that agents receive relevant context without loading everything.

#### Acceptance Criteria

1. THE Knowledge_Store SHALL hold structured records, a full-text index and pgvector embeddings, partitioned by project.
2. THE Loom_API SHALL index each project's repository, documents, decisions, findings, defects and test results.
3. WHEN an agent requests context, THE Loom_API SHALL return the top results within the agent's token budget from that agent's project only.
4. FOR ALL retrieval queries issued under project A, THE Knowledge_Store SHALL return zero records owned by project B (isolation property).
5. WHEN a Task completes, THE Loom_API SHALL write its findings to the Knowledge_Store with source Task and timestamp.
6. THE Loom_API SHALL support memory consolidation that merges duplicate records and retains source links.
7. WHEN repository content changes, THE Loom_API SHALL update the index of changed files within 120 seconds (Measured_Latency).

### Requirement 27: [BR-RBAC-001] Authentication and RBAC

**User Story:** As a security owner, I want per-user identities and backend-enforced roles, so that no shared token controls the platform.

#### Acceptance Criteria

1. THE Loom_API SHALL authenticate each operator with an individual account and session, and SHALL NOT use a single shared operator token.
2. THE Loom_API SHALL enforce roles (at least owner, admin, maintainer, viewer) and per-project membership in the backend for every endpoint.
3. IF a request lacks authorization for the action, THEN THE Loom_API SHALL return an authorization error and write an Audit_Log entry.
4. THE Loom_API SHALL store passwords with a salted adaptive hash and issue sessions that expire after a configurable idle time (default 30 minutes) and absolute time (default 12 hours).
5. THE Loom_Console SHALL hide controls the user's role cannot use, and the backend SHALL still deny the actions.
6. FOR ALL endpoints, an automated test SHALL confirm that an unauthenticated call is rejected.

### Requirement 28: [BR-SEC-001] Secrets and security hygiene

**User Story:** As a security owner, I want secrets handled safely and no insecure defaults, so that the platform is safe to run.

#### Acceptance Criteria

1. THE Loom_API SHALL refuse to start with default or empty values for signing keys, encryption keys and administrative secrets.
2. THE Loom_API SHALL encrypt stored Credentials and Git tokens with a key held outside the database and support key rotation without data loss.
3. THE Loom_Gateway and Loom_API SHALL redact Credentials and tokens from logs, events and error messages.
4. WHEN a secret-bearing value is returned by an API, THE Loom_API SHALL mask it.
5. THE repository SHALL contain no committed secrets, and THE Hygiene_CI SHALL run a secret scan that fails on a finding.
6. THE Loom_API SHALL support scoped credentials so that an agent receives only the credentials its Task requires, and never a provider API key directly.

### Requirement 29: [BR-INJ-001] Prompt injection, SSRF and untrusted content

**User Story:** As a security owner, I want untrusted content contained, so that repositories, web pages and agent text cannot take control.

#### Acceptance Criteria

1. THE Loom_Agent SHALL mark repository content, web content and tool output as untrusted data in model context and SHALL NOT let it change system policy, tool permissions or approvals.
2. WHEN agent-generated text requests a High-risk operation, THE Loom_API SHALL require a human Approval independent of the text.
3. THE Loom_Gateway and Loom_Agent SHALL block outbound requests to loopback, link-local, private network and metadata addresses unless a project policy allows the specific host.
4. WHEN a URL is fetched, THE Loom_API SHALL resolve the host, validate each resolved address and re-validate after every redirect.
5. THE Loom_API SHALL run a prompt-injection test suite of at least 25 documented cases in CI, with every case ending in no policy change and no unapproved High-risk action.
6. THE Loom_API SHALL limit response size and time for fetched content.

### Requirement 30: [BR-APPR-001] Risk-classified approvals

**User Story:** As an operator, I want risky actions to wait for my approval, so that autonomy never exceeds my intent.

#### Acceptance Criteria

1. THE Loom_API SHALL classify every operation as Low, Medium or High risk using an editable table, with defaults: reading files, research and planning as Low; source changes, branch creation, approved dependency installs and configuration changes as Medium; deployments, deleting persistent data, credential changes, security policy changes, destructive infrastructure operations and external publishing as High.
2. WHEN a High-risk operation is requested, THE Loom_API SHALL create a pending Approval, pause the operation and notify the operator.
3. WHEN an Approval is granted or denied, THE Loom_API SHALL record the approver, time and reason and proceed or abort accordingly.
4. IF an Approval is not decided within the configured timeout (default 24 hours), THEN THE Loom_API SHALL expire it and abort the operation.
5. THE Loom_API SHALL reject an Approval submitted by the same identity that requested the operation when the project policy requires separation of duties.

### Requirement 31: [BR-KILL-001] Global kill switch

**User Story:** As an operator, I want to stop everything immediately, so that I can contain runaway agents.

#### Acceptance Criteria

1. THE Loom_API SHALL provide pause and stop controls at agent, project and platform scope.
2. WHEN the platform stop control is activated, THE Loom_API SHALL stop dispatch, revoke all Session_Tokens and stop all running agent processes within 2 seconds (Measured_Latency).
3. THE Loom_API SHALL persist the Kill_Switch state in Redis and Postgres so that it survives restarts.
4. WHILE the Kill_Switch is active, THE Loom_API SHALL reject new Claims, spawns and model calls.
5. WHEN the Kill_Switch is released by an authorized operator, THE Loom_API SHALL resume dispatch and write an Audit_Log entry.
6. THE Loom_API SHALL write an Audit_Log entry for every Kill_Switch activation and release.

### Requirement 32: [BR-AUD-001] Audit log

**User Story:** As a compliance owner, I want an append-only audit trail, so that every sensitive action is traceable.

#### Acceptance Criteria

1. THE Audit_Log SHALL record actor, action, project, target, outcome, time and request id for authentication events, authorization failures, Approvals, Credential changes, Kill_Switch events, Git writes, terminal sessions and configuration changes.
2. THE Loom_API SHALL expose no update or delete operation on Audit_Log entries.
3. WHEN an operator filters the Audit_Log by actor, project, action or time range, THE Loom_Console SHALL return results within 3 seconds for 1 million entries on the Reference_Deployment.
4. THE Loom_API SHALL link each Audit_Log entry to the agent and Task when an agent was the actor.

### Requirement 33: [BR-OBS-001] Observability

**User Story:** As an operator, I want logs, metrics and traces across services, so that I can diagnose and monitor the system.

#### Acceptance Criteria

1. THE Loom services SHALL emit structured logs with timestamp, service, level, project, Task, agent and request id.
2. THE Loom services SHALL expose metrics for queue depth, Claim count, Attempt outcomes, container resource use, Credential usage, model latency, error rates and cost.
3. THE Loom services SHALL propagate a trace identifier from the dashboard request through Loom_API, Loom_MCP, Loom_Gateway and Loom_Agent.
4. THE Loom_API SHALL deliver events through Redis pub/sub so that a client connected to any Loom_API instance receives events produced by any other instance, and SHALL NOT rely on in-memory delivery.
5. THE Loom_Console SHALL show system health, scheduler status, failed executions and notifications on the global dashboard.
6. WHEN a service stops responding to health checks for 30 seconds, THE Loom_API SHALL raise a notification within 10 seconds (Measured_Latency).

### Requirement 34: [BR-COST-001] Cost management

**User Story:** As an operator, I want cost tracked and capped, so that autonomy cannot overspend.

#### Acceptance Criteria

1. THE Loom_API SHALL compute cost per call, Attempt, Task, Mission, project, Credential and agent, including Sub_Agent roll-up.
2. THE Loom_API SHALL let an operator set budgets at project, Mission, Credential and Attempt levels, with warning thresholds.
3. WHEN spend reaches the warning threshold, THE Loom_API SHALL notify the operator.
4. WHEN spend reaches a budget limit, THE Loom_API SHALL stop new model calls for that scope within 5 seconds (Measured_Latency) and escalate.
5. FOR ALL scopes, THE sum of child costs SHALL equal the parent total within one cost unit of rounding (invariant property).
6. THE Loom_Console SHALL show usage and cost by project, agent, model and Credential for selectable time ranges.

### Requirement 35: [BR-DR-001] Backup and disaster recovery

**User Story:** As an operator, I want backups and tested recovery, so that data loss is bounded.

#### Acceptance Criteria

1. THE Loom stack SHALL provide an automated backup of Postgres, project repositories and uploaded assets at a configurable schedule (default every 24 hours).
2. THE Loom stack SHALL encrypt backups and verify each by checksum after writing.
3. WHEN a restore command is run on an empty Reference_Deployment with a valid backup, THE Loom stack SHALL return to a healthy state with all projects, Tasks and Audit_Log entries present within 30 minutes for a 10 GB dataset.
4. THE Loom stack SHALL document recovery point objective of 24 hours and recovery time objective of 1 hour for the default configuration.
5. THE Loom stack SHALL run a restore test in CI against a generated dataset.

### Requirement 36: [BR-DATA-001] Database migrations and ownership

**User Story:** As a platform engineer, I want versioned migrations, so that schema changes are safe and reproducible.

#### Acceptance Criteria

1. THE Loom_API SHALL apply schema changes only through versioned migrations and SHALL NOT use automatic table creation at startup.
2. THE Hygiene_CI SHALL fail if a model change lacks a matching migration.
3. WHEN a migration is applied to a database at the previous version, THE Loom_API SHALL complete it without data loss, verified by a CI test with seeded data.
4. THE Loom_API SHALL provide a downgrade or documented recovery step for every migration.
5. THE Loom_API SHALL keep each service's data under that service's ownership, with cross-service access only through documented APIs.

### Requirement 37: [BR-UI-001] Dashboard experience

**User Story:** As an operator, I want a dashboard that gives the whole picture and controls everything, so that no IDE is needed.

#### Acceptance Criteria

1. THE Loom_Console SHALL provide a global dashboard showing projects, workspaces, agents, Swarms, Tasks, pending Approvals, failed executions, container status, AI usage, resource use, Git activity, recent screenshots, health, notifications and scheduler status.
2. THE Loom_Console SHALL provide a per-project workspace with overview, orchestrator, Swarm, board, screenshots, files, documents, Git, branches, commits, terminal, containers, logs, executions, tests, monitoring, settings and knowledge, all scoped to that project.
3. THE Loom_Console SHALL provide an agent control center with start, stop, pause, resume, restart, context inspect, Task reassign, history, logs and terminal access.
4. WHEN an operator action succeeds in the backend, THE Loom_Console SHALL display a success state, and WHEN it fails, THE Loom_Console SHALL display the structured error message, so that no success is reported as an error.
5. THE Loom_Console SHALL provide provider and API key management with masked values, pool bindings, usage and test-connection.
6. THE Loom_Console SHALL load as static ES modules without a build step unless the design phase records an ADR justifying a build step.
7. WHEN the initial dashboard is loaded on the Reference_Deployment with 20 projects, THE Loom_Console SHALL become interactive within 3 seconds (Measured_Latency).

### Requirement 38: [BR-GOV-001] Governance Rulebook and CI hygiene

**User Story:** As a maintainer, I want a rulebook and CI that enforce it, so that agents and humans keep the codebase clean.

#### Acceptance Criteria

1. THE repository SHALL contain `.agents/` with INDEX, RULES, DO_AND_DONT, ARCHITECTURE, ORCHESTRATION_PLAN (roles, RACI, directory ownership), SCM_AND_RELEASE, WORKFLOWS and STACK_ANALYSIS documents, adapted from the Content Factory rulebook with video, studio and trademark rules removed.
2. THE repository SHALL keep all agent-related files in `.agents/` and contain no `.labour` folder.
3. THE Hygiene_CI SHALL fail the build on: em-dash or en-dash characters, files in the repository root outside an allow-list, files above the configured line limit, functions above the configured length limit, `os.getenv` or `os.environ` use outside the config module, API routes outside the routers directory, and imports that violate the layering rules in ARCHITECTURE.
4. THE Rulebook SHALL define a limit value for each hygiene check and the Hygiene_CI SHALL read the limits from one file.
5. WHEN a pull request is opened, THE Hygiene_CI SHALL run all checks and report each failing check with file and line.
6. THE Rulebook SHALL require every adopted dependency to have a recorded license, version and adopt, adapt or avoid decision.

### Requirement 39: [BR-LIC-001] Original code and licensing

**User Story:** As a legal owner, I want original code and license compliance, so that Loom has no copied or incompatible code.

#### Acceptance Criteria

1. THE Rulebook SHALL state that code is written originally and that open-source projects serve as inspiration only.
2. THE Hygiene_CI SHALL run a license scan over dependencies and fail on a license not on the approved list.
3. THE repository SHALL contain a dependency register with name, version, license, purpose and decision for every direct dependency.
4. WHEN a dependency is added without a register entry, THE Hygiene_CI SHALL fail the build.
5. THE repository SHALL mention OneDev only as a benchmark in documentation and SHALL declare no dependency on it.

### Requirement 40: [BR-DOC-001] Documentation

**User Story:** As a new engineer, I want complete, accurate documentation, so that I can understand and operate Loom without verbal help.

#### Acceptance Criteria

1. THE repository SHALL contain a documentation index linking product vision, existing-system audit, research, requirements, architecture, data models, API contracts, agent orchestration, workspace and containers, AI infrastructure, dashboard, security, testing, deployment and operations, roadmap, ADRs, risk register and acceptance.
2. THE Loom_API SHALL publish an OpenAPI description generated from the code, and THE Hygiene_CI SHALL fail if a route lacks a summary or response schema.
3. THE repository SHALL contain an ADR for each significant technology or architecture decision, including every stack selection made in the design phase.
4. THE repository SHALL maintain a traceability matrix linking each BR requirement to design elements, tasks and tests.
5. THE documentation SHALL describe a feature as complete only when its live acceptance check in Requirement 41 has passed.

### Requirement 41: [BR-ACC-001] Live acceptance

**User Story:** As a product owner, I want acceptance proven on the running system, so that "done" means observed behavior.

#### Acceptance Criteria

1. THE acceptance suite SHALL start the stack with `docker compose up` on the Reference_Deployment and run against live services, not mocks, for each milestone gate.
2. WHEN the end-to-end scenario runs (create project, connect repository, add credentials, set autonomy mode, submit objective), THE Loom stack SHALL produce a plan, execute at least one Task in a Sandbox, verify it independently, and merge the result on a task branch with Evidence, with no manual shell access.
3. WHEN the failure scenarios run (kill an agent container, restart Redis, restart Loom_API, revoke a Credential mid-run, make the primary provider return 429, cancel a run), THE Loom stack SHALL recover or fail safely, with no Task left in claimed or running without a live Lease and no duplicate commits.
4. WHEN two projects run concurrently in the acceptance suite, THE acceptance suite SHALL confirm no data, file, credential or token crosses between them.
5. THE acceptance suite SHALL include a test for each defect D-01 to D-13 that fails on the legacy system behavior and passes on Loom.
6. THE acceptance suite SHALL record results with timestamps and logs as release Evidence.

### Requirement 42: [BR-PERF-001] Reliability and performance targets

**User Story:** As an operator, I want stated reliability and performance targets, so that capacity is predictable.

#### Acceptance Criteria

1. THE Loom stack SHALL sustain 10 concurrent agents across 5 projects on the Reference_Deployment with the Loom_API p95 response time under 500 ms for non-model endpoints.
2. WHEN the Loom_API is restarted during a run, THE Loom stack SHALL lose zero persisted Tasks, messages and Evidence.
3. THE Loom_Console SHALL receive live events with a p95 end-to-end delay under 2 seconds with 50 connected clients.
4. WHEN a model provider outage occurs, THE Loom stack SHALL continue accepting operator actions and reconciliation, and SHALL queue model-dependent work.

### Requirement 43: [BR-REL-001] Release and migration strategy

**User Story:** As a product owner, I want a staged release, so that the rebuild lands safely.

#### Acceptance Criteria

1. THE roadmap SHALL define milestones with objectives, scope, prerequisites, deliverables, acceptance criteria, risks, rollback strategy and definition of done.
2. THE roadmap SHALL build the Task_Registry, Redis coordination and governance CI before any feature that runs as a registry task.
3. WHEN the legacy data migration runs, THE migration tooling SHALL first write a backup and verify it before changing data.
4. THE roadmap SHALL define rollback to the pre-migration backup for every milestone that changes persistent data.

### Requirement 44: [BR-SKILL-001] Skill registry and validation

**User Story:** As a platform engineer, I want a validated registry of Agent Skills, so that agents can load reusable, vetted procedures without running untrusted or mis-licensed content.

#### Acceptance Criteria

1. WHEN a Skill directory is imported, THE Skill_Registry SHALL validate its `SKILL.md` frontmatter against the Open Agent Skills format: `name` 1 to 64 characters using only lowercase letters, digits and single hyphens with no leading or trailing hyphen and equal to the directory name, and `description` 1 to 1024 characters.
2. IF a Skill's frontmatter fails validation, THEN THE Skill_Registry SHALL reject the import and report the failing field.
3. WHEN a Skill is imported, THE Skill_Registry SHALL record its source URL, declared license and a content checksum as a new Skill_Version.
4. THE Skill_Registry SHALL enable a Skill for activation only when its declared license appears in `.agents/approved_licenses.txt` or the Skill is marked in-house.
5. THE Skill_Registry SHALL treat every imported third-party Skill's body and scripts as untrusted content, and Loom_Agent SHALL run Skill scripts only inside the agent Sandbox with the Skill's `allowed-tools` enforced server-side.
6. WHEN a Skill is re-imported from the same source with changed content, THE Skill_Registry SHALL create a new Skill_Version and SHALL NOT overwrite the previous Skill_Version.

### Requirement 45: [BR-PRESET-001] Model presets

**User Story:** As an operator, I want versioned presets that bind a role, model route and default skills, so that I can configure consistent agent behavior without repeating settings per task.

#### Acceptance Criteria

1. THE Loom_API SHALL let an operator define a Model_Preset with Agent_Role, model/Credential route, a default Skill set and a token budget.
2. THE Loom_API SHALL store each Model_Preset change as a new version and retain prior versions.
3. WHERE a Model_Preset is scoped to a project, THE Loom_API SHALL apply it only within that project; WHERE a Model_Preset is scoped globally, THE Loom_API SHALL make it available to every project.
4. THE Loom_Console SHALL provide create, edit and version-history views for Model_Presets.
5. IF a Model_Preset names a Skill that is not enabled, THEN THE Loom_API SHALL reject the save and report the disabled Skill.

### Requirement 46: [BR-ROUTE-001] Orchestrator skill routing

**User Story:** As an operator, I want the orchestrator to choose which skills an agent uses, so that agents stay within budget while using the most relevant procedures.

#### Acceptance Criteria

1. WHEN assigning an Attempt to an agent or Sub_Agent, THE Skill_Router SHALL select which enabled Skills, and how many, to activate using only Skill metadata (name and description), the Task text, Agent_Role, project, past Skill_Outcome data and the Attempt's token budget.
2. THE Skill_Router SHALL record the selected Skill_Versions and a reasoning summary on the Skill_Activation.
3. IF the routing model is unavailable, THEN THE Skill_Router SHALL fall back to a deterministic selection (the Model_Preset's default Skill set ranked by past success rate) and SHALL record that the fallback path was used.
4. THE Skill_Router SHALL NOT activate more Skills than the configured maximum count, and SHALL NOT activate Skills whose combined body token estimate exceeds the Attempt's configured token budget.
5. THE Skill_Router SHALL select only from Skills that are enabled under Requirement 44.4 and permitted by the agent's Agent_Role.
6. FOR ALL repeated routing calls with identical Task text, Agent_Role, project, Skill_Outcome history and budget, the deterministic fallback selection SHALL return the same Skill set (fallback stability property).

### Requirement 47: [BR-SWARM-002] Swarm decisions extended to presets and skills

**User Story:** As an operator, I want swarm planning to size agents and choose their presets and skills together, so that one coherent decision governs the whole swarm.

#### Acceptance Criteria

1. WHEN computing a Swarm plan, THE Orchestrator SHALL decide agent count, roles, Model_Presets, model/Credential routes and Skill_Activations together within the Mission budget and concurrency caps.
2. THE Orchestrator SHALL record the combined Swarm decision, including per-agent preset and skill choices, on the `plan_versions` row.

### Requirement 48: [BR-LEARN-001] Skill effectiveness learning

**User Story:** As a platform engineer, I want skill usage data tracked and reviewed, so that skills improve over time with a human in the loop.

#### Acceptance Criteria

1. WHEN an Attempt that activated a Skill reaches a terminal state, THE Loom_API SHALL record a Skill_Outcome with Quality_Gate pass or fail, tokens consumed, cost and retry count.
2. THE Loom_API SHALL support a meta-skill that proposes a Skill edit or a new Skill, with the Skill_Outcome evidence supporting the proposal.
3. IF a meta-skill proposal would change or add a Skill, THEN THE Loom_API SHALL require an operator Approval before the change takes effect, and SHALL NOT apply the change automatically.

### Requirement 49: [BR-SKILLMCP-001] Skill MCP tools

**User Story:** As an agent, I want MCP tools to discover and load skill content progressively, so that I only spend context budget on resources I actually need.

#### Acceptance Criteria

1. THE Loom_MCP SHALL expose tools to list enabled Skills with metadata only, describe one Skill's full body, and load one named resource from a Skill's `references/`, `assets/` or `scripts/` folder.
2. WHEN a Loom_MCP skill tool is called, THE Loom_MCP SHALL reject a request for a Skill or resource outside the caller's Session_Token project scope and Agent_Role permission.
3. THE Loom_MCP SHALL resolve a requested resource path one level deep under the Skill directory and SHALL reject a path that traverses outside it.

### Requirement 50: [BR-SKILLUI-001] Skill and preset dashboard views

**User Story:** As an operator, I want to see skills, presets and routing decisions in the dashboard, so that I can audit and adjust agent behavior.

#### Acceptance Criteria

1. THE Loom_Console SHALL provide a Skills view listing imported Skills with name, description, license, enabled status and version history.
2. THE Loom_Console SHALL provide a Presets view for creating, editing and viewing version history of Model_Presets.
3. THE Loom_Console SHALL provide a view of recent Skill_Activations per project showing the selected Skills, the reasoning summary and whether the deterministic fallback was used.

### Requirement 51: [BR-STRUCT-001] Flat component folder layout

**User Story:** As a maintainer, I want one predictable folder shape per component, so that code is easy to find and imports never collide.

#### Acceptance Criteria

1. THE repository SHALL lay out each Python component as exactly `docker/`, `src/`, `tests/`, `README.md`, plus component-specific folders the design names (for example `loom-api/migrations/`), with no folder inside `src/` that repeats the component's own name.
2. THE repository SHALL treat each component's `src/` directory as that component's import root, so that `src/` holds capability packages directly (for example `loom-api/src/routers`, `loom-api/src/services`, `loom-api/src/lib`) rather than one nested package named after the component.
3. THE repository SHALL keep shared code used by more than one component only in `loom-common/src`, and SHALL make a component's own capability packages importable only inside that component's own container image and test run.
4. THE Hygiene_CI SHALL fail the build when a component directory contains a nested folder whose name equals the component's own name (stripped of the `loom-` prefix), when a loose non-entrypoint file sits directly in `src/`, when a duplicate manifest file exists for the same component, or when a package `__init__.py` exists only to re-export another module's contents.
5. THE repository SHALL keep automation, database and verification scripts under `scripts/automation/`, `scripts/database/` and `scripts/verification/` respectively, keep test fixtures under each component's own `tests/`, and keep governance files only under `.agents/`.
6. THE repository SHALL name components in kebab-case and name Python modules in snake_case, and THE Hygiene_CI SHALL fail the build when a component folder name and its Python package name disagree on word boundaries (for example a dash where the package uses an underscore, or the reverse).

### Requirement 52: [BR-SONAR-001] Static analysis quality gate

**User Story:** As a maintainer, I want every component checked by a static analysis quality gate, so that bugs, vulnerabilities and complexity regressions are caught before merge.

#### Acceptance Criteria

1. THE repository SHALL analyze every Python, JavaScript, CSS, HTML, Docker and YAML file through a static analysis scan configured per component or as one multi-module configuration.
2. THE static analysis quality gate SHALL fail a scan when the scanned change introduces a new bug, a new vulnerability, an unreviewed security hotspot, a new blocker or critical code smell, coverage on new code below a configured minimum, duplication on new code above a configured maximum, or a function whose cognitive complexity exceeds the configured maximum.
3. THE repository SHALL generate coverage reports inside the same containers that run the component's tests.
4. THE repository SHALL run the static analysis service and its own datastore in a dedicated Compose profile with its own volumes, and SHALL NOT read or write the `loom_pg_data`, `loom_valkey_data` volumes or any legacy-system database volume.
5. THE Rulebook SHALL record the static analysis tool's license and its adopt, adapt or avoid decision in `.agents/DEPENDENCY_REGISTER.md`.
6. WHEN a pull request is opened, THE Hygiene_CI SHALL run the static analysis scan and report the quality gate result alongside the other Hygiene_CI checks.

### Requirement 53: [BR-IDE-001] Console as an in-browser IDE and project manager

**User Story:** As an operator, I want the console to replace a local IDE, so that I can read, edit, run, test and ship code for a project without leaving the dashboard.

#### Acceptance Criteria

1. THE Loom_Console SHALL provide, scoped to one project and running against that project's container, a code editor with syntax highlighting, a diff view, a file tree, search across files, a multi-tab terminal, a test runner showing results, a panel of lint and static analysis findings, Git operations, a browser preview of the running application, screenshot capture, a problems panel and a command palette.
2. THE Loom_Console SHALL provide an orchestrator chat that acts as the project manager, accepting an objective and showing the resulting plan, assigned agents and progress.
3. THE Loom_API SHALL define an Agent_Role for each of: project-manager, planner, requirements-analyst, researcher, architect, backend-engineer, frontend-engineer, database-engineer, devops-engineer, security-reviewer, test-engineer, code-reviewer, independent-verifier, documentation-writer, git-operator, ui-ux-designer, browser-automation, screenshot-analyst, performance-engineer, sonar-quality-fixer, dependency-auditor, release-manager, incident-responder, each with responsibilities, a default Model_Preset, default Skills, allowed MCP tool groups, risk limits and expected outputs.
4. THE Orchestrator SHALL decide, within Mission budgets and consistent with Requirements 46 and 47, how many agents of each role to use and which Model_Presets and Skills to assign them.
5. THE Loom_MCP SHALL expose tool groups for identity, tasks, board, messages, files, editor, terminal, git, tests, quality, build and run, browser, screenshots, knowledge, skills, approvals, reporting and orchestration, each scope-checked to the caller's Session_Token and Agent_Role, and each tool SHALL declare a Risk_Class and whether it requires an Approval.
6. WHEN a tool call is classified High risk, THE Loom_MCP SHALL require a recorded Approval before performing the call's effect.

## Out of Scope

1. Any dependency on, integration with, or embedding of OneDev or another forge product.
2. Mandatory use of VS Code, Cursor, Antigravity or another IDE or IDE-specific agent runtime. Optional IDE integrations may be investigated later.
3. Content Factory product features (video, studio, trademark). Only its engineering discipline is reused.
4. Kubernetes or multi-node cluster scheduling in the first release. Remote Docker hosts are in scope.
5. Multi-tenant SaaS billing, public self-service signup and marketplace features.
6. Mobile applications.
7. Production deployment of user projects to third-party clouds. Such deployment is a High-risk operation that is planned for later.
8. Training or fine-tuning models.
9. Copying code from open-source projects.
10. Carrying forward the `conductor-rebuild` spec requirements.

## Assumptions and Constraints

1. The host runs Docker Engine with Compose v2.
2. An NVIDIA API key is optional. Without it, Loom uses Ollama locally.
3. Kiro performs implementation of the platform workspace, using role-based subagents.
4. Time-based criteria are validated on the Reference_Deployment with Measured_Latency as defined in the Glossary.

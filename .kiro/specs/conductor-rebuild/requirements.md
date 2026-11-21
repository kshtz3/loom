# Requirements Document

## Introduction

Conductor is a full rebuild and rebrand of the existing "AI Engineering Control Plane". Conductor is a local AI engineering command center that coordinates AI coding agents running in separate IDEs (Kiro IDE, Cline in VS Code, Cline in Antigravity IDE) across multiple projects. A local Ollama model acts as the project manager (the Orchestrator). The model proposes structured decisions; the Backend validates and executes them. Unvalidated model output is never executed.

The rebuild keeps the current deployment shape (FastAPI backend with PostgreSQL 16 in Docker Compose, API and Dashboard on port 7050, MCP streamable-HTTP server on port 7051, Ollama on the Windows host reached via host.docker.internal:11434). The rebuild fixes the defects confirmed by the audit, introduces managed database migrations, wipes and reseeds the current test data, restructures the repository to the content-factory organization standard, and replaces the Dashboard with a modular vanilla JavaScript application with a new black and dark blue glassmorphism theme.

The primary managed Project is Content_Factory. Conductor's Orchestrator builds the orchestration plan for Content_Factory, delegates its Tasks to every available Team_Lead and monitors progress from the Dashboard. All three IDEs run Cline with the Worker_Model `nvidia/nemotron-3-super-120b-a12b` through the NVIDIA API, and Conductor runs as many concurrent agent executions as the provider, the host and the Team_Leads allow. The rebuild is accepted only after a Live_Acceptance_Run in which real agents execute real Content_Factory work.

Target hardware constraint: AMD Radeon 780M iGPU (about 4 GB shared memory), 27.8 GB RAM, no discrete GPU. Installed models: qwen2.5:3b and qwen2.5:7b. Conductor does not require a larger model.

Requirements describe observable behavior. Technology choices that are not binding user decisions are left to the design document. Proposed default values are listed in the Default Operating Parameters section and are subject to confirmation during review.

## Glossary

- **Conductor**: The complete product delivered by this rebuild, comprising the Backend, MCP_Server, Dashboard, scripts and documentation.
- **Repository**: The Conductor source repository at the workspace root, including code, scripts, documentation, configuration templates and agent working rules.
- **Backend**: The Conductor server process that hosts the API_Server, Scheduler, Watchdog, Orchestrator and Event_Stream, and serves the Dashboard.
- **API_Server**: The HTTP API of the Backend, listening on port 7050.
- **MCP_Server**: The Model Context Protocol server, using streamable HTTP on port 7051, through which Team_Leads call Conductor tools.
- **Dashboard**: The browser user interface served by the Backend and used by the Operator.
- **Operator**: The human user who operates Conductor through the Dashboard.
- **Orchestrator**: The project manager component backed by a local Ollama model plus deterministic rules. The Orchestrator is not an Agent and is not stored in the Agent_Registry.
- **Policy**: The versioned document that defines the Orchestrator role, rules and decision schema, identified by a Policy version string.
- **Decision**: The set of Actions produced for one Project by one Orchestrator cycle, one Operator chat request, or one planning request.
- **Action**: A single structured instruction inside a Decision. Action types: assign, route_review, reallocate, nudge, recover, allocate_team, spawn_subagent_task, create_research_task, quality_reject, verify, plan_goal.
- **Decision_Validator**: The Backend component that checks every proposed Action against current state and rules before execution.
- **Decision_Record**: The persisted record of one Decision, including model, Policy version, latency, proposed Actions, validated Actions, rejected Actions with reasons, and execution outcomes.
- **Proposal**: A validated Action or Plan that awaits Operator approval or rejection before execution.
- **Plan**: A structured breakdown of an Operator goal into Tasks for one Project, identified by a plan identifier that groups the resulting Tasks.
- **Deterministic_Fallback**: The rule-based decision procedure used when model inference fails, times out, or returns output that does not conform to the decision schema.
- **Model_Manager**: The Backend component that discovers Ollama models, holds the selected model, performs warm-up, and reports model health.
- **Agent**: A registered Team_Lead record in the Agent_Registry. An Agent record holds identity, IDE runtime type, workspace binding, reported capabilities and runtime state only.
- **Team_Lead**: An AI coding agent running inside an IDE (Kiro, VS Code Cline, Antigravity Cline) that executes Tasks and may run Subagents inside its IDE.
- **Subagent**: A helper agent spawned by a Team_Lead inside its IDE. A Subagent is not registered as an Agent; work done by a Subagent is attributed to its Team_Lead.
- **Subagent_Task**: A child Task created under a parent Task by the Team_Lead assigned to the parent Task, for execution by a Subagent.
- **Agent_Registry**: The Backend component that stores Agents, their lifecycle states and their timestamps.
- **Lifecycle_State**: The single current state of an Agent, one of: offline, connected, idle, notified, acknowledged, working, awaiting_review, reviewing, blocked, stalled, recovering, error.
- **Listening_Proof**: Evidence that an Agent actively receives deliveries, produced when the Agent answers a Listening_Challenge with the correct nonce inside the challenge window.
- **Listening_Challenge**: A health check message containing a single-use nonce that the Backend sends to an Agent through the Agent's delivery channel.
- **Runtime_Adapter**: The per-IDE-runtime integration component that implements the operations connect, health, capabilities, dispatch, receive_result, cancel and recover.
- **Capability_Report**: The per-Agent list of Runtime_Adapter operations and features, each marked supported, unsupported or unverified, plus the Wake_Up_Mode.
- **Wake_Up_Mode**: The mechanism by which work reaches an Agent: headless_cli (the Runtime_Adapter starts a new agent execution through a command line interface) or loop_prompt (the Agent polls its Inbox from a long-running prompt and cannot be started automatically).
- **Inbox**: The durable per-recipient message store and delivery mechanism for Agents and the Operator.
- **Message**: A persisted item in the Inbox with a delivery state of queued, delivered, acknowledged, executing, completed, failed, expired or dead_letter.
- **Project**: A registered codebase with a root path, repository URL, branch, test commands, quality rules and a list of authorized Agents.
- **Project_Service**: The Backend component that manages Projects, Project scope, Autonomous_Mode and Project pause.
- **Project_Scope**: The set of Projects an Agent is authorized for, together with each Project root path that bounds file operations.
- **Autonomous_Mode**: A per-Project ON/OFF setting. WHILE ON, the Orchestrator executes validated Actions for that Project without Operator approval.
- **Emergency_Stop**: A global persisted switch that blocks all new dispatch while preserving in-progress work.
- **Task**: A unit of work belonging to exactly one Project.
- **Task_Service**: The Backend component that manages Tasks, Task status transitions, dependencies, Touches, Quality_Gate results and Task history.
- **Touches**: The list of file or directory paths, relative to the Project root, that a Task declares it will modify.
- **Touches_Overlap**: The condition where a path in one Touches list equals, or is an ancestor directory of, a path in another Touches list after normalization.
- **Quality_Gate**: A named check required by a Project (for example a test command or a quality rule) whose pass or fail result is reported per Task with evidence.
- **Lease**: A time-limited exclusive claim on an in-progress Task or a Scheduler job run, carrying an expiry time and a monotonically increasing fencing token.
- **Scheduler**: The durable database-backed job runner of the Backend.
- **Job**: A persisted Scheduler entry, either one-time or recurring, with a next run time, attempt count and status.
- **Watchdog**: The Scheduler-driven component that detects unhealthy conditions and performs evidence-based recovery.
- **Finding**: A Watchdog record of a detected condition, with evidence, status (open or resolved) and any recovery Actions taken.
- **Needs_Attention_Item**: An open Finding, rejected Proposal outcome, scope violation or failure that requires Operator review, shown in the Dashboard.
- **Event_Stream**: The WebSocket channel through which the Backend publishes state change events to the Dashboard.
- **Audit_Log**: The append-only record of state-changing operations.
- **Activity_Feed**: The Dashboard view of meaningful Audit_Log entries, excluding heartbeat and health check noise.
- **API_Token**: The secret credential the Operator and scripts use to authenticate to the API_Server and Event_Stream.
- **Agent_Credential**: The secret credential that binds a MCP_Server session to exactly one Agent.
- **Config_Settings**: The single pydantic-settings configuration object through which all configuration is read.
- **Runtime_Settings**: Operator-editable settings persisted in the database (intervals, thresholds, selected model) that override Config_Settings defaults within allowed ranges.
- **Migration_Runner**: The managed, numbered database migration mechanism.
- **Rollout_Script**: The maintenance script that backs up, wipes and reseeds the database during rollout.
- **Verification_Script**: The script in `scripts/verification/` that checks a running Conductor installation and the Repository against these requirements.
- **Test_Suite**: The automated tests of the Repository.
- **Content_Factory**: The content-factory codebase (root path read from the seed configuration, for example `C:\MyProjects\Zion\content-factory`), registered as the primary managed Project, organized into cf-* service components and governed by its own `.agents/` rules.
- **Mission**: An Operator goal submitted for Content_Factory from the Orchestrator console, from which the Orchestrator builds and maintains a Plan.
- **CF_Context**: The Content_Factory repository context the Orchestrator reads to build a Plan: README, DIRECTORY_MAP.md, `.agents/RULES.md`, `.agents/ORCHESTRATION_PLAN.md`, CHANGELOG and git status.
- **Milestone**: A named group of Plan Tasks that represents one stage of a Mission.
- **Host_Launcher**: The Conductor process running on the Windows host that starts headless CLI agent executions on request from the Backend.
- **Worker_Model**: The model that Team_Leads use inside Cline, by default `nvidia/nemotron-3-super-120b-a12b` through the NVIDIA API, selected by the Operator inside each Cline instance.
- **Worker_Capacity**: The maximum number of concurrent agent executions that Conductor schedules across all Team_Leads and their Subagents.
- **Live_Acceptance_Run**: The rollout acceptance procedure that exercises the real installed IDEs and Content_Factory end to end.
- **Acceptance_Runner**: The script in `scripts/verification/` that performs a Live_Acceptance_Run and writes its report.
- **Developer**: The agent or person building and rolling out Conductor in this Repository.
- **Documented_Blocker**: A record under `docs/` that names a lifecycle step a Team_Lead cannot complete because of a limit outside Conductor's control, with the evidence observed.

## Default Operating Parameters

The following proposed defaults apply wherever a requirement refers to a configured value. Each value is set in Config_Settings and, where marked editable, can be changed as a Runtime_Setting from the Dashboard within the allowed range.

| Parameter | Proposed default | Allowed range | Editable from Dashboard |
|---|---|---|---|
| heartbeat_timeout | 90 s | 30 s to 600 s | yes |
| delivery_ack_timeout | 120 s | 30 s to 3600 s | yes |
| max_delivery_attempts | 5 | 1 to 20 | yes |
| message_ttl | 24 h | 1 h to 168 h | yes |
| listening_challenge_window | 60 s | 10 s to 600 s | yes |
| listening_proof_validity | 15 min | 1 min to 120 min | yes |
| stall_threshold | 15 min | 2 min to 240 min | yes |
| task_lease_duration | 10 min | 1 min to 120 min | yes |
| recovery_window | 120 s | 30 s to 1800 s | yes |
| orchestrator_cycle_interval | 60 s | 15 s to 3600 s | yes |
| inference_timeout | 120 s | 10 s to 600 s | yes |
| max_actions_per_decision | 5 | 1 to 20 | yes |
| max_subagent_depth | 2 | 1 to 3 | yes |
| max_team_size | 4 | 1 to 8 | yes |
| default_agent_concurrency | 1 | 1 to 8 | yes |
| scheduler_tick_interval | 5 s | 1 s to 60 s | no |
| job_max_attempts | 5 | 1 to 20 | yes |
| job_backoff_base | 10 s | 1 s to 300 s | no |
| job_backoff_cap | 15 min | 1 min to 120 min | no |
| proposal_ttl | 24 h | 1 h to 168 h | yes |
| orchestrator_failure_threshold | 3 consecutive failures | 1 to 20 | yes |
| max_concurrent_workers | computed Worker_Capacity (Requirement 48) | 1 to 16 | yes |
| worker_rate_limit_rpm | 40 requests per minute, shared by all workers using the Worker_Model provider | 1 to 1000 | yes |
| worker_model | `nvidia/nemotron-3-super-120b-a12b` (informational; each Cline instance selects its own model) | any model identifier string | yes |
| event_publish_latency | 2 s | fixed | no |
| ws_reconnect_backoff | 1 s doubling to 30 s | fixed | no |

## Requirements

### Requirement 1: Product Rebrand

**User Story:** As an Operator, I want the product consistently named Conductor, so that the tool has one clear identity across the UI, code and documentation.

#### Acceptance Criteria

1. THE Repository SHALL use the product name "Conductor" in all user-facing text, including the Dashboard title, API metadata, MCP_Server name, documentation and log service names.
2. THE Repository SHALL use the identifier `conductor` for Python package names, service directory names, Docker Compose service names and container names.
3. THE Repository SHALL contain the former product name "AI Engineering Control Plane" only inside CHANGELOG.md history entries.

### Requirement 2: Repository Structure

**User Story:** As a developer working in the Repository, I want a predictable component layout that mirrors the content-factory conventions, so that I can find and change code without reading unrelated files.

#### Acceptance Criteria

1. THE Repository SHALL organize each service (Backend and MCP_Server) as a component directory containing `docker/` (Dockerfile and dependency requirements), `src/`, `src/lib/` (DTOs and shared helpers), `tests/` and a README.md.
2. THE Repository SHALL place every HTTP route definition in a dedicated router module, and the application entry module SHALL contain only application assembly and startup wiring.
3. THE Repository SHALL contain the directories `scripts/automation/`, `scripts/maintenance/` and `scripts/verification/`, and every script in the Repository SHALL reside in one of these directories.
4. THE Repository SHALL contain a `docs/` directory, a DIRECTORY_MAP.md, a CHANGELOG.md and a VERSION file at the repository root.
5. THE Repository SHALL include in DIRECTORY_MAP.md an entry for every top-level directory and every service component directory, each with a one-line purpose description.
6. THE Repository SHALL contain agent working rules for agents that modify this Repository in one designated rules location (`.kiro/steering/` or `.agents/`), covering the code standards of Requirement 4, the Conventional Commits format, and the directory layout.
7. THE Repository SHALL contain a VERSION file holding a Semantic Versioning string, and the Backend SHALL report the same version string in its API metadata.

### Requirement 3: Clutter and Dead Code Removal

**User Story:** As a developer, I want obsolete files and duplicate code removed, so that the Repository contains only code and documents that reflect the current system.

#### Acceptance Criteria

1. THE Repository SHALL contain none of the following obsolete root files: AGENT_BOOTSTRAP.md, AGENT_LOOP_antigravity_cline.md, AGENT_LOOP_vscode_cline.md, AGENT_REGISTRY.md, ANTIGRAVITY_SETUP.md, CLINE_PLAYBOOK.md, DESIGN_DASH-A1_WebSocket_Architecture.md, DESIGN_DASH-A2_Dashboard_Views.md, MULTI_AGENT_GUIDE.md, ORCHESTRATION_SETUP.md, PROJECT_STATUS.md, QUICK_REFERENCE.md, QUICK_START.md and START_HERE.md.
2. WHEN an obsolete document contains information that remains accurate for Conductor, THE Repository SHALL carry that information into a document under `docs/` before the obsolete document is removed.
3. THE Repository SHALL contain neither the `supervisor/` package nor the `supervisor.db` file.
4. THE Repository SHALL contain none of the files build_err.txt, build_log.txt and build_out.txt, nor the root scripts broadcast_task.ps1, send_message.ps1 and test_agents.ps1.
5. THE Repository SHALL contain exactly one Scheduler implementation, and the duplicate job logic currently in app/worker.py SHALL be removed.
6. THE Repository SHALL exclude `__pycache__` directories, database files, log files and the `.env` file from version control through `.gitignore`.
7. THE Repository SHALL contain no commented-out code and no module, function or class that is unreferenced by application code, tests or scripts.

### Requirement 4: Code Standards

**User Story:** As a developer, I want enforced code standards, so that the rebuilt codebase stays readable, typed and safe.

#### Acceptance Criteria

1. THE Repository SHALL keep every source file (Python, JavaScript, CSS, HTML) under 300 lines.
2. THE Repository SHALL keep every Python and JavaScript function under 50 lines.
3. THE Repository SHALL provide type annotations for every Python function parameter and return value.
4. THE Backend SHALL emit logs only through structured logging with named fields, and the Repository SHALL contain no `print` calls in service source code.
5. THE Repository SHALL read environment configuration only inside the Config_Settings module, and domain code SHALL contain no direct reads of `os.environ` or `os.getenv`.
6. THE Backend SHALL open every database session through a context manager that commits or rolls back and closes the session.
7. THE Backend SHALL pass every value in a SQL statement as a bound parameter.
8. THE Repository SHALL contain no em-dash (U+2014) or en-dash (U+2013) characters in any tracked file.
9. THE Backend SHALL raise typed domain exceptions for domain errors, and THE API_Server SHALL map each domain exception type to a documented HTTP status code and a structured error body.
10. THE Verification_Script SHALL check criteria 1, 2, 4, 5 and 8 of this requirement and report each violation with file path and line number.

### Requirement 5: Configuration

**User Story:** As an Operator, I want all configuration in one documented place without secrets in source, so that I can configure Conductor safely on my machine.

#### Acceptance Criteria

1. THE Backend SHALL load all configuration through the Config_Settings object from environment variables and the `.env` file.
2. THE Repository SHALL contain a `.env.example` file that lists every Config_Settings field with a description and a non-secret placeholder or default value.
3. IF a required Config_Settings field is missing or invalid at startup, THEN THE Backend SHALL exit with a non-zero status and an error message naming the field, without including any secret value in the message.
4. WHEN the Operator changes a Runtime_Setting, THE Backend SHALL validate the value against the allowed range in the Default Operating Parameters, persist the value, and apply the value from the next scheduling or decision cycle.
5. IF a Runtime_Setting value is outside the allowed range, THEN THE API_Server SHALL reject the change with a validation error naming the allowed range.
6. THE Backend SHALL read the Ollama base URL, database URL, bind addresses and ports from Config_Settings.

### Requirement 6: Database Migrations

**User Story:** As an Operator, I want schema changes applied through managed migrations, so that new columns exist in PostgreSQL and routes stop failing with server errors.

#### Acceptance Criteria

1. THE Migration_Runner SHALL manage the database schema through numbered, ordered migration files stored in the Repository.
2. WHEN the Backend starts, THE Migration_Runner SHALL apply all pending migrations before the API_Server accepts requests.
3. WHEN the Migration_Runner applies all migrations to an empty database, THE Migration_Runner SHALL produce a schema that contains every table, column, index and foreign key defined by the Backend domain models.
4. WHEN the Migration_Runner runs against a database already at the latest revision, THE Migration_Runner SHALL make no schema change.
5. IF a migration fails, THEN THE Migration_Runner SHALL roll back that migration, log the migration identifier and error, and THE Backend SHALL exit without serving requests.
6. THE Migration_Runner SHALL provide a downgrade step for every migration.
7. IF the database schema differs from the Backend domain models, THEN THE Verification_Script SHALL report a schema drift failure listing the differing tables and columns.

### Requirement 7: Clean Wipe and Reseed During Rollout

**User Story:** As an Operator, I want the current test data wiped and reseeded cleanly, so that the rebuilt system starts from a known state without the "__deleted__" placeholder or stale records.

#### Acceptance Criteria

1. WHEN the Operator runs the Rollout_Script, THE Rollout_Script SHALL write a database backup file to a configured backup directory before making any destructive change.
2. IF the backup step fails, THEN THE Rollout_Script SHALL exit with a non-zero status without modifying the database.
3. THE Rollout_Script SHALL require an explicit confirmation argument before wiping data, and SHALL exit without changes when the argument is absent.
4. WHEN the Operator confirms the wipe, THE Rollout_Script SHALL remove all existing rows from all Conductor tables, including the "__deleted__" placeholder Agent.
5. WHEN the wipe completes, THE Rollout_Script SHALL seed three Agents with display names "Kiro", "VS Code Cline" and "Antigravity Cline", each with its IDE runtime type and no role or purpose text, two Projects (this Repository as Project "Conductor" and Content_Factory as Project "Content Factory" marked as the primary managed Project), the three seeded Agents as authorized Agents of Content_Factory, and zero Tasks.
6. THE Rollout_Script SHALL read seed values, including both Project root paths (for example `C:\MyProjects\Zion\content-factory` for Content_Factory), from a seed configuration file, and THE Repository SHALL contain no seed root path or secret in source code.
7. WHEN the Rollout_Script reseeds a database that already contains exactly the seed data, THE Rollout_Script SHALL leave the database in the same state (idempotent reseed).

### Requirement 8: Project Registration and Management

**User Story:** As an Operator, I want to register and manage multiple projects and workspaces, so that Conductor can coordinate work across all my codebases.

#### Acceptance Criteria

1. WHEN the Operator registers a Project with a name, absolute root path, repository URL, branch, test commands, quality rules and authorized Agents, THE Project_Service SHALL persist the Project and return the Project identifier.
2. IF a Project registration has a root path that is not an absolute path, or a name or root path already used by another Project, THEN THE Project_Service SHALL reject the registration with a validation error naming the field.
3. WHEN the Operator edits a Project, THE Project_Service SHALL persist the changes and record the before and after values in the Audit_Log.
4. IF the Operator requests deletion of a Project that has Tasks in a non-terminal status, THEN THE Project_Service SHALL reject the deletion and list the blocking Tasks.
5. WHEN the Operator confirms deletion of a Project whose Tasks are all in a terminal status, THE Project_Service SHALL delete the Project and its Tasks, and SHALL retain the related Audit_Log entries.
6. THE Dashboard SHALL provide a Projects view that lists Projects and supports create, edit, delete, authorized Agent management, Autonomous_Mode toggle and Project pause, each calling the corresponding API_Server operation.

### Requirement 9: Project Scope Isolation

**User Story:** As an Operator, I want hard scope isolation between projects, so that an agent only receives and acts on work inside projects it is authorized for.

#### Acceptance Criteria

1. THE Task_Service SHALL dispatch a Task only to an Agent listed in the authorized Agents of the Task's Project.
2. IF an Agent requests Tasks, Messages, Project details or Quality_Gate data for a Project outside its Project_Scope, THEN THE Backend SHALL reject the request with an authorization error and record the attempt in the Audit_Log.
3. WHEN a Task is created or edited, THE Task_Service SHALL normalize each Touches path relative to the Project root, and SHALL reject any path that is absolute outside the Project root or that resolves outside the Project root through parent directory segments.
4. WHEN a Runtime_Adapter starts an agent execution for a Task, THE Runtime_Adapter SHALL set the execution working directory to the root path of the Task's Project.
5. IF an Agent reports a result that lists a modified file path outside the Task's Project root, THEN THE Task_Service SHALL move the Task to blocked, record a scope violation in the Audit_Log, and create a Needs_Attention_Item.
6. WHERE an Agent uses Wake_Up_Mode loop_prompt, THE Task_Service SHALL dispatch to that Agent only Tasks of the Project whose root path matches the Agent's current workspace binding.
7. WHEN the Operator removes an Agent from a Project's authorized Agents, THE Task_Service SHALL stop new dispatch of that Project's Tasks to that Agent and create a Needs_Attention_Item for each in-progress Task of that Agent in that Project.

### Requirement 10: Project Context Switching in the Dashboard

**User Story:** As an Operator, I want to switch project context in the Dashboard, so that I can focus on one project without clutter from others.

#### Acceptance Criteria

1. THE Dashboard SHALL display a project selector on every view, offering each registered Project and an "All projects" option.
2. WHEN the Operator selects a Project, THE Dashboard SHALL filter every project-scoped view to that Project.
3. THE Dashboard SHALL persist the selected project context in browser local storage and restore the selection on reload.
4. IF the persisted project context refers to a Project that no longer exists, THEN THE Dashboard SHALL select "All projects".
5. WHEN the Operator changes the project context, THE Dashboard SHALL change no Backend state.

### Requirement 11: Autonomous Mode and Project Pause

**User Story:** As an Operator, I want a per-project autonomous switch and pause, so that I control where the Orchestrator acts without asking me.

#### Acceptance Criteria

1. THE API_Server SHALL provide an operation that sets Autonomous_Mode ON or OFF for one Project, and THE Project_Service SHALL persist the value.
2. WHEN a Project is created, THE Project_Service SHALL set Autonomous_Mode to OFF.
3. WHILE a Project has Autonomous_Mode OFF, THE Orchestrator SHALL record each validated Action for that Project as a Proposal and execute the Action only after Operator approval.
4. IF no Project has Autonomous_Mode ON, including when no Project exists, THEN THE Orchestrator SHALL execute no Action without Operator approval.
5. THE Orchestrator SHALL execute an Action without Operator approval only when the Action's target Project has Autonomous_Mode ON.
6. WHILE a Project is paused, THE Backend SHALL perform no new dispatch, no Orchestrator cycle and no Proposal execution for that Project.
7. WHILE a Project is paused, THE Backend SHALL accept progress reports, Lease renewals, Quality_Gate results and Task results for that Project's in-progress Tasks.
8. WHEN the Operator changes Autonomous_Mode or the pause state of a Project, THE Project_Service SHALL record the change with the actor in the Audit_Log and publish the change on the Event_Stream.

### Requirement 12: Global Emergency Stop

**User Story:** As an Operator, I want a global emergency stop, so that I can halt all new work instantly without destroying work that is in progress.

#### Acceptance Criteria

1. WHEN the Operator activates the Emergency_Stop and confirms, THE Backend SHALL block all new Task dispatch, Orchestrator Action execution, Scheduler dispatch Jobs and Runtime_Adapter wake-ups across all Projects within 2 seconds.
2. WHILE the Emergency_Stop is active, THE Backend SHALL accept progress reports, Lease renewals, Quality_Gate results and Task results for in-progress Tasks, and SHALL cancel no in-progress Task.
3. WHILE the Emergency_Stop is active, THE Watchdog SHALL record Findings and SHALL execute no recovery Action that dispatches or reassigns work.
4. WHILE the Emergency_Stop is active, THE Inbox SHALL continue to deliver Operator-authored Messages to Agents.
5. THE Backend SHALL persist the Emergency_Stop state so that the state survives a Backend restart.
6. WHEN the Operator deactivates the Emergency_Stop and confirms, THE Backend SHALL resume dispatch and record the deactivation in the Audit_Log.
7. WHILE the Emergency_Stop is active, THE Dashboard SHALL display a persistent banner on every view stating that the Emergency_Stop is active.

### Requirement 13: Agent Registration and Identity

**User Story:** As a Team_Lead, I want to register with Conductor using only my identity and runtime facts, so that the Orchestrator, not my name, decides what I work on.

#### Acceptance Criteria

1. WHEN a Team_Lead registers, THE Agent_Registry SHALL store a display name, IDE runtime type, workspace root binding, reported capabilities, concurrency limit and Lifecycle_State.
2. THE Agent_Registry SHALL store no role, purpose or specialization attribute on Agent records.
3. WHEN a Team_Lead registers again with the identity of an existing Agent, THE Agent_Registry SHALL update the existing Agent record and create no duplicate Agent.
4. WHEN a Team_Lead reports capabilities, THE Agent_Registry SHALL store the capabilities as reported, with the report timestamp, and mark each capability as reported rather than verified.
5. WHEN an Agent registers, THE Backend SHALL issue an Agent_Credential bound to that Agent.
6. THE Agent_Registry SHALL contain no record representing the Orchestrator.

### Requirement 14: Agent Lifecycle States and Timestamps

**User Story:** As an Operator, I want each agent to show its real state with separate timestamps, so that I can tell connected agents from agents that are actually doing work.

#### Acceptance Criteria

1. THE Agent_Registry SHALL hold exactly one Lifecycle_State per Agent at any time, chosen from offline, connected, idle, notified, acknowledged, working, awaiting_review, reviewing, blocked, stalled, recovering and error.
2. THE Agent_Registry SHALL maintain separate last_heartbeat_at, last_delivery_at, last_ack_at and last_progress_at timestamps per Agent, and SHALL update each timestamp only on its own event type.
3. WHEN an Agent in the offline state sends a heartbeat, THE Agent_Registry SHALL set the Agent to connected.
4. WHILE an Agent is connected, holds a valid Listening_Proof, accepts work and is below its concurrency limit, THE Agent_Registry SHALL report the Agent as idle.
5. WHEN a Task delivery reaches an Agent, THE Agent_Registry SHALL set the Agent to notified; WHEN the Agent acknowledges the delivery, THE Agent_Registry SHALL set the Agent to acknowledged; WHEN the Agent reports the start of execution, THE Agent_Registry SHALL set the Agent to working.
6. WHEN an Agent submits a Task for review, THE Agent_Registry SHALL set the Agent to awaiting_review; WHEN an Agent starts a review assignment, THE Agent_Registry SHALL set the Agent to reviewing; WHEN an Agent reports a blocker, THE Agent_Registry SHALL set the Agent to blocked.
7. IF no heartbeat arrives from an Agent within the heartbeat_timeout, THEN THE Agent_Registry SHALL set the Agent to offline.
8. WHEN the Watchdog detects a stalled execution for an Agent, THE Agent_Registry SHALL set the Agent to stalled; WHEN recovery starts, THE Agent_Registry SHALL set the Agent to recovering; IF a Runtime_Adapter operation for the Agent fails, THEN THE Agent_Registry SHALL set the Agent to error with the failure reason.
9. WHEN an Agent's Lifecycle_State changes, THE Agent_Registry SHALL record the previous state, new state, cause and timestamp in the Agent history.
10. THE Agent_Registry SHALL compute each Agent's active task count from the Tasks that currently hold an active Lease for that Agent.

### Requirement 15: Listening-Proof Health Challenge

**User Story:** As an Operator, I want proof that an agent is listening, so that a heartbeat alone never makes an agent look ready for work.

#### Acceptance Criteria

1. WHEN a Listening_Challenge is due for a connected Agent, THE Backend SHALL send a Listening_Challenge with a single-use nonce through the Agent's delivery channel.
2. WHEN an Agent answers a Listening_Challenge with the matching nonce within the listening_challenge_window, THE Agent_Registry SHALL record a Listening_Proof with the timestamp and response latency.
3. IF an Agent does not answer a Listening_Challenge within the listening_challenge_window, THEN THE Agent_Registry SHALL record a failed challenge and keep the Agent in the connected state.
4. IF an Agent answers with a nonce that is unknown, already used or issued to a different Agent, THEN THE Agent_Registry SHALL reject the answer and record the rejection.
5. WHEN a Listening_Proof is older than the listening_proof_validity, THE Agent_Registry SHALL treat the Listening_Proof as expired and schedule a new Listening_Challenge.
6. WHILE an Agent is connected without a valid Listening_Proof, THE Dashboard SHALL label the Agent "connected but not listening".
7. WHEN the Operator requests a health challenge for an Agent from the Dashboard, THE Backend SHALL send a Listening_Challenge to that Agent within 2 seconds.

### Requirement 16: Agent Controls and Concurrency

**User Story:** As an Operator, I want to control each agent's intake of work, so that I can limit load and pause an agent when needed.

#### Acceptance Criteria

1. THE Task_Service SHALL keep the number of Tasks leased to an Agent at or below the Agent's concurrency limit.
2. WHEN the Operator or the Agent sets accepting-work to OFF, THE Task_Service SHALL dispatch no new Task to that Agent until accepting-work is set to ON.
3. WHEN the Operator pauses an Agent, THE Inbox SHALL hold new Task deliveries for that Agent in the queued state until the Operator resumes the Agent.
4. WHEN the Operator sends a prompt to an Agent from the Dashboard, THE Inbox SHALL create a Message to that Agent with the prompt text and the Operator as sender.
5. THE Dashboard SHALL provide send prompt, pause, resume, accepting-work toggle, health challenge and remove controls for each Agent, each calling the corresponding API_Server operation.

### Requirement 17: Agent Removal

**User Story:** As an Operator, I want deleted agents fully removed, so that no placeholder or ghost agent ever appears again.

#### Acceptance Criteria

1. WHEN the Operator requests removal of an Agent, THE Dashboard SHALL require confirmation before calling the removal operation.
2. WHEN the Operator confirms removal of an Agent, THE Agent_Registry SHALL delete the Agent record and SHALL create no placeholder Agent record.
3. WHEN an Agent is removed, THE Backend SHALL keep historical Task, Message and Audit_Log records, each storing the removed Agent's display name as a text snapshot and holding no reference to the deleted Agent record.
4. WHEN an Agent is removed, THE Task_Service SHALL release every Lease held by that Agent and return each affected Task to ready with a Task history entry naming the removal.
5. WHEN an Agent is removed, THE Inbox SHALL move every queued or delivered Message addressed to that Agent to dead_letter with the reason "recipient removed".
6. WHEN an Agent is removed, THE Backend SHALL invalidate the Agent's Agent_Credential and remove the Agent from every Project's authorized Agents.
7. THE Backend SHALL exclude removed Agents from every API_Server list, MCP_Server response, Orchestrator state snapshot and Dashboard view.
8. WHEN an Agent is removed, THE Event_Stream SHALL publish a removal event so that the Dashboard removes the Agent from all views within 2 seconds.

### Requirement 18: Durable Message Inbox

**User Story:** As a Team_Lead, I want a durable inbox, so that no message is lost when I disconnect or restart.

#### Acceptance Criteria

1. WHEN a sender submits a Message, THE Inbox SHALL persist the Message in the queued state before confirming acceptance to the sender.
2. THE Inbox SHALL move each Message only along the delivery states queued, delivered, acknowledged, executing, completed, failed, expired and dead_letter, and SHALL reject any other transition.
3. WHEN a sender submits a Message with an idempotency key already used by the same sender, THE Inbox SHALL return the existing Message and create no new Message.
4. IF a delivered Message is not acknowledged within the delivery_ack_timeout, THEN THE Inbox SHALL return the Message to queued and increment its delivery attempt count.
5. IF a Message reaches max_delivery_attempts without acknowledgement, THEN THE Inbox SHALL move the Message to dead_letter with the reason.
6. IF a Message is not acknowledged before the message_ttl elapses, THEN THE Inbox SHALL move the Message to expired.
7. WHEN an Agent reconnects, THE Inbox SHALL deliver all of that Agent's queued Messages in creation order within each priority level.
8. THE Inbox SHALL track an unread count per recipient, and WHEN a recipient marks a Message read, THE Inbox SHALL decrement that recipient's unread count.
9. THE Dashboard SHALL provide a Messages view that lists Messages per recipient with delivery state, unread markers and filters by Project, Agent and delivery state, and that supports retrying a dead_letter Message after confirmation.

### Requirement 19: Runtime Adapter Interface

**User Story:** As a developer, I want one adapter interface per IDE runtime, so that Conductor handles every IDE through the same operations and reports what each one supports.

#### Acceptance Criteria

1. THE Backend SHALL provide one Runtime_Adapter for each IDE runtime type: Kiro, VS Code Cline and Antigravity Cline.
2. THE Runtime_Adapter SHALL implement the operations connect, health, capabilities, dispatch, receive_result, cancel and recover.
3. THE Runtime_Adapter SHALL produce a Capability_Report that marks each operation supported, unsupported or unverified and states the Wake_Up_Mode.
4. IF the Backend invokes a Runtime_Adapter operation that the Capability_Report marks unsupported, THEN THE Runtime_Adapter SHALL return a typed unsupported-operation error, and THE Backend SHALL record the error in the Audit_Log.
5. IF a Runtime_Adapter operation does not complete within its configured timeout, THEN THE Runtime_Adapter SHALL return a typed timeout error.
6. THE Dashboard SHALL show each Agent's Capability_Report with the status of every operation and the Wake_Up_Mode.

### Requirement 20: Agent Wake-Up

**User Story:** As an Operator, I want Conductor to start an agent execution when work arrives, and to tell me honestly when an IDE cannot be woken, so that I never see false activity.

#### Acceptance Criteria

1. WHERE a Runtime_Adapter supports Wake_Up_Mode headless_cli, WHEN a Task is dispatched to an Agent without an active execution, THE Runtime_Adapter SHALL start a new agent execution on the host machine with the Task prompt in the Task's Project root.
2. WHEN a Runtime_Adapter starts an agent execution, THE Runtime_Adapter SHALL record the execution identifier, start time, exit status and captured result.
3. WHERE a Runtime_Adapter supports only Wake_Up_Mode loop_prompt, THE Backend SHALL deliver work through the Inbox and SHALL state in the Agent's Capability_Report that automatic wake-up is unsupported.
4. IF the CLI executable for a headless_cli Runtime_Adapter is not found or the execution fails to start, THEN THE Runtime_Adapter SHALL set the Agent to error with the reason and keep the Message in the queued state.
5. IF a Task already holds an active Lease, THEN THE Runtime_Adapter SHALL start no second execution for that Task.
6. THE Dashboard SHALL show an Agent as working only when an acknowledgement, progress report or execution record for the current Task exists within the stall_threshold.
7. THE Dashboard SHALL display each Agent's Wake_Up_Mode as "Headless CLI" or "Loop prompt (no automatic wake-up)".

### Requirement 21: Orchestrator Policy

**User Story:** As an Operator, I want the Orchestrator's role and rules defined in a versioned policy, so that I can see and trace how the project manager is instructed.

#### Acceptance Criteria

1. THE Repository SHALL store the Policy as a versioned document with a Policy version string, and THE Orchestrator SHALL load the Policy at Backend startup.
2. THE Policy SHALL define the Orchestrator responsibilities: plan ahead, decompose goals, assign Tasks, route independent reviews, check acceptance criteria and Quality_Gates, detect Touches_Overlap, reallocate stalled work, request research Tasks, and allocate Subagent counts to Team_Leads.
3. THE Policy SHALL define the JSON decision schema that the model output must conform to.
4. WHEN the Orchestrator produces a Decision, THE Orchestrator SHALL store the Policy version string in the Decision_Record.
5. THE Dashboard SHALL display the active Policy text and Policy version in the Orchestrator console.

### Requirement 22: Orchestrator Decision Cycle

**User Story:** As an Operator, I want the Orchestrator to run a continuous decision cycle for autonomous projects, so that work keeps moving without my intervention.

#### Acceptance Criteria

1. WHILE a Project has Autonomous_Mode ON, is not paused and the Emergency_Stop is inactive, THE Orchestrator SHALL run one decision cycle for that Project every orchestrator_cycle_interval.
2. THE Orchestrator SHALL execute each cycle in the order: load state, analyse, reason, validate, execute, record, reschedule.
3. THE Orchestrator SHALL resolve dependency readiness, Lease expiry recovery, retry scheduling, delivery nudges and assignments with exactly one eligible Agent through deterministic rules without model inference.
4. WHEN the analyse phase finds no ready Task, no open Finding and no pending goal for a Project, THE Orchestrator SHALL skip model inference and record the cycle as a no-op Decision_Record.
5. IF a Decision contains more Actions than max_actions_per_decision, THEN THE Decision_Validator SHALL reject the Actions beyond the limit with the reason "exceeds action cap".
6. IF a cycle for a Project is still running when the next cycle for that Project is due, THEN THE Orchestrator SHALL skip the due cycle and record the skip.
7. WHEN a cycle ends, whether it succeeded or failed, THE Orchestrator SHALL schedule the next cycle for that Project.
8. WHEN the Operator requests "run cycle now" for a Project from the Dashboard, THE Orchestrator SHALL start a cycle for that Project within 2 seconds, recording validated Actions as Proposals WHILE the Project has Autonomous_Mode OFF.

### Requirement 23: Orchestrator Action Validation

**User Story:** As an Operator, I want every model-proposed action validated before execution, so that a wrong model output can never damage my projects.

#### Acceptance Criteria

1. THE Orchestrator SHALL request model output as structured JSON constrained by the decision schema of the Policy.
2. THE Decision_Validator SHALL validate every proposed Action before execution, and THE Backend SHALL execute no Action that the Decision_Validator has not accepted.
3. IF model output does not parse against the decision schema, THEN THE Decision_Validator SHALL reject the whole output and THE Orchestrator SHALL use the Deterministic_Fallback for that cycle.
4. IF an Action references a Task, Agent or Project that does not exist or has been removed, THEN THE Decision_Validator SHALL reject the Action with a reason naming the missing entity.
5. IF an assign or reallocate Action targets an Agent that is not authorized for the Task's Project, is not accepting work, is paused, is at its concurrency limit, or lacks a valid Listening_Proof while using Wake_Up_Mode loop_prompt, THEN THE Decision_Validator SHALL reject the Action with the specific reason.
6. IF a route_review Action names a reviewer that is the implementing Agent of the Task, or the Team_Lead that created the Task as a Subagent_Task, THEN THE Decision_Validator SHALL reject the Action with the reason "reviewer must differ from implementer".
7. IF an assign Action would place a Task in progress whose Touches have a Touches_Overlap with another in-progress Task of the same Project, THEN THE Decision_Validator SHALL reject the Action and name the conflicting Task and paths.
8. IF an Action requests a Task status transition that the Task status model does not allow, or assigns a Task whose dependencies are not all done, THEN THE Decision_Validator SHALL reject the Action with the reason.
9. IF a spawn_subagent_task or allocate_team Action would exceed max_subagent_depth or max_team_size, THEN THE Decision_Validator SHALL reject the Action with the exceeded limit.
10. IF a verify Action targets a Task with a required Quality_Gate lacking a pass result or without an approved review, THEN THE Decision_Validator SHALL reject the Action and list the missing gates or review.
11. THE Decision_Validator SHALL validate the Actions of one Decision in order against the state that includes the effects of the earlier accepted Actions of the same Decision.
12. THE Backend SHALL interpret no part of model output as a shell command, code or file path to execute.

### Requirement 24: Decision Records

**User Story:** As an Operator, I want every decision recorded with its evidence, so that I can audit what the Orchestrator proposed, what was accepted and why.

#### Acceptance Criteria

1. WHEN a Decision completes, THE Orchestrator SHALL persist a Decision_Record with cycle identifier, Project, trigger (scheduled, manual, chat or planning), source (model, rules or fallback), model name, Policy version, inference latency in milliseconds, proposed Actions, accepted Actions, rejected Actions with reasons, execution outcomes and timestamps.
2. WHEN model inference is performed, THE Orchestrator SHALL store as inference latency the measured wall-clock duration of the inference call, and the stored value SHALL be greater than 0.
3. WHEN no model inference is performed, THE Orchestrator SHALL store the inference latency as empty.
4. THE Dashboard SHALL list Decision_Records in the Orchestrator console with filters by Project, source and trigger, and SHALL show the accepted and rejected Actions with reasons for each record.

### Requirement 25: Deterministic Fallback

**User Story:** As an Operator, I want a deterministic fallback when the local model fails, so that safe routine work continues even when inference is slow or broken.

#### Acceptance Criteria

1. IF model inference returns an error, exceeds the inference_timeout, the Ollama service is unreachable, or the output fails schema validation, THEN THE Orchestrator SHALL produce the Decision through the Deterministic_Fallback and record the failure reason.
2. THE Deterministic_Fallback SHALL produce only assign, nudge and recover Actions.
3. WHEN the Deterministic_Fallback assigns work, THE Deterministic_Fallback SHALL choose the oldest ready Task with all dependencies done and assign the Task to the eligible authorized Agent with the fewest active Tasks, breaking ties by Agent registration time.
4. FOR ALL identical Backend states, THE Deterministic_Fallback SHALL produce identical Decisions.
5. THE Decision_Validator SHALL validate Deterministic_Fallback Actions with the same rules as model Actions.
6. WHEN model inference fails orchestrator_failure_threshold consecutive times, THE Model_Manager SHALL mark Orchestrator health degraded and create a Needs_Attention_Item.

### Requirement 26: Model Discovery, Selection and Health

**User Story:** As an Operator, I want to choose the orchestrator model from the models installed in Ollama, so that I can trade speed for quality on my hardware without editing files.

#### Acceptance Criteria

1. WHEN the Settings view opens or the Operator requests a refresh, THE Model_Manager SHALL list the models installed in the Ollama service.
2. THE Model_Manager SHALL use qwen2.5:7b as the default selected model.
3. WHEN the Operator selects a discovered model in the Settings view, THE Model_Manager SHALL persist the selection and use the selected model from the next Decision.
4. IF the Operator selects a model that the Ollama service does not report as installed, THEN THE Model_Manager SHALL reject the selection with an error naming the model.
5. WHEN the Backend starts or the selected model changes, THE Model_Manager SHALL send a warm-up request to the selected model and record the warm-up result and duration.
6. THE Model_Manager SHALL report health with Ollama reachability, selected model presence, last inference latency, last error and consecutive failure count, and THE Dashboard SHALL display the health in the Command Center and Settings views.
7. IF the selected model is no longer installed, THEN THE Model_Manager SHALL mark Orchestrator health degraded, and THE Orchestrator SHALL use the Deterministic_Fallback until the Operator selects an installed model.
8. THE Orchestrator SHALL operate with any discovered model, including qwen2.5:3b, using the same decision schema and Decision_Validator rules.

### Requirement 27: Orchestrator Console, Chat and Goal Planning

**User Story:** As an Operator, I want to chat with the Ollama project manager, ask it to plan goals, and approve or reject its proposals, so that I stay in control of non-autonomous projects.

#### Acceptance Criteria

1. WHEN the Operator sends a chat message in the Orchestrator console, THE Orchestrator SHALL reply using a state snapshot of the selected project context.
2. THE Orchestrator SHALL persist chat history per Project, and THE Dashboard SHALL show the persisted history after reload.
3. WHEN a chat reply contains proposed Actions, THE Decision_Validator SHALL validate the Actions and THE Dashboard SHALL show each accepted Action as a Proposal with approve and reject controls.
4. WHEN the Operator approves a Proposal, THE Decision_Validator SHALL re-validate the Proposal against current state, and THE Backend SHALL execute the Proposal only if re-validation succeeds.
5. IF re-validation of an approved Proposal fails, THEN THE Dashboard SHALL show the rejection reasons and THE Backend SHALL execute nothing.
6. WHEN the Operator rejects a Proposal, THE Orchestrator SHALL record the rejection and the optional Operator reason in the Decision_Record.
7. IF a Proposal is neither approved nor rejected within the proposal_ttl, THEN THE Orchestrator SHALL mark the Proposal expired.
8. WHEN the Operator submits a goal for a Project, THE Orchestrator SHALL produce a Plan whose Tasks each have a title, description, acceptance criteria, Touches and dependencies, and SHALL persist the Plan with the Project identifier.
9. WHEN the Operator approves a Plan, THE Task_Service SHALL create the Plan's Tasks with the plan identifier and the declared dependencies.
10. IF model inference fails during a chat or planning request, THEN THE Dashboard SHALL show the failure reason, and THE Orchestrator SHALL produce no fallback Plan.

### Requirement 28: Subagents and Teams

**User Story:** As a Team_Lead, I want to split my task into subagent tasks within limits set by the Orchestrator, so that parallel work stays conflict-free and rolls up to my parent task.

#### Acceptance Criteria

1. WHEN the Team_Lead assigned to a Task creates a Subagent_Task under that Task, THE Task_Service SHALL store the Subagent_Task with the parent Task identifier and the parent's Project.
2. IF a Subagent_Task would exceed max_subagent_depth from the root Task, THEN THE Task_Service SHALL reject the Subagent_Task with the depth limit.
3. WHEN the Orchestrator executes an allocate_team Action for a Task, THE Task_Service SHALL store the allocated team size for that Task, capped at max_team_size.
4. IF a Team_Lead requests more concurrently active Subagent_Tasks under one parent Task than the allocated team size, THEN THE Task_Service SHALL reject the request with the allocated limit.
5. WHERE a parent Task declares Touches, THE Task_Service SHALL reject a Subagent_Task whose Touches lie outside the parent Task's Touches.
6. WHEN a Team_Lead submits a parallel batch of Subagent_Tasks, THE Task_Service SHALL reject the batch if any two Subagent_Tasks in the batch, or any Subagent_Task and another in-progress Task of the same Project, have a Touches_Overlap, and SHALL name the conflicting paths.
7. THE Task_Service SHALL keep a parent Task out of awaiting_review until every Subagent_Task under the parent is in a terminal status.
8. WHEN a Subagent_Task reaches a terminal status, THE Task_Service SHALL add the Subagent_Task status and result summary to the parent Task's roll-up and notify the parent's Team_Lead through the Inbox.
9. THE Task_Service SHALL attribute every Subagent_Task to the Team_Lead that created the Subagent_Task.
10. THE Dashboard SHALL show each Team_Lead's active Subagent_Tasks in the Agents view and the parent and child tree on each Task.

### Requirement 29: Task Model and Lifecycle

**User Story:** As an Operator, I want tasks with explicit statuses, dependencies, acceptance criteria and history, so that progress is traceable and filtering is reliable.

#### Acceptance Criteria

1. THE Task_Service SHALL store for each Task the Project, title, description, status, priority, assignee, reviewer, dependencies, acceptance criteria, Touches, plan identifier, parent Task identifier, attempt count and timestamps.
2. THE Task_Service SHALL hold each Task in exactly one status from pending, ready, assigned, in_progress, awaiting_review, in_review, changes_requested, blocked, done, failed and cancelled, where done, failed and cancelled are terminal.
3. IF a requested Task status transition is not allowed by the Task status model, THEN THE Task_Service SHALL reject the transition with an error naming the current and requested status.
4. WHEN all dependencies of a pending Task are done, THE Task_Service SHALL move the Task to ready.
5. IF a Task dependency would create a dependency cycle or reference a Task in another Project, THEN THE Task_Service SHALL reject the dependency.
6. WHEN any Task field or status changes, THE Task_Service SHALL record the actor, timestamp, and before and after values in the Task history.
7. WHEN Tasks are listed with any combination of Project, Agent and status filters, THE Task_Service SHALL return only Tasks matching all supplied filters.
8. WHEN the conflict query is requested for a Project, THE Task_Service SHALL return every pair of non-terminal Tasks with a Touches_Overlap and the overlapping paths.
9. THE Task_Service SHALL move a Task to done only when every required Quality_Gate has a pass result, the review is approved, and the acceptance criteria are marked verified.

### Requirement 30: Quality Gates and Review

**User Story:** As an Operator, I want quality gates and independent review recorded per task, so that nothing is marked done without evidence.

#### Acceptance Criteria

1. THE Project_Service SHALL store, per Project, the list of required Quality_Gates derived from the Project's test commands and quality rules.
2. WHEN an Agent reports a Quality_Gate result for a Task, THE Task_Service SHALL persist the gate name, pass or fail outcome, evidence text, reporting Agent and timestamp, and SHALL keep earlier results for the same gate.
3. IF a Quality_Gate result is reported without evidence text, THEN THE Task_Service SHALL reject the result.
4. WHEN a reviewer Agent submits a review verdict of changes requested with comments, THE Task_Service SHALL move the Task to changes_requested and notify the implementing Agent through the Inbox.
5. WHEN the Orchestrator executes a quality_reject Action, THE Task_Service SHALL move the Task to changes_requested and store the rejection reasons in the Task history.
6. THE Dashboard SHALL display the latest Quality_Gate results on each Task card and the full result history in the Task detail.

### Requirement 31: Task Leases

**User Story:** As an Operator, I want in-progress work protected by leases, so that stuck work is recovered and recovered work never runs twice.

#### Acceptance Criteria

1. WHEN a Task enters in_progress, THE Task_Service SHALL issue to the assigned Agent a Lease with an expiry of task_lease_duration and a fencing token greater than every earlier fencing token for that Task.
2. THE Task_Service SHALL allow at most one active Lease per Task.
3. WHEN the Lease holder reports progress or renews the Lease, THE Task_Service SHALL extend the Lease expiry by task_lease_duration from the time of the report.
4. IF a report, renewal or result carries a fencing token lower than the current fencing token of the Task, THEN THE Task_Service SHALL reject the submission and record the stale submission in the Task history.
5. WHEN a Lease expires, THE Watchdog SHALL start the recovery procedure of Requirement 33.

### Requirement 32: Persistent Scheduler

**User Story:** As an Operator, I want a durable scheduler whose recurring jobs keep running across restarts, so that orchestration and monitoring never silently stop.

#### Acceptance Criteria

1. THE Scheduler SHALL persist every Job in the database and SHALL run Jobs inside the Backend process independently of any Dashboard session.
2. WHEN a run of a recurring Job ends with success or failure, THE Scheduler SHALL compute and persist the next run time of that Job.
3. THE Scheduler SHALL scope run idempotency to the combination of Job and scheduled run time, so that a new run of a recurring Job is never blocked by an earlier running or completed run.
4. WHEN the Backend restarts after recurring Job runs were missed, THE Scheduler SHALL execute one catch-up run per Job and then resume the normal interval.
5. WHEN the Scheduler starts a Job run, THE Scheduler SHALL take a Lease on the run, and IF the run Lease expires before completion, THEN THE Scheduler SHALL make the run eligible again without allowing two concurrent executions of the same run.
6. IF a Job run fails, THEN THE Scheduler SHALL retry the run with exponential backoff from job_backoff_base up to job_backoff_cap, and after job_max_attempts failures SHALL move the run to dead_letter.
7. WHEN the Operator cancels a Job, THE Scheduler SHALL execute no further runs of that Job.
8. WHEN the Operator pauses the Scheduler or a single Job, THE Scheduler SHALL persist the pause state, and WHILE paused SHALL start no run of the affected Jobs, including after a Backend restart.
9. THE Scheduler SHALL record the time of each tick, and IF no tick occurs within twice the scheduler_tick_interval, THEN THE Dashboard SHALL show the Scheduler as stale.
10. THE Dashboard SHALL provide a Scheduler view listing each Job with status, next run time, last run time, last outcome and failure count, with controls for pause, resume, run now, retry dead_letter, cancel and editing intervals, each calling the corresponding API_Server operation.

### Requirement 33: Watchdog and Evidence-Based Recovery

**User Story:** As an Operator, I want a watchdog that detects stuck agents and work and recovers with evidence, so that work keeps flowing without duplicate execution.

#### Acceptance Criteria

1. THE Watchdog SHALL detect missing heartbeats beyond heartbeat_timeout, deliveries unacknowledged beyond delivery_ack_timeout, executions without progress beyond stall_threshold, expired Leases, and idle Agents while ready Tasks exist in their Project_Scope.
2. WHEN the Watchdog detects a condition, THE Watchdog SHALL create one Finding with the evidence timestamps and thresholds, and SHALL create no second open Finding for the same condition and target.
3. WHEN a Lease expires, THE Watchdog SHALL invoke the Runtime_Adapter recover operation for the Lease holder and wait the recovery_window before reassigning the Task.
4. IF the Lease holder reports progress within the recovery_window, THEN THE Watchdog SHALL renew the Lease and resolve the Finding without reassignment.
5. WHEN the Watchdog reassigns a Task after recovery fails, THE Task_Service SHALL revoke the prior Lease, increment the fencing token and the attempt count, and THE Runtime_Adapter SHALL cancel the prior execution where cancel is supported.
6. WHEN the Watchdog detects an idle Agent while ready Tasks exist, THE Watchdog SHALL trigger an Orchestrator cycle for each affected Project with Autonomous_Mode ON and create a Needs_Attention_Item for each affected Project with Autonomous_Mode OFF.
7. WHEN the condition of an open Finding no longer holds, THE Watchdog SHALL mark the Finding resolved with the resolution time.
8. THE Watchdog SHALL record every recovery Action and its outcome in the Audit_Log.

### Requirement 34: MCP Server Toolset

**User Story:** As a Team_Lead, I want a complete and correct MCP toolset scoped to my identity and projects, so that every tool I call does what it says.

#### Acceptance Criteria

1. THE MCP_Server SHALL provide tools in the groups identity (register, whoami, heartbeat, accepting-work toggle, Listening_Challenge answer), inbox (fetch, acknowledge, mark executing, complete, fail, mark read, message the Operator), tasks (list assigned Tasks, start, report progress, renew Lease, report blocker, submit for review, report result), review (list review assignments, submit verdict), subagents (create Subagent_Task, create parallel batch, list children, report child result), projects (list authorized Projects, get Project rules and Quality_Gates), quality (report Quality_Gate result) and reporting (report activity, report research findings).
2. THE MCP_Server SHALL implement every tool by invoking an API_Server operation that performs the described behavior, and THE MCP_Server SHALL contain no stub or placeholder tool.
3. THE MCP_Server SHALL bind each session to exactly one Agent through the Agent_Credential, and SHALL perform every tool call as that Agent.
4. IF a tool call references an Agent other than the session's Agent, or a Project or Task outside the session Agent's Project_Scope, THEN THE MCP_Server SHALL reject the call with a typed authorization error.
5. IF the underlying API_Server operation fails, THEN THE MCP_Server SHALL return a structured error with the error type and message, and SHALL report no success.
6. THE Repository SHALL document every MCP_Server tool with its parameters, result, errors and mapped API_Server operation in `docs/`.

### Requirement 35: Dashboard Architecture

**User Story:** As a developer, I want the Dashboard split into small vanilla JavaScript modules with no build step, so that it stays neat, modular and easy to change.

#### Acceptance Criteria

1. THE Dashboard SHALL be implemented in vanilla JavaScript ES modules, HTML and CSS, served by the Backend without a build step.
2. THE Dashboard SHALL place each view in its own module and shared concerns (API client, Event_Stream client, state store, formatting, components) in separate shared modules.
3. THE Dashboard source SHALL contain no API_Token, Agent_Credential, Project path or host-specific value.
4. THE Dashboard SHALL connect every control to a real API_Server operation, and SHALL contain no placeholder control.
5. WHEN a list or view has no data, THE Dashboard SHALL show an empty state that explains what the view shows and how to populate the view.
6. IF an API_Server request fails, THEN THE Dashboard SHALL show an error state with the error message and a retry control.
7. WHEN the Operator triggers a destructive action (remove Agent, delete Project, cancel Task, cancel Job, retry or purge dead_letter, activate or deactivate Emergency_Stop), THE Dashboard SHALL require confirmation that names the target before calling the API_Server.

### Requirement 36: Dashboard Theme and Accessibility

**User Story:** As an Operator, I want a new black and dark blue glassmorphism theme that remains accessible, so that the Dashboard looks distinct and stays readable.

#### Acceptance Criteria

1. THE Dashboard SHALL use a black and dark blue glassmorphism theme with frosted translucent panels, subtle borders and subtle glow, defined through shared CSS custom properties.
2. THE Dashboard SHALL meet WCAG 2.1 AA contrast: at least 4.5:1 for normal text, at least 3:1 for large text, and at least 3:1 for user interface components and focus indicators.
3. THE Dashboard SHALL show a visible focus indicator on every interactive element and SHALL make every control operable by keyboard.
4. THE Dashboard SHALL convey every state (Lifecycle_State, Task status, delivery state, health) with a text label in addition to color.
5. THE Dashboard SHALL use a desktop-first layout optimized for viewport widths of 1280 pixels and above, and SHALL remain operable without page-level horizontal scrolling down to 768 pixels.
6. WHERE the browser does not support backdrop filtering or the Operator prefers reduced transparency, THE Dashboard SHALL render opaque panels that keep the contrast ratios of criterion 2.
7. WHERE the Operator prefers reduced motion, THE Dashboard SHALL disable non-essential animation.

### Requirement 37: Command Center View

**User Story:** As an Operator, I want a Command Center overview, so that I see system health, autonomy, agents, queues and problems at a glance.

#### Acceptance Criteria

1. THE Dashboard SHALL show in the Command Center the health of the API_Server, database, Ollama service, selected model, Scheduler and MCP_Server.
2. THE Dashboard SHALL show in the Command Center the Autonomous_Mode, pause state and Emergency_Stop state for each Project.
3. THE Dashboard SHALL show in the Command Center the Agents grouped by Lifecycle_State.
4. THE Dashboard SHALL show in the Command Center the queue depth as counts of ready Tasks, queued Messages, dead_letter Messages and due Jobs.
5. THE Dashboard SHALL show in the Command Center the open Needs_Attention_Items, each linking to its target.
6. THE Dashboard SHALL show in the Command Center an Activity_Feed that excludes heartbeat events, Listening_Challenge events and no-op Decision_Records.

### Requirement 38: Agents View

**User Story:** As an Operator, I want an Agents view that separates connection from execution, so that I know which team leads are reachable and which are working.

#### Acceptance Criteria

1. THE Dashboard SHALL show for each Agent the display name, IDE runtime type, connection state (offline, connected but not listening, listening), Lifecycle_State, Wake_Up_Mode, current Task, active Subagent_Tasks, concurrency usage and the timestamps last_heartbeat_at, last_delivery_at, last_ack_at and last_progress_at.
2. THE Dashboard SHALL show the Agent controls of Requirement 16 on each Agent.
3. WHEN an Agent's state changes, THE Dashboard SHALL update the Agents view from the Event_Stream within 2 seconds of the change.

### Requirement 39: Task Board View

**User Story:** As an Operator, I want a kanban task board, so that I can see, filter, create and edit tasks across projects and agents.

#### Acceptance Criteria

1. THE Dashboard SHALL show Tasks in kanban columns by Task status.
2. THE Dashboard SHALL filter the Task board by Project, Agent and status in any combination.
3. THE Dashboard SHALL provide create and edit forms for Tasks with title, description, priority, acceptance criteria, Touches, dependencies and reviewer.
4. WHEN the Operator moves a Task to another status, THE Dashboard SHALL request the transition from the API_Server and, IF the API_Server rejects the transition, THEN THE Dashboard SHALL return the Task to its column and show the rejection reason.
5. THE Dashboard SHALL show on each Task card the dependencies, Quality_Gate status, assignee, reviewer and plan grouping.

### Requirement 40: Activity, Audit and Settings Views

**User Story:** As an Operator, I want searchable audit history and one place for settings, so that I can investigate events and configure Conductor without editing files.

#### Acceptance Criteria

1. THE Dashboard SHALL provide an Activity view that searches the Audit_Log by text and filters by Project, Agent, actor type, event type and time range.
2. WHEN the Operator requests an export from the Activity view, THE API_Server SHALL return the filtered Audit_Log entries as CSV or JSON as selected.
3. THE Dashboard SHALL provide a Settings view for model selection, Runtime_Settings editing and API_Token entry.
4. WHEN the Operator saves a Runtime_Setting in the Settings view, THE Dashboard SHALL show the saved value returned by the API_Server or the validation error.

### Requirement 41: Live Updates

**User Story:** As an Operator, I want the Dashboard to update live and recover after disconnects, so that what I see always matches the Backend.

#### Acceptance Criteria

1. WHEN any state change occurs through an API_Server route, the MCP_Server, the Scheduler, the Watchdog or the Orchestrator, THE Event_Stream SHALL publish an event for the change within 2 seconds.
2. IF the Event_Stream connection drops, THEN THE Dashboard SHALL reconnect with a backoff starting at 1 second and doubling up to 30 seconds.
3. WHEN the Dashboard reconnects to the Event_Stream, THE Dashboard SHALL fetch a full state snapshot and replace its local state with the snapshot.
4. THE Dashboard SHALL show the Event_Stream connection status on every view.
5. IF an Event_Stream connection attempt lacks a valid API_Token, THEN THE Event_Stream SHALL refuse the connection.

### Requirement 42: Audit Log and Activity

**User Story:** As an Operator, I want an append-only audit log of meaningful events, so that I can reconstruct what happened and who did it.

#### Acceptance Criteria

1. WHEN a state-changing operation completes or fails, THE Audit_Log SHALL record the actor type (Operator, Agent, Orchestrator, Scheduler or Watchdog), actor name, action, target, Project, outcome and timestamp.
2. THE Audit_Log SHALL accept new entries only, and THE API_Server SHALL provide no operation that edits or deletes Audit_Log entries.
3. THE Backend SHALL record heartbeats as timestamp updates on the Agent only, and SHALL create no Audit_Log entry per heartbeat.

### Requirement 43: API Correctness for Audited Defects

**User Story:** As a developer, I want the audited API defects fixed and guarded by checks, so that they cannot return.

#### Acceptance Criteria

1. THE API_Server SHALL register exactly one handler per HTTP method and path combination, and IF a duplicate registration exists at startup, THEN THE Backend SHALL exit with an error naming the method and path.
2. WHEN a client requests the Task conflict query path, THE API_Server SHALL route the request to the conflict query and not to the single-Task lookup.
3. WHEN a client requests a Plan for a Project, THE API_Server SHALL pass the Project identifier to the Orchestrator and persist the resulting Plan.
4. IF a request fails validation or references a missing entity, THEN THE API_Server SHALL respond with a 4xx status and a structured error body.
5. THE API_Server SHALL publish the Event_Stream events of Requirement 41 from synchronous and asynchronous route handlers alike.

### Requirement 44: Security

**User Story:** As an Operator, I want secrets kept out of code, messages and logs and the service bound to my machine, so that running Conductor does not expose my projects.

#### Acceptance Criteria

1. THE Repository SHALL contain no API_Token or Agent_Credential value in Dashboard source, scripts, documentation or agent bootstrap prompts.
2. WHEN the Dashboard loads without a stored API_Token, THE Dashboard SHALL prompt the Operator for the API_Token once and store the API_Token in browser local storage.
3. THE Dashboard SHALL let the Operator replace or clear the stored API_Token in the Settings view.
4. THE Backend SHALL redact API_Token and Agent_Credential values from Message bodies, log records, Audit_Log entries, Decision_Records and Event_Stream payloads.
5. IF a request to the API_Server, MCP_Server or Event_Stream lacks a valid API_Token or Agent_Credential, THEN THE Backend SHALL reject the request with an authentication error.
6. THE Backend SHALL validate every request body against its schema and SHALL verify that every referenced identifier exists and lies within the caller's scope before acting.
7. THE Backend SHALL bind the API_Server port 7050, the MCP_Server port 7051 and the database port to the loopback address 127.0.0.1 on the host.
8. THE API_Server SHALL accept cross-origin requests only from the Dashboard origin.

### Requirement 45: Testing and Verification

**User Story:** As a developer, I want automated tests and a verification script that prove behavior against real components, so that success is never claimed from mocks alone.

#### Acceptance Criteria

1. THE Test_Suite SHALL include automated tests for Agent Lifecycle_State transitions, Agent removal, Inbox delivery states, Task Leases and fencing, Scheduler rescheduling across a Backend restart, migrations from an empty database to the latest revision and back, Project scope isolation, Decision_Validator rejections, Deterministic_Fallback determinism and MCP_Server tool mapping.
2. THE Test_Suite SHALL run the migration and Scheduler tests against a real PostgreSQL 16 database.
3. THE Test_Suite SHALL verify that every registered MCP_Server tool maps to an existing API_Server operation and completes a call against a running test Backend.
4. THE Repository SHALL provide a single documented command that runs the Test_Suite once without watch mode.
5. THE Verification_Script SHALL check API_Server, MCP_Server, database, Scheduler and Ollama health, migration revision, selected model presence, MCP_Server tool enumeration and the code standards of Requirement 4.
6. THE Verification_Script SHALL report each IDE integration as verified only after observing a real dispatch and result round trip with that IDE, as unsupported when the Capability_Report marks dispatch unsupported, and as unverified otherwise.
7. IF any Verification_Script check fails, THEN THE Verification_Script SHALL exit with a non-zero status and list each failed check.

### Requirement 46: Documentation

**User Story:** As an Operator, I want accurate documentation and per-IDE bootstrap prompts, so that I can set up Conductor and connect each IDE without guessing or pasting secrets.

#### Acceptance Criteria

1. THE Repository SHALL contain a README.md that describes Conductor's purpose, architecture, setup, ports, configuration, run commands, test command and verification command.
2. THE Repository SHALL contain a CHANGELOG.md in Keep a Changelog format with an entry for the rebuild version that lists the audited defects fixed.
3. THE Repository SHALL contain, under `docs/`, one connection guide each for Kiro, VS Code Cline and Antigravity Cline, stating the Wake_Up_Mode, the supported and unsupported Runtime_Adapter operations, and the known limitations.
4. THE Repository SHALL contain one agent bootstrap prompt per IDE that refers to the Agent_Credential through a configuration reference and contains no secret value and no role assignment.
5. THE Repository SHALL contain, under `docs/`, an Operator guide covering Autonomous_Mode, Project pause, Emergency_Stop, Proposals and recovery of dead_letter Messages and Jobs.

### Requirement 47: Content Factory Mission

**User Story:** As an Operator, I want Conductor's Orchestrator to take over Content Factory, build an orchestration plan, delegate tasks to every team lead and monitor progress, so that I direct the project from one dashboard.

#### Acceptance Criteria

1. WHEN the Operator submits a Mission for Content_Factory from the Orchestrator console, THE Orchestrator SHALL persist the Mission with its goal text and the Content_Factory Project identifier and start Plan generation for the Mission.
2. WHEN the Orchestrator builds a Plan for a Mission, THE Orchestrator SHALL read the CF_Context files README, DIRECTORY_MAP.md, `.agents/RULES.md`, `.agents/ORCHESTRATION_PLAN.md`, CHANGELOG and the git status of the Content_Factory root, and SHALL record in the Plan which CF_Context files were read and which were missing.
3. IF the Content_Factory root path does not exist or cannot be read, THEN THE Orchestrator SHALL produce no Plan and SHALL create a Needs_Attention_Item naming the root path and the read error.
4. THE Orchestrator SHALL declare the Touches of each Mission Plan Task within the cf-* component directories listed in the CF_Context, and SHALL record the cf-* component of each Mission Plan Task.
5. THE Orchestrator SHALL order Mission Plan Tasks through dependencies so that no two Mission Plan Tasks with a Touches_Overlap are in progress at the same time.
6. THE Orchestrator SHALL attach to each Mission Plan Task the Content_Factory Quality_Gates: no em-dash or en-dash characters, type annotations on every Python function, configuration read only through settings, no print calls, test suite passes, and documentation synchronized with the change.
7. WHEN the Operator approves a Mission Plan, THE Task_Service SHALL create the Mission Plan Tasks with the plan identifier, Milestone, cf-* component, dependencies and Quality_Gates.
8. WHILE Content_Factory has Autonomous_Mode ON, WHEN a Mission Plan passes validation, THE Task_Service SHALL create the Mission Plan Tasks without Operator approval.
9. WHEN Mission Plan Tasks exist in the ready status, THE Orchestrator SHALL dispatch ready Tasks without Touches_Overlap to all authorized Team_Leads of Content_Factory in parallel up to the Worker_Capacity.
10. WHEN the Backend delivers a Content_Factory Task to a Team_Lead, THE Backend SHALL include in the delivery the Content_Factory `.agents/` rules that apply to the Task.
11. THE Dashboard SHALL provide a Content Factory monitoring panel that shows Mission Plan progress per Milestone, per Team_Lead and per cf-* component, the open blockers, the failed Quality_Gates and the next Actions planned by the Orchestrator.
12. WHEN a Mission Plan Task moves to failed, or WHEN a Team_Lead reports newly discovered work for a Mission, THE Orchestrator SHALL produce a revised Plan version for the Mission and record the change reason in the Decision_Record.

### Requirement 48: Worker Fleet Capacity

**User Story:** As an Operator, I want the maximum safe number of agents running on the worker model, so that throughput is as high as my provider and machine allow.

#### Acceptance Criteria

1. THE Backend SHALL compute the Worker_Capacity as the minimum of the agent limit (the sum over available Team_Leads of each Team_Lead's concurrency limit, counting Subagents within max_team_size), the provider limit derived from worker_rate_limit_rpm, and the process limit reported by the Host_Launcher.
2. THE Dashboard SHALL show in the Agents view the Worker_Capacity, the value of each of the three limits, and the name of the limiting factor.
3. WHILE ready Tasks without Touches_Overlap exist and Worker_Capacity exceeds the number of active executions, THE Orchestrator SHALL dispatch ready Tasks until the number of active executions equals the Worker_Capacity.
4. WHEN a Team_Lead or the Host_Launcher reports a rate-limit error from the Worker_Model provider, THE Backend SHALL reduce the effective concurrency by 1, to a minimum of 1, and record the reduction with the error evidence in the Audit_Log.
5. WHEN 10 minutes pass after a reduction without a rate-limit error from the Worker_Model provider, THE Backend SHALL raise the effective concurrency by 1, up to the Worker_Capacity, and record the change in the Audit_Log.
6. WHERE the Operator sets max_concurrent_workers, THE Backend SHALL use the Operator value in place of the computed Worker_Capacity, and THE Dashboard SHALL show a warning when the Operator value exceeds the computed Worker_Capacity.
7. WHERE a Team_Lead uses Wake_Up_Mode headless_cli, THE Host_Launcher SHALL run concurrent Cline instances for that Team_Lead up to the Team_Lead's concurrency limit.
8. WHERE a Team_Lead supports only Wake_Up_Mode loop_prompt, THE Backend SHALL count that Team_Lead's capacity contribution as 1, and THE Dashboard SHALL state that the Team_Lead runs one Task at a time because automatic wake-up is unsupported.

### Requirement 49: Live End-to-End Acceptance

**User Story:** As an Operator, I want the rebuild accepted only when real agents actually execute work, so that I am never told it works when it does not.

#### Acceptance Criteria

1. THE Acceptance_Runner SHALL perform a Live_Acceptance_Run against the installed Kiro, VS Code Cline and Antigravity Cline Team_Leads and the Content_Factory Project.
2. THE Acceptance_Runner SHALL report the Live_Acceptance_Run as passed only when, for every Team_Lead without a Documented_Blocker, at least one Content_Factory Task was dispatched, acknowledged through a real Runtime_Adapter, executed, reported with evidence and reviewed.
3. IF a lifecycle step fails during a Live_Acceptance_Run, THEN THE Acceptance_Runner SHALL write a diagnostic report that names the failing step (registration, delivery, ack, wake-up, execution, report or review), the Team_Lead, the Task and the observed evidence.
4. WHEN a Live_Acceptance_Run fails, THE Developer SHALL fix the failing step and rerun the Live_Acceptance_Run, repeating until the run passes or a Documented_Blocker is recorded for each remaining failure.
5. IF a lifecycle step fails for a Team_Lead because of a limit outside Conductor's control, such as an IDE with no automation interface, THEN THE Developer SHALL record a Documented_Blocker and THE Agent_Registry SHALL set that Team_Lead's Wake_Up_Mode to loop_prompt.
6. THE Acceptance_Runner SHALL count only executions observed through a real Runtime_Adapter and a real Team_Lead, and SHALL count no result produced by mocks, stubs or simulated agents.

## Open Questions

1. **Antigravity automation support**: It is not yet confirmed whether Antigravity IDE exposes a CLI or headless mechanism that can start a Cline execution. Design research must confirm. Until confirmed, the Antigravity Cline Runtime_Adapter is assumed to use Wake_Up_Mode loop_prompt and is shown as "connected but not listening" unless a valid Listening_Proof exists.
2. **Kiro and Cline headless capabilities**: Design must confirm the exact Kiro CLI and Cline CLI commands for non-interactive task execution, cancellation and result capture, and which Runtime_Adapter operations each supports. Unconfirmed operations are reported as unverified.
3. **Host-side launcher**: The Backend runs in Docker, while IDE CLIs run on the Windows host. Design must decide how headless_cli wake-up reaches the host (for example a host-side launcher process) and how that launcher is secured and limited to loopback.
4. **Filesystem enforcement limit**: Conductor can set the working directory and validate reported paths (Requirement 9), but cannot sandbox file access inside an IDE. Confirm that validation plus reporting is acceptable as the scope isolation guarantee.
5. **Agent_Credential model**: Requirement 13 and 34 assume one credential per Agent, separate from the Operator API_Token. Confirm, or confirm that a shared API_Token plus a declared agent identity is acceptable.
6. **Multi-project Agents with headless wake-up**: Requirement 9.6 limits loop_prompt Agents to their current workspace Project. Confirm that headless_cli Agents may receive Tasks for any authorized Project because the Runtime_Adapter sets the working directory per Task.
7. **Version number**: The rebuild ships as 1.0.0 or 0.4.0. Design decides.
8. **Rules location**: `.kiro/steering/` or `.agents/` for agent working rules (Requirement 2.6). Design decides; Cline agents may also need a `.clinerules` pointer.
9. **Default parameter values**: The values in Default Operating Parameters are proposals. In particular, inference_timeout of 120 s assumes qwen2.5:7b on the 780M iGPU or CPU produces a decision within that time; design should measure warm inference latency and adjust.
10. **Policy editing**: Requirement 21 makes the Policy viewable in the Dashboard. Confirm whether the Operator should also edit the Policy from the Dashboard, which would add Policy versioning by the Operator.
11. **Audit and Decision_Record retention**: No retention limit is specified. Confirm whether old Audit_Log entries and Decision_Records should be pruned after a period.
12. **Project deletion versus archive**: Requirement 8.5 deletes a Project and its Tasks. Confirm whether an archive state is preferred instead.
13. **Worker_Model selection**: The Operator selects the Nemotron model (`nvidia/nemotron-3-super-120b-a12b`) inside each Cline instance. Conductor does not configure the Worker_Model; the worker_model setting is informational only.
14. **NVIDIA API rate limit**: The actual requests-per-minute limit of the Operator's NVIDIA API key must be confirmed. worker_rate_limit_rpm assumes 40 requests per minute until confirmed.

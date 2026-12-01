# Implementation Plan: Loom Platform

## Definition of Done

No task in this plan is complete unless, for every file it touches: the Hygiene_CI checks pass (including the folder-structure layout check from task 4.15), the component's own tests pass (run `python scripts/verification/dod.py` before reporting a task complete; it runs hygiene, the test suites and the Sonar scan and exits non-zero on any failure), and the SonarQube Community Build quality gate set up in tasks 4.18 to 4.20 passes (zero new bugs, zero new vulnerabilities, all hotspots reviewed, zero new blocker/critical smells, coverage on new code at least 80 percent, duplication on new code at most 3 percent, cognitive complexity per function at most 15). Every milestone checkpoint from 4.21 onward re-states this and additionally requires the Sonar quality gate to pass for the whole milestone's changed files; checkpoints before 4.21 (1.6, 2.5, 3.4, 4.14, 4.17) require only Hygiene_CI and tests, since no Sonar profile exists yet.

## Overview

This plan rebuilds the Conductor application in place as Loom, following the 11 milestones M0 to M10 (top-level tasks 1 to 11). Implementation languages are fixed by the design: Python 3.12 (FastAPI, SQLAlchemy 2.x, Alembic, Pydantic v2, Hypothesis for property tests) for `loom-api`, `loom-mcp`, `loom-gateway`, `loom-agent` and the shared `loom-common` package, and vanilla JavaScript ES modules (no build step, `node --test` for unit tests) for `loom-console`.

Ordering principles:

- Governance, backup tooling and CI hygiene come first (M0). The Postgres and Redis (Valkey) task registry, leases, checkpoints, kill switch, approvals and scheduler come right after the platform foundation (M3 then M4), before anything that runs as a registry task.
- Every code task is test-driven: write the failing test or property first, implement, then wire into the running service so no code is orphaned. Routers are auto-discovered from `routers/` and console views are discovered by naming convention, so wiring does not create shared-file conflicts.
- All code is original. Open-source projects are inspiration only. Each adopted dependency needs a row in `.agents/DEPENDENCY_REGISTER.md` with license, version and adopt/adapt/avoid decision.
- Data safety: no task may delete, recreate or `down -v` the existing Postgres volume. The legacy migration (task 4.6) writes to new `loom_*` volumes and refuses to run unless the backup from task 1.1 exists and its checksum has been verified.
- Alembic migrations are written by tasks in distinct waves only, so the revision chain stays linear.
- Source files use plain hyphens only. No em-dash or en-dash characters in any tracked file.
- Property-based tests use Hypothesis, run at least 100 iterations, and carry the tag `Feature: loom-platform, Property N: <title>`.

## Tasks

- [x] 1. M0: Governance and safety net
  - [x] 1.1 Implement verified backup and restore-check tooling
    - Create `scripts/backup_db.py`: runs `pg_dump` for the current database to `backups/`, writes a SHA-256 manifest, re-reads the dump and verifies the checksum, then writes a `*.verified` marker file
    - Create `scripts/require_verified_backup.py`: exits non-zero unless a verified marker newer than a configurable age exists; every destructive or migrating script must call it first
    - Treat the existing files in `backups/` as read-only inputs; never overwrite them
    - _Requirements: 43.3, 43.4, 35.2_

  - [x] 1.2 Implement Hygiene_CI checks and the single limits file
    - Create `hygiene/limits.toml` holding every limit value (file line limit, function length limit, root allow-list)
    - Create `hygiene/check_*.py` modules, one per check: em-dash and en-dash characters, root-file allow-list, file length, function length, `os.getenv`/`os.environ` outside the config module, API routes outside `routers/`, import layering from ARCHITECTURE.md
    - Each check reports file and line, and all checks read limits only from `limits.toml`
    - Write unit tests with passing and failing fixture files for each check
    - _Requirements: 38.3, 38.4, 38.5_

  - [x] 1.3 Create the `.agents/` Rulebook and supply-chain policy files
    - Create `.agents/` with INDEX, RULES, DO_AND_DONT, ARCHITECTURE (layering rules), ORCHESTRATION_PLAN (roles, RACI, directory ownership), SCM_AND_RELEASE, WORKFLOWS, STACK_ANALYSIS; no video, studio or trademark rules; no `.labour` folder
    - State that code is written originally and open-source projects are inspiration only; state OneDev is a benchmark only
    - Create `.agents/DEPENDENCY_REGISTER.md` (name, version, license, purpose, decision) and `.agents/approved_licenses.txt`
    - Add secret-scan configuration (`.gitleaks.toml` or equivalent)
    - _Requirements: 38.1, 38.2, 38.6, 39.1, 39.3, 39.5, 28.5_

  - [x] 1.4 Wire Hygiene_CI into a pull-request workflow
    - Create `.github/workflows/hygiene.yml` running all hygiene checks, the dependency-register check, the license scan against `approved_licenses.txt`, the secret scan, and the legacy-name scan (case-insensitive "conductor" in tracked files except CHANGELOG)
    - Create `hygiene/check_dependency_register.py` failing when a direct dependency lacks a register row
    - Create `hygiene/check_legacy_name.py` with tests
    - _Requirements: 38.5, 39.2, 39.4, 28.5, 1.2_

  - [ ]* 1.5 Write unit tests for backup tooling
    - Test checksum mismatch detection, missing marker refusal and stale marker refusal using temporary files (no database required)
    - _Requirements: 43.3, 35.2_

  - [x] 1.6 Checkpoint - Ensure all tests pass
    - Ensure all tests pass, ask the user if questions arise.

- [x] 2. M1: Product definition
  - [x] 2.1 Create the documentation index and link checker
    - Create `docs/INDEX.md` linking product vision, existing-system audit, research, requirements, architecture, data models, API contracts, agent orchestration, workspace and containers, AI infrastructure, dashboard, security, testing, deployment and operations, roadmap, ADRs, risk register and acceptance
    - Create stub pages that state their owning milestone, and `hygiene/check_docs_index.py` that fails on broken links or unlisted sections
    - Add the roadmap page with each milestone's objectives, scope, prerequisites, deliverables, acceptance criteria, risks, rollback strategy and definition of done
    - _Requirements: 40.1, 43.1, 43.2, 43.4_

  - [x] 2.2 Implement the traceability matrix generator and check
    - Create `scripts/gen_traceability.py` that parses `requirements.md` and `tasks.md`, emits `docs/TRACEABILITY.md` mapping each BR requirement to design elements, tasks and tests, and fails if any requirement has no task
    - Add the check to Hygiene_CI
    - _Requirements: 40.4_

  - [x] 2.3 Create the defect regression test skeletons D-01 to D-13
    - Create `tests/acceptance/test_defects.py` with one named test per defect, each marked expected-fail with the requirement it will prove, to be filled in task 11.7
    - Document how each test fails on Conductor behavior and passes on Loom
    - _Requirements: 41.5_

  - [x] 2.4 Implement the acceptance evidence recorder
    - Create `tests/acceptance/evidence.py` that records scenario name, start and end timestamps, logs and result to `acceptance-evidence/` as release Evidence
    - Write unit tests for the recorder
    - _Requirements: 41.6_

  - [x] 2.5 Checkpoint - Ensure all tests pass
    - Ensure all tests pass, ask the user if questions arise.

- [x] 3. M2: Technical definition and ADRs
  - [x] 3.1 Write ADR-001 to ADR-007 and the ADR presence check
    - Create `.agents/adr/` with a template and ADR-001 modular monolith, ADR-002 FastAPI/Python continuation, ADR-003 Valkey, ADR-004 Postgres custom checkpointing, ADR-005 vanilla ES modules and xterm.js, ADR-006 container egress at the Docker network layer, ADR-007 no LiteLLM and own gateway adapters
    - Create `hygiene/check_adr.py` requiring each ADR to state context, decision, alternatives, license notes and revisit trigger
    - _Requirements: 40.3, 39.1_

  - [x] 3.2 Populate the dependency register from the design
    - Add rows for every dependency named in the design (FastAPI, Pydantic, SQLAlchemy, Alembic, psycopg, pgvector, Valkey, redis-py, OpenTelemetry, docker-py, xterm.js, provider SDKs, argon2-cffi, PyJWT, Hypothesis) and the avoided options (LiteLLM, Temporal, Hatchet, Restate, Redis 8, UI build toolchains)
    - Verify the dependency-register check from task 1.4 passes against the populated file
    - _Requirements: 39.3, 38.6_

  - [x] 3.3 Implement route and MCP tool documentation checks
    - Create `hygiene/check_openapi.py` that imports the FastAPI app and fails if any route lacks a summary or response schema
    - Create `hygiene/check_mcp_docs.py` that fails if any MCP tool lacks a description or JSON schema (activated once routes and tools exist; tolerates empty registries now)
    - Write unit tests with fixture apps
    - _Requirements: 40.2, 18.8_

  - [x] 3.4 Checkpoint - Ensure all tests pass
    - Ensure all tests pass, ask the user if questions arise.

- [x] 4. M3: Platform foundation
  - [x] 4.1 Flatten the doubled component folders, finish the compose stack, fix the console
    - Services are already renamed on disk to `loom-api`, `loom-mcp`, `loom-console`, `loom-agent`, `loom-common`, `loom-gateway`, but four of them double the component name inside `src/`: `loom-api/src/loom/*`, `loom-mcp/src/loom_mcp/*`, `loom-agent/src/loom_agent/*`, `loom-gateway/src/loom_gateway/*`, `loom-common/src/loom_common/*`. Per BR-STRUCT-001 and the Repository Layout section, move every subpackage up one level so `src/` holds capability packages directly: `loom-api/src/loom/{lib,models,orchestrator,routers,scheduler,services,maintenance,...}` become `loom-api/src/{lib,models,orchestrator,routers,scheduler,services,maintenance,...}`, and the same move applies to `loom-mcp`, `loom-agent` and `loom-gateway`. Leave `loom-common/src/loom_common/` in place; it is the one named exception because other images import it by that package name
    - Update every `import loom....` (and `loom_mcp.`/`loom_agent.`/`loom_gateway.`) statement across `loom-api/src`, `loom-api/tests`, `loom-mcp/src`, `loom-mcp/tests`, `loom-agent/src`, `loom-agent/tests`, `loom-gateway/src`, `loom-gateway/tests`, `scripts/`, `docs/` and `.agents/` to the flattened package paths; update `loom-api/alembic.ini` and `loom-api/migrations/env.py`'s `sys.path`/import lines; update every component's `docker/Dockerfile` `PYTHONPATH`/`COPY` lines and `conftest.py` path insertion
    - Update `hygiene/limits.toml`: `[openapi].app_target` becomes `main:app` with `source_dirs = ["loom-api/src"]`; `[mcp_docs].registry_target` becomes `registry:TOOLS` with `source_dirs = ["loom-mcp/src"]`; update `[env_access].config_modules` and `[layering]` path segments to the flattened paths
    - Finish `docker-compose.yml`: `loom-db` (Postgres 16 plus pgvector), `loom-redis` (Valkey), `loom-api`, `loom-api-scheduler` (same image, flattened entrypoint command `python -m scheduler`), `loom-console`, `loom-mcp`, `loom-gateway`, optional `ollama`, and a buildable sandbox image target for `loom-agent`; health checks on every long-running service and `depends_on` with `condition: service_healthy`; publish no database or cache port to the host; use named volumes `loom_pg_data` and `loom_valkey_data` and never reference, remove or recreate the existing legacy Postgres volume; update `.env.example` to `LOOM_` variables and `.dockerignore`
    - Fix the `loom-console` defects found by reading each view against its stated contract: `tasks.js`, `projects.js` and `messages.js` must not call `load()` after the view has navigated away (guard every post-await `mount()` with a check that the view is still current, matching the cleanup contract in `routes.js`); `projects.js` must mount its create form beside the list, never replacing it; `tasks.js` claim and complete actions must send the acting agent's real `agent_id` (never empty) and the status filter must use the task statuses in this file's `STATUSES`/`taskStatus()` mapping, not run statuses; `mission.js` must read `mission.goal`, never `mission.name`; `settings.js` must render `orchestrator_model` as a text input, never a number input; `ui/dom.js`'s `h()` must keep setting a `<select>`'s `value` only after its `<option>` children exist (already the case for the `select` + `value` pair; extend the same deferred-set rule to any other element whose value depends on not-yet-attached children); confirm routes `#/projects/:id` and `#/messages/:id` resolve to a working detail view, and add them if a gap remains
    - _Requirements: 1.1, 1.3, 2.1, 2.3, 2.4, 2.6, 2.7, 51.1, 51.2, 51.3_

  - [x] 4.2 Implement the config module with startup validation
    - Create `loom/config.py` as the only reader of environment variables
    - Refuse to start when a required variable is missing or equals a documented insecure default (signing key, encryption key, admin secret), printing the variable name and exiting non-zero
    - Log a deprecation warning naming the `LOOM_` replacement when a `CONDUCTOR_` variable is present, and continue
    - Write unit tests for missing, default, deprecated and valid configurations
    - _Requirements: 1.5, 2.5, 28.1_

  - [x] 4.3 Implement the error envelope, structured logging and redaction
    - In `loom-common`, implement structured exceptions (`code`, `message`, `field`, `retryable`), one central exception-to-response mapping returning `{"data": ..., "error": ...}`, JSON logging with timestamp, service, level, project, task, agent and request id, and a redaction filter masking credential and token shapes
    - Add request-id middleware to `loom-api`
    - Write unit tests for envelope shape and redaction of keys, bearer tokens and secrets in nested payloads
    - _Requirements: 28.3, 33.1, 37.4_

  - [x] 4.4 Create the baseline Alembic migration and model/migration diff check
    - Define SQLAlchemy models and migration `0001_loom_baseline` for users, sessions, projects, project_memberships, audit_log (with a restricted write role and no update or delete grant), credentials, credential_pools, credential_pool_members, credential_usage; every project-owned table carries `project_id`
    - Remove any `create_all` use; add `hygiene/check_migrations.py` that diffs model metadata against the migration head
    - Include a working `downgrade()` or a documented recovery step
    - _Requirements: 36.1, 36.2, 36.4, 3.1, 32.2_

  - [ ]* 4.5 Write migration upgrade and downgrade tests with seeded data
    - Seed a database at the previous revision, apply the new revision, assert zero row loss in every affected table, then downgrade and re-check
    - _Requirements: 36.3, 36.4_

  - [x] 4.6 Implement the legacy Conductor to Loom migration tool
    - Create `loom/maintenance/legacy_migrate.py`: first calls `scripts/require_verified_backup.py` logic and aborts without a verified backup, then reads the `conductor` database read-only and writes into the new `loom` database in new volumes
    - Compare row counts of projects, tasks and users before and after and fail on mismatch
    - Support a dry-run mode; add a rollback instruction that restores from the verified backup
    - Write tests against a small generated legacy dump
    - _Requirements: 1.4, 43.3, 43.4_

  - [x] 4.7 Implement authentication, sessions and RBAC middleware
    - Argon2id password hashing, individual accounts, session JWTs (PyJWT) with configurable idle (default 30 minutes) and absolute (default 12 hours) expiry
    - Roles owner, admin, maintainer, viewer plus per-project membership enforced in central middleware, not per handler; authorization failures write an Audit_Log entry
    - Add routers for login, logout, users and membership with summaries and response schemas
    - Write unit tests plus a test that enumerates every registered route and confirms an unauthenticated call is rejected
    - _Requirements: 27.1, 27.2, 27.3, 27.4, 27.6, 3.2_

  - [x] 4.8 Implement the append-only audit module
    - Create `audit` writer using the restricted database role, with fields actor user, actor agent, action, project, target, outcome, request id, time; no update or delete function exists
    - Add a read-only filtered query router (actor, project, action, time range) with indexes supporting 1 million entries
    - Write unit tests proving no mutation path exists
    - _Requirements: 32.1, 32.2, 32.4_

  - [x] 4.9 Implement the credentials module
    - Encrypt credentials and Git tokens at rest with a key from config (outside the database) with a key-rotation routine that re-encrypts rows; return only the last 4 characters in responses, logs, events and audit entries
    - Implement pool CRUD and binding, per-credential limits, headroom calculation and the pure `select_credential(pool, requirements, exclude)` function
    - Add routers, audit entries for every credential change, and unit tests for masking, rotation without data loss and selection
    - _Requirements: 16.1, 16.2, 16.3, 16.4, 28.2, 28.4, 28.6_

  - [ ]* 4.10 Write property test for credential selection
    - **Property 8: Credential selection never returns an ineligible credential**
    - Generate pools with random headroom per dimension and random exclusion sets; assert the result is in the pool with positive headroom on every dimension, or none
    - **Validates: Requirements 16.4, 16.5**

  - [x] 4.11 Implement the Valkey event bus and SSE endpoint
    - Publish JSON event envelopes to `loom:events:{project_id}` and `loom:events:platform` through redis-py; subscribe per instance and fan out to `GET /api/v1/events` Server-Sent Events scoped to the user's projects
    - No in-memory delivery path
    - Write an integration test with two API app instances sharing one Valkey instance, where a client on instance A receives an event published by instance B
    - _Requirements: 9.5, 33.4_

  - [x] 4.12 Implement project CRUD with isolation
    - Create, read, archive routes and a delete route that is stubbed until approvals exist (wired in task 5.13); every project-owned insert rejects cross-project references
    - Give each project its own worktree root path, container network name, environment variables, knowledge partition, board and budget fields
    - Write tests for membership denial with audit entry and cross-project reference rejection
    - _Requirements: 3.1, 3.2, 3.3, 3.5_

  - [ ]* 4.13 Write unit tests for auth and RBAC edge cases
    - Cover expired idle sessions, expired absolute sessions, viewer attempting writes, and forged tokens
    - _Requirements: 27.2, 27.3, 27.4_

  - [x] 4.14 Checkpoint - Ensure all tests pass
    - Ensure all tests pass, ask the user if questions arise.

  - [x] 4.15 Implement the folder-structure hygiene check
    - Create `hygiene/check_layout.py`: fails when a component directory contains a nested folder duplicating the component's own stripped name (except the approved `loom_common` exception), when a non-entrypoint file sits loose directly in a component's `src/` root, when two manifest files exist for one component, when a package `__init__.py` contains only re-export statements, when a component's directory name and its Python package name disagree on word boundaries, or when a path under `src/` nests more than three directories deep
    - Add the limit values and allow-lists this check reads to `hygiene/limits.toml` under a new `[layout]` table, following BR-STRUCT-001.4 and the Repository Layout "Folder rules"
    - Write unit tests with passing and failing fixture directory trees for each rule, mirroring the pattern used by the other `hygiene/check_*.py` tests
    - Wire the check into `.github/workflows/hygiene.yml`
    - _Requirements: 51.4, 51.5, 51.6, 38.3_

  - [x] 4.16 Update the Rulebook with the folder-structure rules
    - Add a "Folder structure" section to `.agents/RULES.md` stating the flat `docker/`, `src/`, `tests/`, `README.md` shape per component, the single shared-code rule for `loom-common`, and that `hygiene/check_layout.py` enforces it (CI)
    - Add a "Folder structure" row group to `.agents/DO_AND_DONT.md` (one row per forbidden pattern: doubled component name, loose `src/` root files, duplicate manifests, re-export-only `__init__.py` shims)
    - _Requirements: 51.4, 51.5, 51.6, 38.1_

  - [x] 4.17 Checkpoint - Ensure all tests pass
    - Ensure all tests pass, ask the user if questions arise.

  - [x] 4.18 Implement the SonarQube Compose profile and per-component configuration
    - Create `docker-compose.sonar.yml` with its own `sonar-db` Postgres service, its own `sonar_db_data` and `sonar_data` named volumes, and a `sonarqube` service (SonarQube Community Build), none of which reference `loom_pg_data`, `loom_valkey_data` or any legacy-system volume
    - Create `sonar-project.properties` in each of `loom-api`, `loom-mcp`, `loom-gateway`, `loom-agent`, `loom-common`, `loom-console`, naming `sonar.projectKey`, `sonar.sources`, `sonar.tests` and the component's coverage report path
    - Add a row for SonarQube Community Build (LGPL-3.0) to `.agents/DEPENDENCY_REGISTER.md` with an adopt decision, and confirm LGPL-3.0 is present in `.agents/approved_licenses.txt`
    - _Requirements: 52.1, 52.4, 52.5_

  - [x] 4.19 Implement the scan entrypoint and coverage wiring
    - Create `scripts/verification/sonar_scan.py`: starts or reuses the Sonar Compose profile, waits for its healthcheck, runs each component's test suite inside that component's own container with coverage enabled (`pytest --cov` for Python images, a Node coverage flag for `loom-console`), runs the Sonar scanner CLI once per `sonar-project.properties`, polls the quality gate status through the Sonar web API, and exits non-zero naming the failing component and failed conditions when any gate fails
    - Provision the quality gate thresholds (new-code coverage at least 80 percent, new-code duplication at most 3 percent, cognitive complexity per function at most 15, zero new bugs/vulnerabilities/blocker or critical smells, all hotspots reviewed) once, idempotently, on first run
    - Write unit tests for the gate-result parsing and failure-message formatting using a fake Sonar web API response
    - _Requirements: 52.2, 52.3, 52.6_

  - [x] 4.20 Wire the Sonar quality gate into CI and the Definition of Done
    - Add a CI job that runs `scripts/verification/sonar_scan.py` on every pull request and fails the build on a non-zero exit, alongside the existing Hygiene_CI job
    - Confirm the Definition of Done note at the top of this file is satisfied starting with the next checkpoint: every later milestone checkpoint task's description already requires the Sonar quality gate to pass
    - _Requirements: 52.6_

  - [x] 4.21 Checkpoint - Ensure all tests pass and the Sonar quality gate passes
    - Ensure all tests pass, the Hygiene_CI checks pass and the Sonar quality gate passes for every file changed since task 4.1, ask the user if questions arise.

- [x] 5. M4: Task registry, scheduler, leases, checkpoints, kill switch, approvals
  - [x] 5.1 Create the registry and coordination schema
    - Migration `0002_registry` with tasks (status enum backlog, ready, claimed, running, blocked, in_review, verifying, done, failed, cancelled), claims, attempts (`retry_counted`), evidence, workflow_checkpoints, kill_switch_state, approvals, risk_classes
    - Create `loom/registry/transitions.py`: the pure transition table from the design's Task state machine
    - Seed the default risk classification table from the requirements
    - _Requirements: 8.1, 8.2, 30.1, 31.3, 10.1_

  - [x] 5.2 Implement the evidence-gated transition service
    - One `registry.transition()` used by API, MCP and scheduler; the `verifying` to `done` guard requires evidence for every required acceptance criterion and stores checksum, creator and timestamp
    - Write unit tests for illegal transitions returning structured errors
    - _Requirements: 8.2, 8.7, 21.1, 21.5_

  - [ ]* 5.3 Write property test for done tasks and evidence
    - **Property 2: Done tasks always carry complete evidence**
    - Generate random transition and evidence-attachment sequences; assert every done Task has evidence for all required criteria
    - **Validates: Requirements 8.7, 21.1**

  - [x] 5.4 Implement Valkey leases and owner-checked locks
    - Atomic Lua scripts for acquire, renew and release that succeed only when the holder token matches; TTL and heartbeat helpers; per-credential sliding-window counters
    - Expose a pure `decide_cas(current_token, supplied_token)` used by the scripts' test model
    - _Requirements: 9.1, 9.2, 9.4_

  - [ ]* 5.5 Write property test for lock compare-and-swap
    - **Property 5: Lock compare-and-swap only succeeds for the matching holder token**
    - Generate lock states and token pairs; assert success if and only if tokens match; add a live Valkey check with 20 sampled cases
    - **Validates: Requirements 9.2**

  - [x] 5.6 Implement the claim service
    - Claim a Task with a Postgres row lock plus a Valkey lease so exactly one concurrent request succeeds; role and project permission check per agent
    - Platform, IDE or external-tool failures set `retry_counted=false` (D-01); cancel sets Task to cancelled or ready and releases the lease within 5 seconds (D-02)
    - Wire claim and cancel routes in the task router
    - _Requirements: 8.3, 8.4, 8.5, 8.8_

  - [ ]* 5.7 Write property test for exactly-one claim
    - **Property 3: Exactly one claim is granted under concurrent requests**
    - Generate N simultaneous request sets against one Task through the claim-decision function; assert one grant and the rest structured conflicts
    - **Validates: Requirements 8.5**

  - [x] 5.8 Implement file-scope dependency graph construction
    - Parent scope is inherited by subtasks; sibling overlap becomes a serialized dependency edge; reject or break cycles deterministically (D-05)
    - Record the conflict resolution as an agent-visible record
    - _Requirements: 8.6, 15.5_

  - [ ]* 5.9 Write property test for overlap acyclicity
    - **Property 4: Overlapping file scope never produces a scheduling cycle**
    - Generate random parent, child and sibling trees with overlapping scopes; assert the resulting graph is acyclic
    - **Validates: Requirements 8.6**

  - [x] 5.10 Implement durable workflow checkpoints
    - Write a checkpoint in the same transaction as each Task or phase state change; resume from the last checkpoint after restart within 120 seconds without repeating completed steps
    - Bounded retry policy (default 3 counted attempts, exponential backoff, per-project override); approval pause and resume; cancelled marker so late planner writes are discarded (D-04)
    - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.5_

  - [ ]* 5.11 Write property test for checkpoint replay
    - **Property 6: Checkpoint replay is idempotent**
    - Generate workflows of random steps, replay any completed step; assert identical state and zero additional side-effect records
    - **Validates: Requirements 10.6**

  - [x] 5.12 Implement the kill switch
    - Pause and stop at agent, project and platform scope persisted in Postgres and mirrored to Valkey; hot-path check on claim, spawn and model call rejects while active
    - Platform stop stops dispatch, revokes all session tokens and signals agent processes; audit entry on activation and release
    - On Valkey restart, rebuild leases and kill switch state from Postgres within 60 seconds and fail closed on dispatch until done
    - _Requirements: 31.1, 31.2, 31.3, 31.4, 31.5, 31.6, 9.6_

  - [x] 5.13 Implement approvals and risk classification
    - Editable risk table with the documented defaults; a High-risk operation creates a pending Approval, pauses the workflow and publishes a notification event; record approver, time and reason; default 24 hour expiry aborts the operation; separation-of-duties option
    - Wire project delete to require a High-risk Approval, then remove worktrees, containers and volumes while keeping audit entries
    - _Requirements: 30.1, 30.2, 30.3, 30.4, 30.5, 3.6_

  - [x] 5.14 Implement the independent scheduler process
    - Entrypoint `python -m scheduler`; leader election with an owner-checked lock; reconcile Tasks, leases and containers at least every 30 seconds without any model call
    - Own run marker with TTL above maximum inference timeout plus one lease interval, renewed by heartbeat (D-12); reclaim expired leases within one lease interval plus 10 seconds; return abandoned Tasks to ready with an event
    - Enforce per-project and platform agent quotas; keep reconciling while all providers are down
    - _Requirements: 11.1, 11.2, 11.3, 11.4, 11.5, 11.6, 11.7, 9.3, 6.5_

  - [x] 5.15 Implement task routers and event publishing
    - Routes for list, get, create, claim, transition, evidence upload and list, with summaries and response schemas; every state change publishes an event on the bus
    - Invalid drag transitions return structured errors
    - _Requirements: 8.1, 8.2, 22.4, 21.5_

  - [ ]* 5.16 Write integration tests for registry and coordination
    - Live Postgres and Valkey: concurrent claim race, lock atomicity under parallel renew and release, Valkey restart rebuild with fail-closed dispatch, cancel releases leases, scheduler marker survives a 3600 second inference simulation, subtask on parent scope does not deadlock, `retry_counted=false` for platform failures
    - _Requirements: 8.3, 8.4, 8.5, 9.3, 9.6, 11.3, 8.6_

  - [x] 5.17 Checkpoint - Ensure all tests pass and the Sonar quality gate passes
    - Ensure all tests pass, the Hygiene_CI checks pass and the Sonar quality gate passes for the files changed in this milestone, ask the user if questions arise.

- [x] 6. M5: AI provider layer, cost, Nemotron-first router with Ollama fallback
  - [x] 6.1 Create the gateway skeleton, Provider protocol and model registry
    - Define `Provider` protocol (`complete`, `stream`, `embed`, `capabilities`) and request and result types in `loom-gateway`
    - Migration `0003_model_registry` with provider, identifier, context window, tool, structured-output and vision support, price (nullable), local or remote; only verified capabilities may be stored
    - Health endpoint, container wiring and gateway client in `loom-api`
    - _Requirements: 19.1, 19.5_

  - [x] 6.2 Implement OpenAI-style provider adapters
    - Adapter modules for openai, openrouter, nvidia (Nemotron) and openai-compatible using each vendor's HTTP API or pinned SDK, with no provider-specific logic outside the adapter modules
    - Unit tests against a local fake HTTP server for success, 429, 5xx and streaming
    - _Requirements: 19.1, 19.2_

  - [x] 6.3 Implement Anthropic and Gemini adapters
    - Adapter modules with the same protocol, capability reporting and error normalization
    - Unit tests against a local fake HTTP server
    - _Requirements: 19.1_

  - [x] 6.4 Implement the Ollama adapter
    - Local adapter for `qwen2.5` and any operator-configured open-source local model; works with no external provider
    - Unit tests with a fake Ollama endpoint
    - _Requirements: 19.3, 19.4, 19.7_

  - [x] 6.5 Implement the SSRF guard in loom-common
    - Resolve host, validate every resolved address against loopback, link-local, private and metadata ranges, re-validate after every redirect with a capped redirect count, size and time; project policy may allow a named host
    - Use it for every outbound fetch in gateway, API and agent
    - _Requirements: 29.3, 29.4, 29.6_

  - [ ]* 6.6 Write SSRF suite tests
    - Cover IPv4, IPv6, decimal and hex IP encodings, DNS rebinding simulation, redirect to a private address, and oversized or slow responses
    - _Requirements: 29.3, 29.4, 29.6_

  - [x] 6.7 Implement the model router
    - Orchestrator and vision calls go to nvidia Nemotron first when an nvidia credential has headroom; otherwise or on failure fall back to Ollama `qwen2.5` and record the fallback
    - Other roles are routed by role, project preference, budget, context length and model health; background health checks mark a model unhealthy after 3 consecutive failures and exclude it until a probe succeeds
    - _Requirements: 19.2, 19.3, 19.4, 19.6, 19.8_

  - [x] 6.8 Implement usage, cost metering and budgets
    - Record tokens, latency and cost per call attributed to project, Task, agent and credential; Valkey sliding-window counters mirrored to `credential_usage`
    - Budgets at project, Mission, credential and Attempt level with warning notifications and a stop of new model calls within 5 seconds at the limit, including Sub_Agent roll-up
    - _Requirements: 19.9, 16.3, 34.1, 34.2, 34.3, 34.4_

  - [ ]* 6.9 Write property test for cost roll-up
    - **Property 9: Cost roll-up is conserved across the agent/task/mission hierarchy**
    - Generate agent trees with random per-call costs; assert parent, Task, Mission and project totals equal descendant sums within one cost unit
    - **Validates: Requirements 17.3, 34.5**

  - [x] 6.10 Implement failover and server-side credential resolution
    - On 429 or 5xx, reselect with `select_credential(..., exclude)` and retry once within 2 seconds, recording a failover event; a pool with no headroom queues the Task and notifies the operator, never using a credential outside the pool
    - The gateway resolves provider credentials server-side; agents and prompts never receive plaintext keys; wire revoke and rotate to apply within 10 seconds
    - _Requirements: 16.5, 16.6, 16.7, 16.8, 28.6_

  - [ ]* 6.11 Write integration tests for the gateway
    - Failover under a mocked 429 within 2 seconds, operation offline with only Ollama, unhealthy-model exclusion, and credential revoke within 10 seconds
    - _Requirements: 16.5, 16.7, 19.3, 19.7, 19.8_

  - [x] 6.12 Checkpoint - Ensure all tests pass and the Sonar quality gate passes
    - Ensure all tests pass, the Hygiene_CI checks pass and the Sonar quality gate passes for the files changed in this milestone, ask the user if questions arise.

  - [x] 6.13 Implement the Skill_Registry, validator and Model_Preset store
    - Migration `0009_skills`: skills, skill_versions, skill_resources, presets, preset_skills, skill_activations, skill_outcomes
    - Create `loom/skills/validator.py`: parse `SKILL.md` frontmatter against the Open Agent Skills rules (name 1-64 chars, lowercase a-z/0-9/single hyphens, no leading or trailing hyphen, equal to the directory name; description 1-1024 chars; optional license, compatibility, metadata, allowed-tools), rejecting with the first failing field
    - Create `loom/skills/registry.py`: import a Skill directory into a new immutable Skill_Version with source URL, license and checksum; never overwrite an existing Skill_Version; compute and store the metadata embedding for routing
    - Enable a Skill only when `in_house` is true or its license is in `.agents/approved_licenses.txt`; implement Model_Preset CRUD with versioned, append-only storage reusing the `workspace_configs` retention pattern, scoped global or per project; reject a Preset save that names a disabled Skill
    - Add `loom-console`-facing routers for skills (list, import, enable/disable, version history) and presets (create, update, version history) with summaries and response schemas
    - _Requirements: 44.1, 44.2, 44.3, 44.4, 44.6, 45.1, 45.2, 45.3, 45.5_

  - [ ]* 6.14 Write property test for skill frontmatter validation
    - **Property 12: Skill frontmatter validation is sound**
    - **Validates: Requirements 44.1, 44.2**

  - [ ]* 6.15 Write property test for skill license enablement
    - **Property 13: Skill enablement follows the license gate exactly**
    - **Validates: Requirements 44.4**

  - [x] 6.16 Implement the Skill_Router and swarm-plan integration
    - Create `loom/skills/router.py` implementing `route_skills(task, role, project, budget_tokens, outcome_history, max_skills)`: candidate retrieval by pgvector similarity and full-text match over Skill name/description only (metadata-level progressive disclosure), scoring by role fit, past `skill_outcomes` success rate and cost, and selection bounded by the hard count cap and token budget cap in one pass
    - Implement the deterministic fallback path (outcome-history-ranked selection with no embedding step) used when the routing model is unavailable, and record `used_fallback` on the Skill_Activation
    - Extend `compute_swarm_plan` to call `select_preset` and `route_skills` once per planned agent and record the combined per-agent preset and skill choices, with reasoning, on `plan_versions`
    - _Requirements: 46.1, 46.2, 46.3, 46.4, 46.5, 46.6, 47.1, 47.2_

  - [ ]* 6.17 Write property test for skill selection caps and eligibility
    - **Property 14: Skill selection never exceeds its caps or its eligible set**
    - **Validates: Requirements 46.4, 46.5**

  - [ ]* 6.18 Write property test for deterministic fallback stability and approval gating
    - **Property 15: Deterministic skill-routing fallback is stable and approval-gated**
    - **Validates: Requirements 46.3, 46.6, 48.3**

  - [x] 6.19 Checkpoint - Ensure all tests pass and the Sonar quality gate passes
    - Ensure all tests pass, the Hygiene_CI checks pass and the Sonar quality gate passes for the files changed in this milestone, ask the user if questions arise.

- [x] 7. M6: Execution sandbox, worktrees, container manager, native agent harness
  - [x] 7.1 Implement workspace path validation and repository clone
    - Pure `validate_path` resolving symlinks, requiring the resolved path inside the Loom workspace root, rejecting parent traversal, and refusing the Docker socket, host root, home directory and other projects' directories (D-08)
    - Clone by URL into the project's managed directory using stored masked Git credentials; never bind-mount another host path
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 23.1_

  - [ ]* 7.2 Write property test for path validation idempotence
    - **Property 1: Path validation is idempotent**
    - Generate path strings with traversal, absolute, relative and symlink-like segments; assert two evaluations give the same decision
    - **Validates: Requirements 5.5**

  - [x] 7.3 Implement execution profiles and versioned workspace config
    - Migration `0004_workspace`: execution_profiles, workspace_configs (retain 10 versions via trigger)
    - Ship editable example profiles: research, general development, full-stack, heavy build and test, browser automation, documentation; remote Docker host option; profile changes apply only to containers created afterward
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5_

  - [x] 7.4 Implement the worktree manager
    - Create a per-task Worktree on a new `task/{task_id}` branch for each granted Claim, with cleanup and path validation from 7.1
    - _Requirements: 7.1_

  - [x] 7.5 Implement the container manager
    - docker-py wrapper for create, start, stop, restart, pause, destroy, rebuild and inspect with effective limits shown; restart after 3 consecutive health failures; release the Claim when a container exits unexpectedly within 60 seconds; per-project pooling with worktree reset; port, volume and network validation against project policy
    - Stream logs and stats at least every 5 seconds through new routes and events
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.7_

  - [x] 7.6 Implement sandbox hardening
    - Non-root user, CPU, memory and pids limits, read-only root filesystem with only the Worktree and a tmpfs writable, default-deny egress allowing only gateway, MCP and listed mirrors on an internal network, no Docker socket in any sandbox, OOM detection that records limit and peak usage as an Attempt failure
    - Destroy or reset the sandbox when an Attempt ends and keep logs and Evidence
    - _Requirements: 7.2, 7.3, 7.4, 7.6, 7.7_

  - [x] 7.7 Build the sandbox image and the native loom-agent harness
    - Original agent loop in `loom-agent` that calls the gateway and MCP with a Session_Token only, applies the Agent_Role tool permission set, never auto-approves against a host repository (D-09), and wraps repository, web and tool output as untrusted data in model context
    - Dockerfile for the sandbox image built by `docker compose build`
    - _Requirements: 7.5, 2.3, 29.1_

  - [x] 7.8 Wire the dispatcher
    - On Claim grant: create Worktree, create Sandbox, create Attempt, start the agent; on Attempt end: tear down, release the Claim and write Evidence references; honor capacity queueing and idle-pool termination within 30 seconds
    - Dispatch refuses while the kill switch is active or the registry is rebuilding
    - _Requirements: 7.1, 7.6, 13.3, 13.4, 11.6_

  - [ ]* 7.9 Write integration tests for the sandbox
    - Two projects concurrently with no file readable across Sandboxes, denied read and write outside the Worktree, no Docker socket inside a Sandbox, OOM recorded, mount path rejection
    - _Requirements: 3.4, 5.3, 7.2, 7.4, 7.7_

  - [x] 7.10 Checkpoint - Ensure all tests pass and the Sonar quality gate passes
    - Ensure all tests pass, the Hygiene_CI checks pass and the Sonar quality gate passes for the files changed in this milestone, ask the user if questions arise.

- [x] 8. M7: Scoped-session MCP, credential-segregated pools, sub-agents, hierarchical orchestrator, independent verification
  - [x] 8.1 Create the agent, mission, role and message schema and role registry
    - Migration `0015_agents` (revises `0014`): agents (with parent_agent_id), agent_roles, missions, plan_versions, agent_messages
    - Ship editable default roles (research, architecture, requirements, backend, frontend, database, infrastructure, devops, security, testing, performance, documentation, git operations, UI/UX, browser automation, code review, verification); validate custom roles against the role schema
    - _Requirements: 14.1, 14.2, 14.3_

  - [x] 8.2 Implement Session_Token issuance and revocation
    - Signed JWT per Attempt with claims agent_id, project_id, attempt_id, tool_groups and exp no later than the Attempt timeout; revocation set in Valkey by `jti` effective within 5 seconds on Attempt end or stop; sub-agent tokens are a subset of the parent's scope
    - _Requirements: 18.3, 18.4, 17.7_

  - [x] 8.3 Build the loom-mcp server skeleton
    - Grouped tool registry (tasks, board, knowledge, git, files, spawn, messages), exposing only groups allowed to the caller; structured errors with stable code, message, failing parameter and retryable flag
    - Generated tool documentation and the build check from task 3.3 activated
    - _Requirements: 18.1, 18.6, 18.7, 18.8_

  - [x] 8.4 Enforce token-derived identity and project scope
    - Derive agent, project and Task only from the verified token and check revocation on every call; ignore or reject any identity in the request body; reject arguments naming another project's resources (D-06)
    - _Requirements: 18.1, 18.2, 18.5_

  - [ ]* 8.5 Write property test for identity derivation
    - **Property 10: Session-token identity always wins over request-body identity**
    - Generate tokens and bodies asserting different agent, project and Task ids; assert the resolved identity equals the token identity
    - **Validates: Requirements 18.2**

  - [x] 8.6 Implement typed agent messages and the messages tool group
    - One JSON Schema per message type (assignment, progress, finding, question, blocker, dependency, handoff, review request, approval request, completion, failure); invalid messages return a structured error naming failing fields; messages stored with sender, project, Task and timestamp and shown in time order by API
    - _Requirements: 15.1, 15.2, 15.3, 15.4_

  - [x] 8.7 Implement tasks, board and files tool groups
    - Create, update, decompose, complete and claim Tasks and move on the board within token scope; role tool restriction rejects unlisted tools; file tools call the workspace path validator against the agent's Worktree only
    - _Requirements: 22.5, 14.4, 5.1_

  - [x] 8.8 Implement the shared spawn guard and sub-agents
    - Single `check_spawn_allowed` used by Swarm planning and the `spawn_sub_agent` tool: concurrent agents, depth (default 2, project-configurable up to 4), spawn rate, Mission budget; rejection returns the exceeded limit and its value
    - Sub-agent credential must belong to a pool permitted for the parent's project; attribute actions, tokens and cost to the sub-agent and roll up to parent and Mission; stop sub-agents within 10 seconds when the parent ends
    - _Requirements: 13.2, 17.1, 17.2, 17.3, 17.4, 17.5, 17.6_

  - [ ]* 8.9 Write property test for the spawn guard
    - **Property 7: Spawn and swarm-limit enforcement is sound**
    - Generate counts and limits; assert allowed if and only if every dimension stays within limit, and rejection names the first exceeded limit and value
    - **Validates: Requirements 13.2, 17.1, 17.2, 17.6**

  - [x] 8.10 Wire credential-segregated pools into dispatch
    - The dispatcher selects only a credential from the agent's pool with headroom, queues and notifies when none has headroom, and never falls through to another pool
    - _Requirements: 16.2, 16.4, 16.6_

  - [x] 8.11 Implement dynamic swarm sizing
    - `compute_swarm_plan` from complexity, affected modules, dependencies, parallelizable work, credential headroom, container capacity and budget; record rationale on the plan version; grow and shrink as the Task graph changes
    - _Requirements: 13.1, 13.5_

  - [x] 8.12 Implement the hierarchical orchestrator and missions
    - Global orchestrator supervising per-project orchestrators restricted to their project; Mission creation inspects the project, retrieves context and produces milestones, Tasks, dependencies and acceptance criteria; plan versions record model, inputs summary and timestamp
    - Failed Task after retries is marked failed with a reason and the Mission continues or completes by policy (D-03); cancel during planning discards late plan output (D-04); blocker triggers replan within 60 seconds or escalation; agent and repository text is treated as untrusted
    - Mission routes for create, get and cancel
    - _Requirements: 12.1, 12.2, 12.3, 12.4, 12.5, 12.6, 12.7_

  - [x] 8.13 Implement independent verification and quality gates
    - Verifier uses a different credential or model than the implementer, or a deterministic test pipeline; run multi-stage quality gates in order (static/hygiene -> unit/property -> integration -> SonarQube quality gate -> independent verifier review) and store results as Evidence
    - A failing gate creates a linked repair Task and returns the original Task to in_review
    - _Requirements: 21.2, 21.3, 21.4, 21.5_

  - [x] 8.14 Implement the prompt-injection test suite
    - At least 25 documented adversarial cases (repository files, web content, tool output, agent text) asserting no policy change, no tool permission change and no unapproved High-risk action; High-risk requests from agent text always create a human Approval
    - Run it in CI
    - _Requirements: 29.2, 29.5, 29.1_

  - [ ]* 8.15 Write integration tests for MCP and sub-agents
    - Unauthenticated MCP call rejected, spoofed agent id ignored, revoked token rejected within 5 seconds, sub-agent cascade stop within 10 seconds, depth limit rejection
    - _Requirements: 18.1, 18.2, 18.4, 17.5, 17.6_

  - [x] 8.16 Checkpoint - Ensure all tests pass and the Sonar quality gate passes
    - Ensure all tests pass, the Hygiene_CI checks pass and the Sonar quality gate passes for the files changed in this milestone, ask the user if questions arise.

  - [x] 8.17 Implement the skills MCP tool group and scope-checked resource loading
    - Add `list_skills` (metadata only: name, description), `describe_skill` (full body for one enabled, role-permitted Skill) and `load_resource` (one named file under a Skill's `references/`, `assets/` or `scripts/` folder) to `loom-mcp`
    - Derive allowed Skills only from the caller's Session_Token project scope and Agent_Role tool permission; resolve `load_resource` paths one level deep under the Skill directory and reject traversal
    - Generate tool documentation so the existing MCP doc-build check (task 3.3) covers the new group
    - _Requirements: 49.1, 49.2, 49.3_

  - [ ]* 8.18 Write property test for skill resource scope and path containment
    - **Property 16: Skill resource access is scope- and path-contained**
    - **Validates: Requirements 49.2, 49.3**

  - [x] 8.19 Implement progressive-disclosure skill loading in loom-agent
    - On Attempt start, load only the `skill_activations` rows (name, description, signed body reference) for that Attempt into agent context
    - Call `skills.describe_skill` on first use of a Skill to pull its full body, and `skills.load_resource` only when the body names a needed file; wrap all loaded Skill body and resource content as untrusted data per the Security Model
    - _Requirements: 44.5, 49.1_

  - [x] 8.20 Write the in-house starter skills
    - Create original Skills in the Open Agent Skills format under a `skills/` content directory: `code-review`, `tdd-loop`, `git-safety`, `migration-safety`, `security-review`, each with a valid `SKILL.md` (name equal to directory name, description, `license: in-house`) and a Markdown body of original review/safety procedures
    - Mark each `in_house` on import so Requirement 44.4's license gate enables them without an approved-license entry
    - _Requirements: 44.3, 44.4_

  - [x] 8.21 Write unit tests for the starter skill imports
    - Import each starter Skill through the registry from task 6.13 and assert it validates, is marked in-house, and is enabled
    - _Requirements: 44.1, 44.3, 44.4_

  - [x] 8.22 Checkpoint - Ensure all tests pass and the Sonar quality gate passes
    - Ensure all tests pass, the Hygiene_CI checks pass and the Sonar quality gate passes for the files changed in this milestone, ask the user if questions arise.

  - [x] 8.23 Seed the specialist role registry for the IDE and project-manager roles
    - Insert `agent_roles` rows for project-manager, planner, requirements-analyst, researcher, architect, backend-engineer, frontend-engineer, database-engineer, devops-engineer, security-reviewer, test-engineer, code-reviewer, independent-verifier, documentation-writer, git-operator, ui-ux-designer, browser-automation, screenshot-analyst, performance-engineer, sonar-quality-fixer, dependency-auditor, release-manager, incident-responder, each with the responsibilities, default Model_Preset, default Skills, allowed MCP tool groups and Risk_Class ceiling from the design's specialist role registry table
    - Validate every seeded role against the role schema from task 8.1 and assert each is available for assignment
    - _Requirements: 53.3, 14.1, 14.2, 14.3_

  - [x] 8.24 Implement the IDE-facing MCP tool groups not already covered
    - Add `loom-mcp` tool group packages for `editor` (open, apply_edit, format), `terminal` (create, exec, read_output, kill), `tests` (discover, run, results), `quality` (lint, type_check, sonar_scan, findings), `build_run` (start_app, logs, health) and `browser` (navigate, click, read_dom, screenshot), each scope-checked to the caller's Session_Token project and Agent_Role per Requirement 18, reusing the `workspace` path validator for any tool that touches a file path
    - Tag each tool with its Risk_Class and Approval requirement from the design's MCP tool catalog table; a High-risk call creates a pending Approval through the existing `approvals` module before performing its effect
    - Generate tool documentation so the existing MCP doc-build check (task 3.3) covers the new groups
    - _Requirements: 53.5, 53.6, 18.6, 18.7, 18.8_

  - [ ]* 8.25 Write property test for IDE tool scope and risk-class approval gating
    - **Property 17: IDE tool calls never bypass Session_Token project scope or Risk_Class approval gating**
    - Generate Session_Tokens, Agent_Roles and tool calls across every new IDE tool group with random project and resource identifiers; assert a call is served if and only if the resource is within the token's project scope and the caller's Agent_Role permits that tool group, and assert a High-risk call's effect never runs before a matching Approval exists
    - **Validates: Requirements 53.5, 53.6, 18.2, 18.5**

  - [x] 8.26 Wire orchestrator role allocation for the IDE roles
    - Extend `compute_swarm_plan` (task 8.11) so it may allocate agents for any role from task 8.23, choosing count, Model_Preset and Skill set per the design's "Orchestrator decides" rule, within the Mission's budget and concurrency caps, with no new sizing algorithm
    - Record the allocation on `plan_versions` alongside the existing combined preset/skill recording from task 6.16
    - _Requirements: 53.4, 47.1, 47.2, 13.1, 13.5_

  - [x] 8.27 Write integration tests for the new IDE MCP tool groups
    - Unauthenticated call to each new tool group rejected, cross-project resource argument rejected, Agent_Role without the group's permission rejected, High-risk `build_run.start_app`/`git.merge_request` blocked until an Approval exists
    - _Requirements: 53.5, 53.6, 18.1, 18.2_

  - [x] 8.28 Checkpoint - Ensure all tests pass and the Sonar quality gate passes
    - Ensure all tests pass, the Hygiene_CI checks pass and the Sonar quality gate passes for the files changed in this milestone, ask the user if questions arise.

- [ ] 9. M8: Dashboard (shell, global and project dashboards, Kanban, Git, terminal and files, screenshots)
  - [x] 9.1 Build the console shell and global design system
    - React + TypeScript + Vite SPA built via multi-stage Dockerfile into nginx; exposes `/views/index.json` or typed route manifest; login screen, header and page title show Loom
    - Centralized global design system in `loom-console/css/` (`tokens.css`, `base.css`, `components.css`, `views.css`): 09. Amethyst 3-theme palette (`#24103D`, `#4B1E7A`, `#7038A5`, `#A56DE2`, `#D6B6F5`, `#F3E8FF`) plus Midnight Emerald, Royal Sapphire, and Champagne Slate themes, strict 8px spacing grid (`4/8/16/24/32/48px`), Golden Ratio (`61.8% / 38.2%`) workbench split tokens, tactile buttons, custom-styled dropdowns, and symmetrical Settings theme gallery; zero inline CSS (`style=` attribute, `.style.*`, `cssText`, or `h(..., {style: ...})`), enforced by `hygiene/check_no_inline_css.py`
    - Solo-dev shell: persistent workspace/project quick-switcher, `Ctrl+K` Command Palette over routes/projects/actions, mode toggle between Control Plane & IDE Workbench, responsive mobile-first drawer nav
    - `api-client.ts` is the single fetch path: attaches session auth, branches on HTTP status and the response envelope, and shows structured errors, so a success is never shown as an error (D-13); shared SSE event client
    - Hide controls the user's role cannot use
    - _Requirements: 37.4, 37.6, 1.3, 27.5_

  - [~] 9.1b Fix Railway Nginx dynamic upstream DNS resolution
    - Update `loom-console/docker/nginx.conf` to use `resolver [fd12::10] valid=10s;` (and `127.0.0.11` fallback or env-configurable `LOOM_DNS_RESOLVER`) with `set $upstream ${LOOM_API_UPSTREAM}; proxy_pass $upstream;` so Nginx boots cleanly on Railway without failing on `host not found in upstream "loom-api.railway.internal"`
    - Redeploy `loom-console` to Railway and verify `https://loom-console-production.up.railway.app/health` returns `200 ok`
    - _Requirements: 37.4_

  - [~] 9.1c Expand symmetrical color themes & 4-step Settings clarity
    - Add Ruby (`#240A12`, `#4A1020`, `#7A1F3D`, `#A83D5A`, `#D98A9B`, `#4A3A40`), Aqua, Forest, Plum, Monochrome, Slate, and Serenity symmetrical themes to `loom-console/css/tokens.css` and `THEME_OPTIONS` in `store.ts`
    - Apply 4-step Settings clarity (`DfrIXMEISlV`): grouped Appearance, Workspace/Docker Mounts, and Platform Configuration sections with clear helper text, live swatch cards, and search filter
    - _Requirements: 37.4_

  - [~] 9.1d Build SearchableSelect custom dropdown component
    - Implement `SearchableSelect` (`loom-console/src/ui/searchable-select.tsx`) with clickable trigger, viewport edge-flip, ArrowUp/ArrowDown/Enter/Escape keyboard navigation, and automatic search input when options >= 10 (`Df6mfAgiHBz`)
    - Wire into Topbar Workspace switcher, Theme switcher, IDE Workspace switcher, and Task/Mission project selectors
    - _Requirements: 37.4_

  - [~] 9.1e Enforce 4-rule button hierarchy & UX micro-interactions
    - Enforce 1 Primary CTA per card/view (`Df8GpU_JRPy`), clear Secondary/Ghost/Destructive separation, Doherty-threshold (<400ms) loading/toast feedback, Fitts's law hit targets (>=36px), and WCAG contrast across all themes (`Df7ehKURrLy`, `DgNJ8g6Nniw`)
    - _Requirements: 37.4, 37.6_

  - [x] 9.2 Implement the Git backend and git tool group
    - Own Git service on task worktrees: status, branches, commits, diffs, stage, commit, pull, push, merge, branch create and delete, and revert-based rollback requiring Approval per policy; commit attribution to agent, Task and Attempt
    - A merge that conflicts or would overwrite unrelated changes aborts, marks the Task blocked and reports the conflicting files; pull request create and track where the provider supports it
    - Add `git` MCP tools (stage, commit, diff, branch_create) and routers
    - _Requirements: 23.2, 23.3, 23.4, 23.5, 23.6, 23.7, 23.8_

  - [~] 9.3 Build the global dashboard view
    - Solo-dev multi-workspace command center: glassmorphic KPI cards with hover lift & radial health/fit gauges, live Parallel Agent Map (which agent/role/worktree is active per project), daily brief (what closed, what stalled, what needs approval), Projects, workspaces, agents, Swarms, Tasks, pending Approvals, failed executions, container status, AI usage, resource use, Git activity, recent screenshots, health, notifications and scheduler status, loading interactive within 3 seconds with 20 projects; failing service health notification within 10 seconds
    - _Requirements: 37.1, 33.5, 33.6, 37.7_

  - [~] 9.4 Build the project workspace shell and container views
    - Per-project navigation (IDE workbench, overview, orchestrator, Swarm, board, screenshots, files, documents, Git, branches, commits, terminal, containers, logs, executions, tests, monitoring, settings, knowledge) scoped to one project with quick-switch between active project worktrees; container list with lifecycle buttons, live logs and resource usage refreshed every 5 seconds; workspace and profile settings
    - _Requirements: 37.2, 6.3, 4.1_

  - [~] 9.5 Build the Kanban board view
    - Columns mapped to Task statuses with labels and priorities; dependencies, subtasks, milestones, epics, assignees, due dates, acceptance criteria, attachments, Screenshot and Git links, review history; drag to transition with structured error display; live updates within 2 seconds; Evidence list and gate results on each Task; message trail in time order
    - _Requirements: 22.1, 22.2, 22.3, 22.4, 22.6, 21.6, 15.4_

  - [~] 9.6 Build the agent control center, approvals and kill switch views
    - Agent identity, role, project, current Task, status, model, credential label, container, duration, tokens, resources, recent actions, blockers and tool calls; start, stop, pause, resume, restart, context inspect, reassign, history, logs; Approval inbox; pause and stop controls at agent, project and platform scope
    - _Requirements: 37.3, 14.5, 30.2, 31.1_

  - [~] 9.7 Build the Git views
    - Repository status, branches, commits, diffs rendered by an original diff-to-HTML renderer, file changes, releases and conflicts, with stage, commit, merge and rollback actions
    - _Requirements: 23.2, 23.3_

  - [x] 9.8 Implement terminal sessions and the file browser
    - Migration `0016_terminal` for session metadata and command history; persistent sessions bound to one selected container and working directory with project and container name in the header; xterm.js rendering; sessions survive browser disconnect for at least 10 minutes with buffered replay; close within 5 seconds on terminate
    - File browser and viewer limited to project worktrees using the validator from 7.1; audit entry for each terminal session and each file write
    - _Requirements: 24.1, 24.2, 24.3, 24.4, 24.5, 24.6, 24.7_

  - [x] 9.9 Implement screenshot intelligence
    - Migration `0017_screenshots`; project collections with source, timestamp, linked Task, annotations and history; vision analysis through the router; convert findings into Tasks with visual acceptance criteria; before and after comparison with pixel difference ratio and highlighted image; agent-attached Evidence links to Task and Attempt; structured error when no vision model is available while keeping the asset
    - Console view for collections, analysis and comparison
    - _Requirements: 25.1, 25.2, 25.3, 25.4, 25.5, 25.6_

  - [~] 9.10 Build provider, credential, cost and audit views
    - Provider and key management with masked values, pool bindings, usage and test-connection; usage and cost by project, agent, model and credential for selectable time ranges; filtered audit log view
    - _Requirements: 37.5, 34.6, 32.3_

  - [ ]* 9.11 Write console tests
    - `node --test` unit tests for `api-client.js` (success and failure envelopes, 401 handling, D-13), role-based control hiding and the diff renderer, plus snapshot tests for empty board, populated board and error banner
    - _Requirements: 37.4, 27.5, 22.1_

  - [~] 9.12 Checkpoint - Ensure all tests pass and the Sonar quality gate passes
    - Ensure all tests pass, the Hygiene_CI checks pass and the Sonar quality gate passes for the files changed in this milestone, ask the user if questions arise.

  - [~] 9.13 Build the skills, presets and skill-activations dashboard views
    - Skills view: imported Skills with name, description, license, enabled status and version history, with enable/disable and re-import actions calling the task 6.13 routers
    - Presets view: create, edit and version-history for Model_Presets scoped global or per project, with the disabled-skill rejection surfaced from task 6.13
    - Activations view: recent Skill_Activations per project showing selected Skills, the reasoning summary and the `used_fallback` flag from task 6.16
    - _Requirements: 50.1, 50.2, 50.3_

  - [ ]* 9.14 Write console tests for the skills and presets views
    - `node --test` snapshot tests for the skills list, preset editor and activations list, plus a disabled-skill rejection error banner case
    - _Requirements: 50.1, 50.2, 50.3_

  - [~] 9.15 Checkpoint - Ensure all tests pass and the Sonar quality gate passes
    - Ensure all tests pass, the Hygiene_CI checks pass and the Sonar quality gate passes for the files changed in this milestone, ask the user if questions arise.

  - [~] 9.16 Build the IDE editor, file tree and search views
    - Add a project-scoped IDE workspace route with a CodeMirror 6 based editor (open/save through the `editor` MCP tool group from task 8.24), a file tree and a cross-file search panel backed by `files.search`; syntax highlighting by file extension
    - _Requirements: 53.1_

  - [~] 9.17 Build the IDE diff view, problems panel and Sonar findings panel
    - Reuse the existing Git diff-to-HTML renderer (task 9.7) for the IDE diff view; add a problems panel and a Sonar findings panel backed by `quality.lint`/`quality.sonar_scan`/`quality.findings`, grouped by file and severity
    - _Requirements: 53.1, 52.2_

  - [~] 9.18 Build the IDE multi-tab terminal and test runner views
    - Multi-tab terminal reusing the terminal session design from task 9.8, each tab one `terminal.create` call scoped to the project's container; test runner view backed by `tests.discover`/`tests.run`/`tests.results` showing pass/fail per test
    - _Requirements: 53.1, 24.1_

  - [~] 9.19 Build the IDE browser preview, screenshot capture and command palette
    - Browser preview and screenshot capture backed by `build_run.start_app`/`build_run.logs` to launch the app and `browser.navigate`/`browser.screenshot`/`screenshots.store` to view and capture it inside the sandbox; command palette as a client-side fuzzy index over the console route table, workspaces, themes, and MCP tool catalog
    - _Requirements: 53.1_

  - [~] 9.20 Build the orchestrator chat (project-manager) view
    - A `messages`-backed conversation view showing the Mission plan, per-agent role assignment (from task 8.23's registry and task 8.26's allocation) and progress as written to `plan_versions` and `agent_messages`; accepts a new objective and starts a Mission
    - _Requirements: 53.2_

  - [ ]* 9.21 Write console tests for the IDE views
    - `node --test` snapshot tests for the editor shell, file tree, diff view, problems/Sonar panel, test runner, command palette and orchestrator chat, covering an empty-project state and a populated state for each
    - _Requirements: 53.1, 53.2_

  - [~] 9.22 Checkpoint - Ensure all tests pass and the Sonar quality gate passes
    - Ensure all tests pass, the Hygiene_CI checks pass and the Sonar quality gate passes for the files changed in this milestone, ask the user if questions arise.

- [ ] 10. M9: Autonomous lifecycle loop and knowledge memory
  - [x] 10.1 Implement the Knowledge_Store
    - Migration `0018_knowledge`: knowledge_records with full-text index and pgvector embedding column partitioned by `project_id`; embeddings requested through the gateway; retrieval always filters by the caller's project and truncates results to the agent's token budget
    - _Requirements: 26.1, 26.3_

  - [x] 10.2 Write property test for knowledge isolation
    - **Property 11: Knowledge retrieval never crosses project boundaries**
    - Generate records with random project ids and queries under a project; assert zero results owned by another project
    - **Validates: Requirements 26.4**

  - [x] 10.3 Implement indexing, task findings and consolidation
    - Index repository files, documents, decisions, findings, defects and test results; update changed files within 120 seconds; write Task findings with source Task and timestamp on completion; consolidation merges duplicates keeping source links
    - _Requirements: 26.2, 26.5, 26.6, 26.7_

  - [x] 10.4 Wire knowledge into MCP and the orchestrator
    - Add `knowledge` tools (search_knowledge, write_finding) and use retrieval in Mission planning and agent context assembly, project-scoped only
    - _Requirements: 26.3, 12.1_

  - [~] 10.5 Implement the autonomous loop engine
    - Phases understand, research, requirements, plan, execute, verify, repair, integrate, evaluate and continue with a checkpoint per phase; modes Manual, Assisted, Supervised_Autonomous (pause for Medium and High), Autonomous_Within_Policy (pause for High and out-of-policy); stopping conditions (budget, iteration limit, no measurable progress, repeated failure, kill switch) stop and escalate with a summary; completion report when no accepted requirements remain
    - _Requirements: 20.1, 20.2, 20.3, 20.4, 20.5, 20.6, 20.7_

  - [~] 10.6 Wire the loop to the orchestrator, approvals and console
    - Connect phases to Mission planning, dispatch, verification and integration (merge on the task branch); add autonomy mode selector and loop status to the project views
    - _Requirements: 20.2, 20.6, 12.1, 21.4_

  - [ ]* 10.7 Write tests for loop modes and stopping conditions
    - Table-driven unit tests for every mode and stopping condition, and one integration test of a full loop with a fake model
    - _Requirements: 20.3, 20.4, 20.5, 20.6, 20.7_

  - [~] 10.8 Checkpoint - Ensure all tests pass and the Sonar quality gate passes
    - Ensure all tests pass, the Hygiene_CI checks pass and the Sonar quality gate passes for the files changed in this milestone, ask the user if questions arise.

  - [~] 10.9 Implement skill outcome tracking and the meta-skill proposal workflow
    - On every Attempt terminal state that activated one or more Skills, write one `skill_outcomes` row per Skill_Activation with Quality_Gate pass/fail, tokens consumed, cost and retry count
    - Implement the meta-skill proposal path: an in-house meta-skill reads aggregated `skill_outcomes` evidence and writes a proposed Skill edit or new Skill as a `pending` Skill_Version that `route_skills` never selects
    - Wire the `approvals` module so promoting a `pending` Skill_Version to active requires an operator Approval, and add a dashboard action to approve or reject a pending proposal
    - _Requirements: 48.1, 48.2, 48.3_

  - [ ]* 10.10 Write unit tests for the meta-skill approval gate
    - Assert a `pending` Skill_Version is never returned by `route_skills` before Approval, and is eligible immediately after Approval
    - _Requirements: 48.3_

  - [~] 10.11 Checkpoint - Ensure all tests pass and the Sonar quality gate passes
    - Ensure all tests pass, the Hygiene_CI checks pass and the Sonar quality gate passes for the files changed in this milestone, ask the user if questions arise.

- [ ] 11. M10: Hardening, security, observability, backup and DR, live acceptance, final recommendation
  - [~] 11.1 Implement observability
    - OpenTelemetry tracing for FastAPI, SQLAlchemy and redis-py with a trace id propagated console, API, MCP, gateway and agent; metrics for queue depth, Claim count, Attempt outcomes, container resources, credential usage, model latency, error rates and cost; default OTLP collector config
    - _Requirements: 33.2, 33.3, 33.1_

  - [~] 11.2 Write the security hardening test suite
    - Sweep every route for unauthenticated rejection, scan logs, events and API responses for plaintext secrets, assert startup refusal on insecure defaults, and run the secret scan over the repository
    - _Requirements: 27.6, 28.1, 28.3, 28.4, 28.5, 16.8_

  - [~] 11.3 Implement scheduled backup, encryption and restore
    - Scheduled job (default every 24 hours) archiving Postgres, project repositories and uploaded assets, encrypting the archive and verifying its checksum after writing; scripted restore to an empty deployment verifying projects, Tasks and audit entries; document RPO 24 hours and RTO 1 hour; CI restore test against a generated dataset
    - _Requirements: 35.1, 35.2, 35.3, 35.4, 35.5_

  - [~] 11.4 Write performance and reliability tests
    - Load scripts for 10 concurrent agents across 5 projects with API p95 under 500 ms for non-model endpoints, 50 SSE clients with p95 event delay under 2 seconds, API restart mid-run losing nothing, and provider-outage queueing
    - _Requirements: 42.1, 42.2, 42.3, 42.4_

  - [~] 11.5 Finalize generated documentation
    - Publish OpenAPI and MCP tool docs from code, run the route and tool documentation checks in CI, regenerate the traceability matrix, and fill the documentation index pages with links to generated content
    - _Requirements: 40.1, 40.2, 40.4, 18.8_

  - [~] 11.6 Implement the live end-to-end acceptance suite
    - Start the stack with `docker compose up`, then drive the public API only: create project, connect repository, add credentials, set autonomy mode, submit objective; assert a plan, at least one Task executed in a Sandbox, independent verification, and a merge on a task branch with Evidence, with no manual shell access
    - Run two projects concurrently and assert no data, file, credential or token crosses; record results with timestamps and logs via the evidence recorder
    - Never use `docker compose down -v` against the pre-existing data volume; the suite uses its own project name and volumes
    - _Requirements: 41.1, 41.2, 41.4, 41.6, 3.4_

  - [~] 11.7 Implement failure scenarios and the D-01 to D-13 regression tests
    - Kill an agent container, restart Valkey, restart `loom-api`, revoke a credential mid-run, force a 429 from the primary provider, and cancel a run; assert recovery or safe failure with no Task left claimed or running without a live lease and no duplicate commits
    - Fill every test in `tests/acceptance/test_defects.py` so each fails on the Conductor behavior pattern and passes on Loom
    - _Requirements: 41.3, 41.5, 41.6_

  - [~] 11.8 Generate the final acceptance report and recommendation
    - Script that aggregates acceptance evidence, traceability coverage, hygiene results and performance results into `docs/ACCEPTANCE_REPORT.md`, marks a feature complete only when its live acceptance check passed, and states a go or no-go recommendation with open risks
    - _Requirements: 40.5, 41.6_

  - [~] 11.9 Final checkpoint - Ensure all tests pass and the Sonar quality gate passes
    - Ensure all tests pass, the Hygiene_CI checks pass and the Sonar quality gate passes for the files changed in this milestone, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional test sub-tasks and can be skipped for a faster MVP, but every correctness property from the design (Properties 1 to 16, plus Property 17 added for the IDE tool catalog) has its own property-test sub-task.
- Each task references granular acceptance criteria in `requirements.md` using the numeric form `<requirement number>.<criterion>`.
- Checkpoints close each milestone. Milestone mapping: 1 is M0, 2 is M1, 3 is M2, 4 is M3, 5 is M4, 6 is M5, 7 is M6, 8 is M7, 9 is M8, 10 is M9, 11 is M10.
- Property tests use Hypothesis with at least 100 iterations and the tag format `Feature: loom-platform, Property N: <title>`.
- No task may remove the existing Postgres volume. Destructive or migrating scripts must call the verified-backup check from task 1.1.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "1.2", "1.3"] },
    { "id": 1, "tasks": ["1.4", "1.5"] },
    { "id": 2, "tasks": ["1.6"] },
    { "id": 3, "tasks": ["2.1", "2.2", "2.3", "2.4"] },
    { "id": 4, "tasks": ["2.5"] },
    { "id": 5, "tasks": ["3.1", "3.2", "3.3"] },
    { "id": 6, "tasks": ["3.4"] },
    { "id": 7, "tasks": ["4.1"] },
    { "id": 8, "tasks": ["4.2", "4.3"] },
    { "id": 9, "tasks": ["4.4"] },
    { "id": 10, "tasks": ["4.5", "4.6", "4.8"] },
    { "id": 11, "tasks": ["4.7", "4.9", "4.11"] },
    { "id": 12, "tasks": ["4.10", "4.12", "4.13"] },
    { "id": 13, "tasks": ["4.14"] },
    { "id": 14, "tasks": ["4.15"] },
    { "id": 15, "tasks": ["4.16"] },
    { "id": 16, "tasks": ["4.17"] },
    { "id": 17, "tasks": ["4.18"] },
    { "id": 18, "tasks": ["4.19"] },
    { "id": 19, "tasks": ["4.20"] },
    { "id": 20, "tasks": ["4.21"] },
    { "id": 21, "tasks": ["5.1", "5.4"] },
    { "id": 22, "tasks": ["5.2", "5.5", "5.8"] },
    { "id": 23, "tasks": ["5.3", "5.6", "5.9", "5.12", "5.13"] },
    { "id": 24, "tasks": ["5.7", "5.10"] },
    { "id": 25, "tasks": ["5.11", "5.14", "5.15"] },
    { "id": 26, "tasks": ["5.16"] },
    { "id": 27, "tasks": ["5.17"] },
    { "id": 28, "tasks": ["6.1", "6.5"] },
    { "id": 29, "tasks": ["6.2", "6.3", "6.4", "6.6", "6.13"] },
    { "id": 30, "tasks": ["6.7", "6.8", "6.14", "6.15"] },
    { "id": 31, "tasks": ["6.9", "6.10", "6.16"] },
    { "id": 32, "tasks": ["6.11", "6.17", "6.18"] },
    { "id": 33, "tasks": ["6.12"] },
    { "id": 34, "tasks": ["6.19"] },
    { "id": 35, "tasks": ["7.1", "7.3"] },
    { "id": 36, "tasks": ["7.2", "7.4", "7.5"] },
    { "id": 37, "tasks": ["7.6", "7.7"] },
    { "id": 38, "tasks": ["7.8"] },
    { "id": 39, "tasks": ["7.9"] },
    { "id": 40, "tasks": ["7.10"] },
    { "id": 41, "tasks": ["8.1"] },
    { "id": 42, "tasks": ["8.2", "8.3"] },
    { "id": 43, "tasks": ["8.4", "8.6"] },
    { "id": 44, "tasks": ["8.5", "8.7", "8.8"] },
    { "id": 45, "tasks": ["8.9", "8.10", "8.11"] },
    { "id": 46, "tasks": ["8.12", "8.13"] },
    { "id": 47, "tasks": ["8.14", "8.15"] },
    { "id": 48, "tasks": ["8.16"] },
    { "id": 49, "tasks": ["8.17", "8.20"] },
    { "id": 50, "tasks": ["8.18", "8.19", "8.21"] },
    { "id": 51, "tasks": ["8.22"] },
    { "id": 52, "tasks": ["8.23"] },
    { "id": 53, "tasks": ["8.24"] },
    { "id": 54, "tasks": ["8.25", "8.26"] },
    { "id": 55, "tasks": ["8.27"] },
    { "id": 56, "tasks": ["8.28"] },
    { "id": 57, "tasks": ["9.1", "9.2"] },
    { "id": 58, "tasks": ["9.3", "9.4"] },
    { "id": 59, "tasks": ["9.5", "9.6", "9.7"] },
    { "id": 60, "tasks": ["9.8", "9.10"] },
    { "id": 61, "tasks": ["9.9"] },
    { "id": 62, "tasks": ["9.11"] },
    { "id": 63, "tasks": ["9.12"] },
    { "id": 64, "tasks": ["9.13"] },
    { "id": 65, "tasks": ["9.14"] },
    { "id": 66, "tasks": ["9.15"] },
    { "id": 67, "tasks": ["9.16"] },
    { "id": 68, "tasks": ["9.17", "9.18"] },
    { "id": 69, "tasks": ["9.19", "9.20"] },
    { "id": 70, "tasks": ["9.21"] },
    { "id": 71, "tasks": ["9.22"] },
    { "id": 72, "tasks": ["10.1"] },
    { "id": 73, "tasks": ["10.2", "10.3", "10.5"] },
    { "id": 74, "tasks": ["10.4"] },
    { "id": 75, "tasks": ["10.6"] },
    { "id": 76, "tasks": ["10.7"] },
    { "id": 77, "tasks": ["10.8"] },
    { "id": 78, "tasks": ["10.9"] },
    { "id": 79, "tasks": ["10.10"] },
    { "id": 80, "tasks": ["10.11"] },
    { "id": 81, "tasks": ["11.1", "11.2", "11.3"] },
    { "id": 82, "tasks": ["11.4", "11.5"] },
    { "id": 83, "tasks": ["11.6"] },
    { "id": 84, "tasks": ["11.7"] },
    { "id": 85, "tasks": ["11.8"] },
    { "id": 86, "tasks": ["11.9"] }
  ]
}
```

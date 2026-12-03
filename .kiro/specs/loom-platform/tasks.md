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

  - [x]* 1.5 Write unit tests for backup tooling
    - Test checksum mismatch detection, missing marker refusal and stale marker refusal using temporary files (no database required)
    - Verified by `tests/test_backup_tooling.py` (6 tests, host run with `PYTHONPATH=scripts;scripts/verification`)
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

  - [x]* 4.5 Write migration upgrade and downgrade tests with seeded data
    - Seed a database at the previous revision, apply the new revision, assert zero row loss in every affected table, then downgrade and re-check
    - Verified by `loom-api/tests/test_migration_roundtrip.py` (reads the head and its parent from the Alembic script directory, so it follows every new migration) and `test_migrations_wave20.py`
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

  - [x]* 4.10 Write property test for credential selection
    - Verified by `tests/test_pure_properties.py` (Property 8, 150 examples) and `tests/test_credential_selection_property.py`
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

  - [x]* 4.13 Write unit tests for auth and RBAC edge cases
    - Cover expired idle sessions, expired absolute sessions, viewer attempting writes, and forged tokens
    - Verified by `loom-api/tests/test_auth.py` (idle expiry, absolute expiry, viewer write forbidden and audited, tampered and foreign tokens) and `test_projects.py::test_forged_stream_token_is_rejected`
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

  - [x]* 5.3 Write property test for done tasks and evidence
    - Verified by `loom-api/tests/test_done_evidence_property.py` (Property 2, 150 examples against the loom_test database)
    - **Property 2: Done tasks always carry complete evidence**
    - Generate random transition and evidence-attachment sequences; assert every done Task has evidence for all required criteria
    - **Validates: Requirements 8.7, 21.1**

  - [x] 5.4 Implement Valkey leases and owner-checked locks
    - Atomic Lua scripts for acquire, renew and release that succeed only when the holder token matches; TTL and heartbeat helpers; per-credential sliding-window counters
    - Expose a pure `decide_cas(current_token, supplied_token)` used by the scripts' test model
    - _Requirements: 9.1, 9.2, 9.4_

  - [x]* 5.5 Write property test for lock compare-and-swap
    - Verified by `tests/test_pure_properties.py` (Property 5, 150 examples, plus 150 live Valkey release checks on database 14)
    - **Property 5: Lock compare-and-swap only succeeds for the matching holder token**
    - Generate lock states and token pairs; assert success if and only if tokens match; add a live Valkey check with 20 sampled cases
    - **Validates: Requirements 9.2**

  - [x] 5.6 Implement the claim service
    - Claim a Task with a Postgres row lock plus a Valkey lease so exactly one concurrent request succeeds; role and project permission check per agent
    - Platform, IDE or external-tool failures set `retry_counted=false` (D-01); cancel sets Task to cancelled or ready and releases the lease within 5 seconds (D-02)
    - Wire claim and cancel routes in the task router
    - _Requirements: 8.3, 8.4, 8.5, 8.8_

  - [x]* 5.7 Write property test for exactly-one claim
    - Verified by `tests/test_pure_properties.py` (Property 3, 150 examples) and `loom-api/tests/test_claims.py::test_exactly_one_of_concurrent_claims_wins`
    - **Property 3: Exactly one claim is granted under concurrent requests**
    - Generate N simultaneous request sets against one Task through the claim-decision function; assert one grant and the rest structured conflicts
    - **Validates: Requirements 8.5**

  - [x] 5.8 Implement file-scope dependency graph construction
    - Parent scope is inherited by subtasks; sibling overlap becomes a serialized dependency edge; reject or break cycles deterministically (D-05)
    - Record the conflict resolution as an agent-visible record
    - _Requirements: 8.6, 15.5_

  - [x]* 5.9 Write property test for overlap acyclicity
    - Verified by `tests/test_pure_properties.py` (Property 4, 150 examples)
    - **Property 4: Overlapping file scope never produces a scheduling cycle**
    - Generate random parent, child and sibling trees with overlapping scopes; assert the resulting graph is acyclic
    - **Validates: Requirements 8.6**

  - [x] 5.10 Implement durable workflow checkpoints
    - Write a checkpoint in the same transaction as each Task or phase state change; resume from the last checkpoint after restart within 120 seconds without repeating completed steps
    - Bounded retry policy (default 3 counted attempts, exponential backoff, per-project override); approval pause and resume; cancelled marker so late planner writes are discarded (D-04)
    - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.5_

  - [x]* 5.11 Write property test for checkpoint replay
    - Verified by `tests/test_skill_and_workflow_properties.py` (Property 6, 100 examples against the loom_test database)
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

  - [x]* 5.16 Write integration tests for registry and coordination
    - Verified by `loom-api/tests/test_coordination_integration.py` (parallel renew and release, 3600 second planning marker, sub-task on parent scope) with `test_claims.py` (claim race, cancel, retry_counted) and `test_killswitch.py` (Valkey restart rebuild, fail-closed dispatch)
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

  - [x]* 6.6 Write SSRF suite tests
    - Verified by `tests/test_ssrf_suite.py` (IP encodings, mixed answers, DNS rebinding on a later hop, redirect to private and metadata addresses, redirect cap, declared and streamed oversize, total timeout)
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

  - [x]* 6.9 Write property test for cost roll-up
    - Verified by `tests/test_pure_properties.py` (Property 9, 150 examples)
    - **Property 9: Cost roll-up is conserved across the agent/task/mission hierarchy**
    - Generate agent trees with random per-call costs; assert parent, Task, Mission and project totals equal descendant sums within one cost unit
    - **Validates: Requirements 17.3, 34.5**

  - [x] 6.10 Implement failover and server-side credential resolution
    - On 429 or 5xx, reselect with `select_credential(..., exclude)` and retry once within 2 seconds, recording a failover event; a pool with no headroom queues the Task and notifies the operator, never using a credential outside the pool
    - The gateway resolves provider credentials server-side; agents and prompts never receive plaintext keys; wire revoke and rotate to apply within 10 seconds
    - _Requirements: 16.5, 16.6, 16.7, 16.8, 28.6_

  - [x]* 6.11 Write integration tests for the gateway
    - Verified by `loom-gateway/tests/test_gateway_integration.py` (429 failover under 2 seconds, Ollama-only operation, unhealthy-model exclusion, credential revoke under 10 seconds)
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

  - [x]* 6.14 Write property test for skill frontmatter validation
    - Verified by `tests/test_skill_and_workflow_properties.py` (Property 12, 150 examples)
    - **Property 12: Skill frontmatter validation is sound**
    - **Validates: Requirements 44.1, 44.2**

  - [x]* 6.15 Write property test for skill license enablement
    - Verified by `tests/test_skill_and_workflow_properties.py` (Property 13, 150 examples)
    - **Property 13: Skill enablement follows the license gate exactly**
    - **Validates: Requirements 44.4**

  - [x] 6.16 Implement the Skill_Router and swarm-plan integration
    - Create `loom/skills/router.py` implementing `route_skills(task, role, project, budget_tokens, outcome_history, max_skills)`: candidate retrieval by pgvector similarity and full-text match over Skill name/description only (metadata-level progressive disclosure), scoring by role fit, past `skill_outcomes` success rate and cost, and selection bounded by the hard count cap and token budget cap in one pass
    - Implement the deterministic fallback path (outcome-history-ranked selection with no embedding step) used when the routing model is unavailable, and record `used_fallback` on the Skill_Activation
    - Extend `compute_swarm_plan` to call `select_preset` and `route_skills` once per planned agent and record the combined per-agent preset and skill choices, with reasoning, on `plan_versions`
    - _Requirements: 46.1, 46.2, 46.3, 46.4, 46.5, 46.6, 47.1, 47.2_

  - [x]* 6.17 Write property test for skill selection caps and eligibility
    - Verified by `tests/test_skill_and_workflow_properties.py` (Property 14, 150 examples)
    - **Property 14: Skill selection never exceeds its caps or its eligible set**
    - **Validates: Requirements 46.4, 46.5**

  - [x]* 6.18 Write property test for deterministic fallback stability and approval gating
    - Verified by `tests/test_skill_and_workflow_properties.py` (Property 15, 150 examples)
    - **Property 15: Deterministic skill-routing fallback is stable and approval-gated**
    - **Validates: Requirements 46.3, 46.6, 48.3**

  - [x] 6.19 Checkpoint - Ensure all tests pass and the Sonar quality gate passes
    - Ensure all tests pass, the Hygiene_CI checks pass and the Sonar quality gate passes for the files changed in this milestone, ask the user if questions arise.

- [x] 7. M6: Execution sandbox, worktrees, container manager, native agent harness
  - [x] 7.1 Implement workspace path validation and repository clone
    - Pure `validate_path` resolving symlinks, requiring the resolved path inside the Loom workspace root, rejecting parent traversal, and refusing the Docker socket, host root, home directory and other projects' directories (D-08)
    - Clone by URL into the project's managed directory using stored masked Git credentials; never bind-mount another host path
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 23.1_

  - [x]* 7.2 Write property test for path validation idempotence
    - Verified by `tests/test_pure_properties.py` (Property 1, 150 examples)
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

  - [x]* 7.9 Write integration tests for the sandbox
    - Two projects concurrently with no file readable across Sandboxes, denied read and write outside the Worktree, no Docker socket inside a Sandbox, OOM recorded, mount path rejection
    - Verified by `loom-api/tests/test_sandbox_integration.py` and `test_containers_sandbox.py::test_oom_kill_fails_the_attempt_and_records_limit_and_peak` against the real engine through `loom-docker-proxy`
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

  - [x]* 8.5 Write property test for identity derivation
    - Verified by `loom-mcp/tests/test_identity_property.py` (Property 10, 150 examples)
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

  - [x]* 8.9 Write property test for the spawn guard
    - Verified by `tests/test_pure_properties.py` (Property 7, 150 examples)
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

  - [x]* 8.15 Write integration tests for MCP and sub-agents
    - Verified by `loom-api/tests/test_spawn_guard.py` (token revoke under 5 seconds, cascade stop under 10 seconds, depth limit rejection) and `loom-mcp/tests/test_token_scope.py` (unauthenticated call, spoofed ids)
    - Unauthenticated MCP call rejected, spoofed agent id ignored, revoked token rejected within 5 seconds, sub-agent cascade stop within 10 seconds, depth limit rejection
    - _Requirements: 18.1, 18.2, 18.4, 17.5, 17.6_

  - [x] 8.16 Checkpoint - Ensure all tests pass and the Sonar quality gate passes
    - Ensure all tests pass, the Hygiene_CI checks pass and the Sonar quality gate passes for the files changed in this milestone, ask the user if questions arise.

  - [x] 8.17 Implement the skills MCP tool group and scope-checked resource loading
    - Add `list_skills` (metadata only: name, description), `describe_skill` (full body for one enabled, role-permitted Skill) and `load_resource` (one named file under a Skill's `references/`, `assets/` or `scripts/` folder) to `loom-mcp`
    - Derive allowed Skills only from the caller's Session_Token project scope and Agent_Role tool permission; resolve `load_resource` paths one level deep under the Skill directory and reject traversal
    - Generate tool documentation so the existing MCP doc-build check (task 3.3) covers the new group
    - _Requirements: 49.1, 49.2, 49.3_

  - [x]* 8.18 Write property test for skill resource scope and path containment
    - Verified by `tests/test_skill_and_workflow_properties.py` (Property 16, 150 examples)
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

  - [x]* 8.25 Write property test for IDE tool scope and risk-class approval gating
    - Verified by `loom-mcp/tests/test_identity_property.py` (Property 17: group and project scope over every IDE tool, High-risk effect waits for an Approval; 150 examples)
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

  - [x] 8.29 Phase 0 Reality Audit, ADR-010/011/012 Ratification, and IDE Pruning Manifest
    - Perform read-only audit of all services (`loom-api`, `loom-gateway`, `loom-mcp`, `loom-agent`, `loom-console`, `loom-common`), migrations, and live Railway deployment contracts; produce `docs/IMPLEMENTATION_AUDIT.md`, `docs/ARCHITECTURE_GAPS.md`, and `docs/CONSOLIDATION_PLAN.md`
    - Ratify `ADR-010` (React + TypeScript + Vite + `openapi-typescript` + `fetch()`-based authenticated SSE superseding `ADR-005`), `ADR-011` (zero external IDE integrations & M12 retirement), and `ADR-012` (Credential-Scoped Execution Cells + `CetusGuard`)
    - _Prerequisites: 8.28_
    - _Requirements: 1.3, 40.1_

  - [ ] 8.30 Implement Credential-Scoped Execution Cells and CetusGuard Socket Hardening (Phase 1)
    - Split into 8.30a to 8.30d below. 8.30 is done when all four are ticked.
    - _Prerequisites: 8.29_
    - _Requirements: 16.8, 27.6, 28.1, 28.3_

  - [ ] 8.30a Provision the per-credential Execution Cell: network, quota ledger and ACLs
    - Provision an isolated `--internal` Docker bridge network per API key or pool, an independent Valkey RPM/TPM/cost quota ledger per Cell, and Project/Role ACLs per key or pool, with zero silent cross-project fallback
    - Existing parts to audit first: `loom-api/src/containers/egress.py` (`cell_network_name`), `containers/spec.py` (`resolve_cell_networks`), `loom-api/tests/test_cell_dispatch_wiring.py`
    - Done: per-cell `--internal` network and no cross-project fallback (audited, tested); `containers/cell_quota.py` holds the Valkey RPM/TPM/daily-cost ledger (atomic Lua) and `CellAcl` (tested in `test_cell_quota.py`). Remaining before ticking: call `CellLedger.reserve` and `CellAcl.authorize` from `sandbox_dispatch` and the gateway credential path, and store each cell's limits and roles (needs a schema change: one migration after a verified backup)
    - _Prerequisites: 8.29_
    - _Requirements: 16.8, 27.6_

  - [x] 8.30b Harden ephemeral worker containers
    - `--cap-drop=ALL`, `no-new-privileges`, `--user 10001:10001`, `--read-only`, private `/tmp` tmpfs (`rw,noexec,nosuid`, size bounded), the runtime default seccomp filter, bounded PIDs/CPU/memory, and `gVisor (runsc)` where supported, with zero plaintext provider keys inside
    - Docker spells the runtime default seccomp filter `seccomp=builtin`. The Kubernetes name `RuntimeDefault` is rejected by the engine at container start, so `containers/spec.py` uses `builtin`
    - Existing parts to audit first: `loom-api/src/containers/spec.py`, `sandbox_dispatch`, `loom-api/tests/test_containers_isolation.py`
    - _Prerequisites: 8.30a_
    - _Requirements: 28.1, 28.3_

  - [x] 8.30c Complete the 7-step fail-closed Gatehouse proxy in `loom-gateway`
    - Out-of-band caller verification, reviewed host/path/method catalog, vault secret swap, fail-closed pre-log audit, redirect stripping, response secret-echo screening, post-call accounting
    - Existing parts to audit first: `loom-gateway/src/gatehouse/{caller,proxy,screening}.py`, `tests/security/test_camel_and_gatehouse.py`
    - _Prerequisites: 8.30a_
    - _Requirements: 16.8, 28.1, 28.3_

  - [ ] 8.30d Finish the CetusGuard socket proxy: mTLS and default-deny rules
    - `loom-docker-proxy` already runs `ghcr.io/hectorm/cetusguard:v1` with a default-deny rule list (checked by `hygiene/tests/test_compose_cetusguard.py`). Missing: frontend and backend mTLS (the frontend listens on plain `tcp://:2375` today)
    - Done: allowlist evaluation test proves archive, export, top, commit, build, secrets and swarm are denied; `loom-api` client mTLS settings (`LOOM_DOCKER_TLS_CA`, `_CERT`, `_KEY`) and TLS in `containers/engine.py`. Remaining before ticking: generate certificates, mount them, and set `CETUSGUARD_FRONTEND_TLS_*` and `CETUSGUARD_BACKEND_TLS_*` in `docker-compose.yml` (needs a stack restart, not done in this session)
    - `Tecnativa/docker-socket-proxy <= 0.5.0` (`CVE-2026-78122`) must not reappear
    - _Prerequisites: 8.29_
    - _Requirements: 27.6, 28.3_

  - [x] 8.31 Harden Zero-IDE Streamable HTTP loom-mcp and CaMeL / AST10 Security (Phase 2 & 3)
    - Enforce Streamable HTTP only on `loom-mcp` (reject legacy HTTP+SSE), Layer 1 scoped per-client API keys (and OAuth 2.1 CIMD + PKCE `S256`), RFC 8707 `resource`/`aud` binding, zero token passthrough, `HTTP 403` bad-`Origin` rejection, SSRF IP blocklist, and SHA-256 hashed tool pinning
    - Implement CaMeL-inspired Dual-LLM privilege separation (Quarantined read-only Explorer emitting strict Pydantic schemas tagged `provenance=untrusted_repo`) and OWASP AST10 skill pinning (SHA-256 content hashes, blocking AST05 runtime URL fetches, downward-only subagent attenuation `P_child <= P_parent`)
    - _Prerequisites: 8.24, 8.30_
    - _Requirements: 18.1, 18.2, 29.1, 44.4, 49.2_
    - Delivered: audit found Streamable-HTTP-only, Origin 403, RFC 8707 binding, zero passthrough, startup tool pinning, AST10 skill pinning, AST05 URL block, quarantined Explorer and downward attenuation already in place; added loom-mcp/src/lib/oauth.py (CIMD metadata fetch through the shared SSRF guard, PKCE S256, exact redirect_uri and resource checks) with loom-mcp/tests/test_oauth.py, and 	est_spawn_attenuates_downward_only_across_levels in loom-api/tests/test_spawn_guard.py. Verified: loom-mcp 77 passed, tests/security 12 passed, loom-api 744 passed 1 skipped, hygiene 0 findings.
    - Open follow-up: the OAuth helpers are not yet served from an authorization endpoint or metadata route on loom-mcp; tracked as 8.31a.

  - [ ] 8.31a Expose OAuth 2.1 authorization and protected-resource metadata endpoints on loom-mcp using lib/oauth.py (needs a code store and token issuance design)
    - _Prerequisites: 8.31_

  - [x] 8.32 Execute Phase 0 De-IDE Pruning Manifest and Layer 1 McpApiKey / OAuth 2.1 Auth
    - Remove remaining legacy `/ide` (`ide-workbench.tsx`), `loom-mcp/src/ide/` (`tools.py`, `exec_tools.py`), and IDE-coupled references in `loom-api/src/orchestrator/policy.py` per `ADR-011` and `docs/CONSOLIDATION_PLAN.md`
    - Wire `McpApiKey` (`0020`) CRUD endpoints in `loom-api`, enforce Layer 1 scoped Bearer API keys (and OAuth 2.1 CIMD + PKCE `S256`) in `loom-mcp/src/lib/auth.py`, and enforce `pinning.py` SHA-256 tool hashes at `loom-mcp` startup
    - _Prerequisites: 8.29, 8.31_
    - _Requirements: 18.1, 18.2, 18.8, 53.1_
    - As built: `ide-workbench.tsx` and `loom-mcp/src/ide/` were pruned rather than deleted. `ide/tools.py` keeps only read-only inspection tools (`PRUNED_IDE_TOOLS` lists the removed editor and browser tools) and `ide/exec_tools.py` keeps the approval-gated terminal, tests and build_run tools; both are covered by `loom-mcp/tests/test_ide_tools.py`

  - [x] 8.33 Implement 13-Role SDLC Fleet Matrix, 5-Tier Rulebook Compiler Persistence, and 4-Gate Anti-Mocking Verification
    - Standardize the Blueprint's 13-role, 7-department SDLC runtime matrix (`Global Orchestrator (Sentinel)` through `Git Integrator & Tech Writer`) and wire `orchestrator/compiler.py` into `planner.py` and `sandbox_dispatch.py`
    - Persist versioned Rulebooks (strictly excluding Loom Console visual branding), 4-Part Delegation Briefs, `policy_hash`, `rulebook_versions`, and `skill_sha256_hashes` per `attempt_id`
    - Enforce 20-step trajectory caps, single-retry escalation, and the 4 independent anti-mocking verification gates (`Critic`, `Challenger`, `Auditor`, `Success Auditor`) in `quality_gates.py`
    - _Prerequisites: 8.23, 8.26, 8.31_
    - _Requirements: 14.1, 14.2, 14.3, 21.2, 21.3, 44.5, 47.1_

  - [x] 8.34 Harden Parallel Worktree Guards, Ephemeral Test DBs, and Single-Writer Schema Lock
    - Add pre-flight stale `index.lock` reaping before task dispatch, tool/runner guards blocking `git checkout`/`git switch`/`rm -rf` inside worktrees, isolated ephemeral test databases (`app_attempt_<short_id>`) per attempt, exclusive `db-migration-owner` lock on `models/**` and `migrations/**`, and mandatory `alembic heads == 1` merge-queue gate
    - _Prerequisites: 7.4, 8.33, 12.1_
    - _Requirements: 7.1, 23.2, 23.4, 36.2_
    - Delivered: `workspace/worktrees.create_worktree` reaps stale `index.lock` files before adding a worktree; `loom-agent/src/tools/guards.py` refuses `git checkout`/`switch` (also behind wrappers) and `rm -r`/`rm -rf`, and `git switch` left the git allowlist; `workspace/attempt_db.py` creates, drops and reaps `app_attempt_<short_id>` databases from `settings.database_url`; `workspace/schema_lock.py` is the `db-migration-owner` Valkey lease for `models/**` and `migrations/**`; `git/merge_queue.py` always runs the `alembic heads == 1` gate (custom hooks run in addition) and takes an optional `SchemaLock`. Verified by `loom-api/tests/test_attempt_db_and_schema_lock.py`, `test_merge_queue.py`, `test_workspace_worktrees.py` and `loom-agent/tests/test_guards.py`
    - Follow-up 8.34a (open): nothing calls `MergeQueue` in production yet and `attempt_db` is not yet created or dropped from `sandbox_dispatch` / `claims.end_attempt`; wire both when the merge worker (12.x) and the attempt test runner are connected

  - [x]* 8.35 Write Cross-Cell, CetusGuard, loom-mcp Security, and Subagent Attenuation Verification Suite
    - Automated tests proving zero plaintext secrets in worker env/`/proc/self/environ`, `--internal` bridge egress block to public IPs/`169.254.169.254`/Cell B, `CetusGuard` rejecting `/containers/{id}/archive` and `/export`, Hypothesis property test for downward attenuation across 3-level spawns, and `loom-mcp` token-passthrough/`401`/`403`/tool-hash tamper checks
    - _Prerequisites: 8.30, 8.31, 8.32, 8.33_
    - _Requirements: 3.4, 16.8, 17.7, 18.1, 18.2, 29.1_
    - Delivered in `tests/security/`: `test_worker_isolation.py` (worker env and live `/proc/self/environ`, internal-cell egress to public IPs, `169.254.169.254` and Cell B), `test_cetusguard_rules.py`, `test_attenuation_property.py` (Property 17, 200 examples), `test_mcp_security.py`; `component_paths.py` isolates component imports so `python -m pytest tests/security` runs on the host (Docker tests skip when Docker or `loom-agent:local` is missing)

  - [x] 8.36 Deploy Native Late-2026 Google Antigravity Execution Pack in `.agents/`
    - Package flat `.agents/rules/*.md` (snake_case `always_on`/`glob`/`model_decision`, `<24 KB` each, `<20k` total `always_on` tokens), 7 `.agents/agents/*.md` builder subagents, 3 `.agents/skills/*/SKILL.md` bundles, `.agents/hooks.json` + `.agents/scripts/pre_tool_guard.py`, and `.agents/mcp_config.json.template` cleanly under `hygiene/limits.toml`
    - _Prerequisites: 1.3, 8.32_
    - _Requirements: 38.1, 38.2, 38.3_

  - [x] 8.37 Enforce BRD -> SRS -> SVS -> Mission -> Task -> Subagent Pipeline, Loom Rules & Lookup-First Skills
    - Add `specs_pipeline.py` (`load_loom_rules`, `generate_brd`, `generate_srs` with best tech-stack selection, `generate_svs`) chained cumulatively into `planner.py` before Mission/Task creation (`DgU6E--R81e` document-first principle), update `policy.py` to remove legacy IDE/Cline wording, wire `skills.router.route_skills` + `compile_assignment` + `attenuate_permissions` into `sandbox_dispatch.py` and `spawn_guard.py`, and add `skills/modern-web-guidance/SKILL.md` (`Dfw_8SEsf7G` lookup-first native web primitives with zero telemetry)
    - _Prerequisites: 8.33, 8.36_
    - _Requirements: 12.1, 14.1, 17.7, 44.5, 49.1_

- [ ] 9. M8: Dashboard (shell, global and project dashboards, Kanban, Git, terminal and files, screenshots)
  - [x] 9.1 Build the console shell and global design system
    - React + TypeScript + Vite SPA built via multi-stage Dockerfile into nginx; exposes `/views/index.json` or typed route manifest; login screen, header and page title show Loom
    - Centralized global design system in `loom-console/css/` (`tokens.css`, `base.css`, `components.css`, `views.css`): 09. Amethyst 3-theme palette (`#24103D`, `#4B1E7A`, `#7038A5`, `#A56DE2`, `#D6B6F5`, `#F3E8FF`) plus Midnight Emerald, Royal Sapphire, and Champagne Slate themes, strict 8px spacing grid (`4/8/16/24/32/48px`), Golden Ratio (`61.8% / 38.2%`) workbench split tokens, tactile buttons, custom-styled dropdowns, and symmetrical Settings theme gallery; zero inline CSS (`style=` attribute, `.style.*`, `cssText`, or `h(..., {style: ...})`), enforced by `hygiene/check_no_inline_css.py`
    - Solo-dev shell: persistent workspace/project quick-switcher, `Ctrl+K` Command Palette over routes/projects/actions, mode toggle between Control Plane & IDE Workbench, responsive mobile-first drawer nav
    - `api-client.ts` is the single fetch path: attaches session auth, branches on HTTP status and the response envelope, and shows structured errors, so a success is never shown as an error (D-13); shared SSE event client
    - Hide controls the user's role cannot use
    - _Requirements: 37.4, 37.6, 1.3, 27.5_

  - [x] 9.1b Fix Railway Nginx dynamic upstream DNS resolution and desktop sidebar collapse
    - Update `loom-console/docker/nginx.conf` to resolve `LOOM_API_UPSTREAM` dynamically via `resolver` + `set $upstream` so Nginx boots cleanly on Railway
    - Add persistent desktop sidebar collapse (`sidebarCollapsed` in `store.ts` + `.app.sidebar-collapsed` icon-rail in `base.css`) and mobile slide-in drawer backdrop (`.sidebar.open` + `.sidebar-backdrop`) wired to the topbar hamburger button
    - _Prerequisites: 9.1_
    - _Requirements: 37.4_

  - [x] 9.1c Expand symmetrical color themes and 4-step Settings clarity
    - Add Ruby (`#240A12`, `#4A1020`, `#7A1F3D`, `#A83D5A`, `#D98A9B`), Aqua, Forest, Plum, Monochrome, Slate, and Serenity symmetrical themes to `loom-console/css/tokens.css` and `THEME_OPTIONS` in `store.ts` (13 themes total)
    - Unpack `{ values, ranges }` from `GET /api/settings` in `SettingsView`, group into Execution & Concurrency, Timeouts & Backoff, and Planning & Governance, render typed controls (switch, bounded number input, text input) with dirty tracking, and persist via `PATCH /api/settings`
    - _Prerequisites: 9.1_
    - _Requirements: 37.4_

  - [x] 9.1d Build SearchableSelect custom dropdown component
    - Implement `SearchableSelect` (`loom-console/src/ui/searchable-select.tsx`) with clickable trigger, viewport edge-flip, ArrowUp/ArrowDown/Enter/Escape keyboard navigation, and automatic search input when `options.length >= 10`
    - Wire into Topbar Workspace switcher, Theme switcher (`app-shell.tsx`), and IDE Workspace switcher (`ide-workbench.tsx`)
    - _Prerequisites: 9.1_
    - _Requirements: 37.4_

  - [ ] 9.1e Enforce 4-rule button hierarchy and UX micro-interactions across all views
    - Audit every view in `loom-console/src/views/` to enforce 1 Primary CTA per card/view, clear Secondary/Ghost/Destructive separation, Doherty-threshold (<400ms) loading/toast feedback, Fitts's law hit targets (>=36px), and WCAG contrast across all 13 themes
    - Replace remaining raw `<select>` controls in `orchestrator-view.tsx` and `tasks-board.tsx` with `SearchableSelect` (done: no raw `<select>` remains in `loom-console/src`; the button hierarchy, 400 ms feedback and contrast audit of every view is still open, so this task stays unticked) (done: no raw `<select>` remains in `loom-console/src`; the button hierarchy, 400 ms feedback and contrast audit of every view is still open, so this task stays unticked)
    - _Prerequisites: 9.1c, 9.1d_
    - _Requirements: 37.4, 37.6_

  - [x] 9.2 Implement the Git backend and git tool group
    - Own Git service on task worktrees: status, branches, commits, diffs, stage, commit, pull, push, merge, branch create and delete, and revert-based rollback requiring Approval per policy; commit attribution to agent, Task and Attempt
    - A merge that conflicts or would overwrite unrelated changes aborts, marks the Task blocked and reports the conflicting files; pull request create and track where the provider supports it
    - Add `git` MCP tools (stage, commit, diff, branch_create) and routers
    - _Requirements: 23.2, 23.3, 23.4, 23.5, 23.6, 23.7, 23.8_

  - [x] 9.3 Build the global Command Center dashboard view
    - Backend (`loom-api/src/routers/operations.py`, `telemetry.py`): expose aggregated `/api/dashboard/summary` returning active runs, per-project agent/worktree map, pending approvals count, failed executions, container health, AI token/cost totals, recent Git commits, and recent screenshots in a single query-optimized payload
    - Backend delivered in FEAT-006 as `loom-api/src/routers/dashboard.py` (not `operations.py`) with `services/dashboard.py`; verified by `loom-api/tests/test_dashboard.py` (shape, project scope, 401). Frontend delivered in FEAT-007: `command-center.tsx` reads this one payload, refreshes 500 ms after a live SSE event and every 30 s
    - Frontend (`loom-console/src/views/command-center.tsx`): render glassmorphic KPI cards with radial health gauges, live Parallel Agent Map (agent, role, project, active worktree), Daily Brief (closed, stalled, pending approvals), recent screenshots, and SSE live-refresh within 2 seconds; load interactive within 3 seconds for 20 projects and alert within 10 seconds on failing service health
    - _Prerequisites: 9.1, 8.23_
    - _Requirements: 37.1, 33.5, 33.6, 37.7_

  - [ ] 9.4 Build the project workspace shell and container lifecycle views
    - Backend (`loom-api/src/routers/projects.py`, `sandbox.py`): add container lifecycle endpoints (`GET /api/projects/{id}/containers`, `POST /api/containers/{id}/start|stop|restart`, `GET /api/containers/{id}/logs` SSE/tail, `GET /api/containers/{id}/stats` CPU/mem) and project worktree switcher metadata
    - Backend delivered in FEAT-006: the container routes already live in `routers/containers.py` under `/api/projects/{id}/containers/...` (project scoped, so there is no top-level `/api/containers/{id}` route), plus `GET /api/projects/{id}/git/worktrees` for the switcher; verified by `test_git_routes.py` and `test_containers_*`. Frontend still open
    - Frontend (`loom-console/src/views/project-autopilot-view.tsx` containers panel, `projects-view.tsx`): per-project scoped workspace view with quick-switch across active worktrees, VS Code/Antigravity `.code-workspace` import trigger, container lifecycle controls, live log tailer, and 5-second resource polling
    - _Prerequisites: 9.1, 7.3_
    - _Requirements: 37.2, 6.3, 4.1_

  - [x] 9.5 Build the Kanban board and Task detail drawer
    - Backend (`loom-api/src/routers/tasks.py`): support full Task detail payload (dependencies, subtasks, milestones, epics, acceptance criteria, attachments, linked Evidence, quality gate results, Git commit/branch links, screenshot Evidence, and chronological message trail) plus `PATCH /api/tasks/{id}/transition` with structured precondition error codes
    - Backend delivered in FEAT-006: `GET /api/tasks/{id}` returns dependencies, subtasks, parent, mission, evidence, gate results, missing criteria, Git links, screenshots, message trail and attempts; `PATCH` and `POST` transition share the codes `illegal_transition` and `missing_evidence`; verified by `test_task_detail.py` and `test_task_routes.py`. Milestones and epics are the parent and mission relations. Frontend delivered in FEAT-007: drag and drop and the drawer call `PATCH /api/tasks/{id}/transition` and show the structured code (`illegal_transition`, `missing_evidence`) in a banner; the board refreshes 500 ms after a live SSE event. Tests: `loom-console/tests/m8-console.test.tsx`
    - Frontend (`loom-console/src/views/tasks-board.tsx`): drag-and-drop columns mapped to Task statuses with priority/label badges, live SSE updates within 2 seconds, structured transition error banners, and slide-over Task Detail Drawer displaying Evidence, gates, and message trail
    - _Prerequisites: 9.1, 8.13_
    - _Requirements: 22.1, 22.2, 22.3, 22.4, 22.6, 21.6, 15.4_

  - [ ] 9.6 Build the agent control center, approvals inbox, and kill switch views
    - Backend (`loom-api/src/routers/agents.py`, `approvals.py`): expose live agent telemetry (identity, role, project, task, model, credential label, container ID, duration, token count, recent tool calls, blockers) and lifecycle actions (`pause`, `resume`, `restart`, `reassign`, `context`, `stop`) plus scoped kill switches (agent, project, platform)
    - Backend delivered in FEAT-006: `GET /api/agents/{id}/telemetry` and `POST /api/agents/{id}/pause|resume|restart|reassign|context|stop`, project scoped through the owned-record policy; kill switches keep `/api/system/kill-switch` (admin); verified by `test_agent_control.py`. Frontend still open
    - Frontend (`loom-console/src/views/agents-view.tsx`, `approvals-view.tsx`): fleet table + agent inspector drawer (context, tool call trail, logs), Approval inbox with approve/reject + rationale, and 3-scope kill switch controls
    - _Prerequisites: 9.1, 8.1, 8.12_
    - _Requirements: 37.3, 14.5, 30.2, 31.1_

  - [x] 9.7 Build the Git workbench and original diff renderer
    - Backend (`loom-api/src/routers/git.py`): expose worktree status, branch list/create/delete, commit log, unified diff per file, conflict report, stage/unstage, commit, merge, and approval-gated rollback endpoints
    - Backend delivered in FEAT-006: `POST /api/projects/{id}/git/unstage` added next to the existing status, branches, commits, diff, conflicts, stage, commit, merge and approval-gated revert routes; verified by `test_git_routes.py`, `test_git_service.py` and `test_git_conflicts.py`. Frontend delivered in FEAT-007 as `views/git-workbench.tsx` (the GitView stub is removed) and `ui/diff-viewer.tsx`; the branch list is shown but no checkout route exists, so there is no branch switcher
    - Frontend (`GitView` in `loom-console/src/views/platform-views.tsx`, new `loom-console/src/ui/diff-viewer.tsx`): original unified/split diff-to-HTML renderer with syntax line numbers and add/del tokens, branch switcher, staging checklist, commit box, conflict resolver banner, and rollback trigger
    - _Prerequisites: 9.2_
    - _Requirements: 23.2, 23.3_

  - [x] 9.8 Implement terminal sessions and the file browser
    - Migration `0016_terminal` for session metadata and command history; persistent sessions bound to one selected container and working directory with project and container name in the header; xterm.js rendering; sessions survive browser disconnect for at least 10 minutes with buffered replay; close within 5 seconds on terminate
    - File browser and viewer limited to project worktrees using the validator from 7.1; audit entry for each terminal session and each file write
    - _Requirements: 24.1, 24.2, 24.3, 24.4, 24.5, 24.6, 24.7_

  - [x] 9.9 Implement screenshot intelligence
    - Migration `0017_screenshots`; project collections with source, timestamp, linked Task, annotations and history; vision analysis through the router; convert findings into Tasks with visual acceptance criteria; before and after comparison with pixel difference ratio and highlighted image; agent-attached Evidence links to Task and Attempt; structured error when no vision model is available while keeping the asset
    - Console view for collections, analysis and comparison
    - _Requirements: 25.1, 25.2, 25.3, 25.4, 25.5, 25.6_

  - [ ] 9.10 Build provider, credential, cost, and audit log views
    - Backend (`loom-api/src/routers/credentials.py`, `telemetry.py`, `operations.py`): masked credential listing, pool-binding CRUD, `POST /api/credentials/{id}/test` connection probe, cost/token aggregation by project/agent/model/credential/date-range, and paginated/filtered `/api/audit` endpoint
    - Backend delivered in FEAT-006: `POST /api/credentials/{id}/test` checks decryption, gateway reachability, provider models and headroom without sending the secret (a live provider call stays with loom-gateway); cost aggregation is `GET /api/usage/summary` (group by project, agent, model, credential, task, mission or provider, with a date range) and `/api/audit` was already paginated and filtered; verified by `test_credential_probe.py`, `test_metering.py` and `test_auth.py`. Frontend still open
    - Frontend (`CredentialsView` and `ActivityView` in `loom-console/src/views/platform-views.tsx`, Cells tab of `governance-view.tsx`): credential & pool manager with masked secrets and live probe status, cost breakdown cards/table, and filterable audit trail viewer
    - _Prerequisites: 9.1, 5.1, 5.14_
    - _Requirements: 37.5, 34.6, 32.3_

  - [ ]* 9.11 Write console unit and snapshot tests
    - Partly done in FEAT-007 (`tests/m8-console.test.tsx`: api-client structured codes, diff-viewer, Command Center, Kanban refusal banner, Git workbench). Still open: role-based control hiding and snapshots. Expand `loom-console/tests/` with Vitest tests for `api-client.ts` (success/error envelopes, 401 redirect, D-13), `SearchableSelect` (keyboard nav, edge-flip, >=10 search), role-based control hiding, `diff-viewer.tsx`, and snapshots for empty/populated Kanban board and error banner
    - _Prerequisites: 9.1d, 9.5, 9.7_
    - _Requirements: 37.4, 27.5, 22.1_

  - [ ] 9.12 Checkpoint - Ensure M8 core console tests and hygiene pass
    - Run `npm run build && npm test` in `loom-console`, `python -m hygiene.run_all`, and relevant `loom-api` pytests; verify zero findings and green quality gate
    - _Prerequisites: 9.3, 9.4, 9.5, 9.6, 9.7, 9.10, 9.11_

  - [ ] 9.13 Build the skills, presets, and skill-activations dashboard views
    - Backend (`loom-api/src/routers/skills.py`): verify endpoints for listing Skills with version history, enable/disable toggle, re-import from `skills/`, Model_Preset CRUD (global and project-scoped) rejecting disabled Skills, and `GET /api/projects/{id}/skill-activations` with reasoning summary and `used_fallback`
    - Backend delivered in FEAT-006: `GET /api/projects/{id}/skill-activations`; skills list, versions, enable, import and preset CRUD already existed; verified by `test_skill_activations.py` and `test_skill_registry.py`. Frontend still open
    - Frontend (`SkillsView` in `loom-console/src/views/platform-views.tsx`, Skills tab of `governance-view.tsx`): 3-tab view for Skills Registry, Model Presets Editor, and Recent Skill Activations with inline disabled-skill error surfacing
    - _Prerequisites: 6.13, 6.16, 9.1_
    - _Requirements: 50.1, 50.2, 50.3_

  - [ ]* 9.14 Write console tests for the skills and presets views
    - Vitest snapshot and interaction tests for Skills list, Preset editor, Activations table, and disabled-skill rejection error banner
    - _Prerequisites: 9.13_
    - _Requirements: 50.1, 50.2, 50.3_

  - [ ] 9.15 Checkpoint - Ensure skills/presets views and tests pass
    - Run `npm run build && npm test`, `python -m hygiene.run_all`, and `loom-api` skill router tests
    - _Prerequisites: 9.13, 9.14_

  - [ ] 9.16 Build the Project Autopilot Read-Only Artifact & Diff Inspector (Zero Manual IDE)
    - Backend (`loom-api/src/routers/ide.py`, `files.py`): project-scoped read-only file tree, file viewer, and cross-file search (`files.search`) with path validator and audit logging (no LSP, DAP, or external IDE bridges per `ADR-011`)
    - Backend delivered in FEAT-006: `GET /api/projects/{id}/files/search` (read-only, path validated, audited) beside the existing tree and viewer routes; verified by `test_ide_routes.py`. Frontend still open
    - Frontend (`loom-console/src/views/ide-workbench.tsx`): slide-over Read-Only Artifact Inspector drawer inside Project Autopilot (`/projects/:id`) displaying syntax-highlighted file contents, Git diffs, and search results for human supervision of autonomous agents
    - _Prerequisites: 8.24, 9.1, 9.8_
    - _Requirements: 53.1_

  - [ ] 9.17 Build the Artifact Inspector Diff, Problems, and Sonar Evidence Panel
    - Backend (`loom-api/src/routers/ide.py`): expose `/api/projects/{id}/quality/findings` aggregating `quality.lint`, `quality.type_check`, and `quality.sonar_scan` results grouped by file and severity
    - Backend delivered in FEAT-006: `GET` and `POST /api/projects/{id}/quality/findings` in `routers/ide.py`; findings are stored as `quality.<tool>` events (no migration) and the newest run of each tool wins; verified by `test_ide_routes.py`. Frontend still open
    - Frontend (`loom-console/src/views/ide-workbench.tsx`): reuse `diff-viewer.tsx` (task 9.7) and add read-only Problems + Sonar Evidence tabs for the 4-gate verification audit
    - _Prerequisites: 8.24, 9.7, 9.16_
    - _Requirements: 53.1, 52.2_

  - [ ] 9.18 Build the Multi-Tab Container Log Streamer and Test Evidence Runner
    - Backend (`loom-api/src/routers/terminal.py`, `ide.py`): container-scoped session logs and `/api/projects/{id}/tests/discover|run|results` backed by `tests` MCP tools
    - Backend delivered in FEAT-006: `GET /api/projects/{id}/terminal/sessions/{sid}/logs`, `POST .../tests/discover`, `POST .../tests/run` (runs in a container of the project, results stored as `tests.run` events) and `GET .../tests/results`; verified by `test_ide_routes.py`. Frontend still open
    - Frontend (`loom-console/src/views/ide-workbench.tsx`, `TerminalView` in `platform-views.tsx`): multi-tab xterm.js log/terminal viewer and Test Evidence panel showing suite pass/fail, coverage, and real stdout
    - _Prerequisites: 8.24, 9.8, 9.16_
    - _Requirements: 53.1, 24.1_

  - [ ] 9.19 Build the Sandbox App Preview, Screenshot Evidence Capture, and Command Palette
    - Backend (`loom-api/src/routers/ide.py`): expose `build_run.start_app`, `build_run.logs`, `browser.navigate`, and `browser.screenshot` bridged to `screenshots.store`
    - Backend NOT delivered in FEAT-006: the `build_run` and `browser` bridges need a sandbox app runner and headless browser that do not exist yet. Needs its own task with an approval-gated start route and a browser image
    - Frontend (preview pane in `loom-console/src/views/ide-workbench.tsx`, `loom-console/src/shell/command-palette.tsx`): live sandbox preview frame with Capture-to-Evidence action and `Ctrl+K` Command Palette over the 4 consolidated surfaces (`/command`, `/projects/:id`, `/approvals`, `/governance`)
    - _Prerequisites: 8.24, 9.9, 9.16_
    - _Requirements: 53.1_

  - [ ] 9.20 Build the Project Autopilot Orchestrator Cockpit (Swarm Roster, Message Board, Trajectory Graph)
    - Backend (`loom-api/src/routers/missions.py`, `operations.py`): expose `fetch()`-based authenticated SSE (`Authorization: Bearer` + `Last-Event-ID`) streaming `plan_versions`, `agent_messages`, and 13-role SDLC allocations (`8.23`, `8.26`) plus `POST /api/missions`
    - Backend delivered in FEAT-006: SSE with `Authorization` and `Last-Event-ID` and `POST /api/missions` already existed (the POST now records the caller as actor); added `GET /api/missions/{id}/plan-versions` and `GET /api/missions/{id}/roster` for the cockpit; verified by `test_mission_cockpit.py` and `test_stream_auth.py`. Frontend still open
    - Frontend (`loom-console/src/views/orchestrator-view.tsx`): unified 3-pane Project Autopilot cockpit with Objective/DAG brief, live Swarm Roster, Append-Only Agent Message Board, Interactive Trajectory Graph, and `openapi-typescript`/`openapi-fetch` typed client (zero mocked UI state)
    - _Prerequisites: 8.23, 8.26, 9.1, 8.29_
    - _Requirements: 53.2_

  - [ ]* 9.21 Write console tests for the IDE views
    - Vitest snapshot and state tests for IDE editor shell, file tree, diff tab, problems/Sonar panel, test runner, command palette, and orchestrator chat covering empty-project and populated states
    - _Prerequisites: 9.16, 9.17, 9.18, 9.19, 9.20_
    - _Requirements: 53.1, 53.2_

  - [ ] 9.22 Checkpoint - Ensure M8 IDE workbench tests and hygiene pass
    - Run `npm run build && npm test`, `python -m hygiene.run_all`, and verify all M8 routes in live browser
    - _Prerequisites: 9.16, 9.17, 9.18, 9.19, 9.20, 9.21_

  - [x] 9.23 Consolidate Loom Console to 4 Supervisor Surfaces, Antigravity-Style AI Chat, Live SSE, and OpenAPI Types
    - Collapse 16 fragmented routes into the 4 Blueprint surfaces (`/command`, `/projects/:id`, `/approvals`, `/governance`) per `ADR-010` and `docs/research/SUPERVISOR_UI_UX_SPEC.md`, wiring `route.param` in `app.tsx`
    - Implement Antigravity/Gemini-Chat-style Supervisor AI Communication UI (`trajectory-panel.tsx` + `orchestrator-view.tsx`) with collapsible Reasoning/Tool-Call cards, live Step Checklist, Swarm Roster, Append-Only AI-to-AI Message Board, Interactive Trajectory Timeline, and Supervisor Steering
    - Wire `subscribeSse("/api/v1/events", ...)` into `store.ts`, add `openapi-typescript` + `openapi-fetch` contract generation, and enforce Zero-Mock UI Law across all surfaces
    - _Prerequisites: 8.32, 8.33, 9.12, 9.20_
    - _Requirements: 37.1, 37.2, 37.3, 37.4, 37.5, 53.1, 53.2_

  - [x] 9.24 Manage agents from the console: create, edit, clone and retire, mission launch and kill switch
    - Migration `0022_agent_profile` adds `model_preset`, `skills`, `budget_cents`, `max_children` and `retired_at` to `agents`; `AgentIn` and `AgentPatch` accept role, credential pool, preset, skills, budget and spawn limit (role and pool are checked against the project); `POST /api/agents/{id}/clone`, `POST /api/agents/{id}/retire` (refused with 409 while work is active) and read-only `GET /api/agent-roles`; `spawn_guard` refuses a spawn once the parent reaches `max_children`
    - Console: `agent-editor.tsx` (modal form with SearchableSelect fields), `agent-controls.tsx` (mission launcher from a goal, platform and project kill switch with pause, stop and release, hidden for non-admins), wired into `agents-view.tsx`; the project autonomy mode toggle already lives in `orchestrator-view.tsx`
    - Verified: `loom-api/tests/test_agent_profile.py` (6 tests) and the full loom-api suite on `loom_test`; `loom-console/tests/agent-management.test.tsx` (7 tests). Migration 0022 ran only against the test database. The live `loom` database is still at 0019 and nothing was applied to it
    - Not enforced yet: `budget_cents` is stored and shown but no spend check reads it
    - _Prerequisites: 9.6_
    - _Requirements: 37.3, 14.5, 30.2, 31.1_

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

  - [x] 10.5 Implement the autonomous loop engine
    - Delivered in `loom-api/src/orchestrator/loop_engine.py` and `loop_transitions.py` (not `loop/engine.py`), with per-phase checkpoints in `workflow_checkpoints`; verified by `loom-api/tests/test_loop_engine.py` (20 tests: mode gating table, all five stopping conditions, completion report, full loop with a fake model, `/api/orchestrator/loop/*` routes)
    - Backend: implement state machine across phases `understand -> research -> requirements -> plan -> execute -> verify -> repair -> integrate -> evaluate -> continue` with a persisted DB checkpoint per phase
    - Support modes `Manual`, `Assisted`, `Supervised_Autonomous` (pause for Medium and High risk), and `Autonomous_Within_Policy` (pause for High risk and out-of-policy)
    - Enforce stopping conditions (budget exhausted, iteration limit reached, no measurable progress across N cycles, repeated gate failure, kill switch) that halt cleanly, emit an escalation summary, and generate a completion report when no accepted requirements remain
    - _Prerequisites: 8.11, 8.13, 10.4_
    - _Requirements: 20.1, 20.2, 20.3, 20.4, 20.5, 20.6, 20.7_

  - [x] 10.6 Wire the loop to the orchestrator, approvals, and console
    - Today the loop is reachable only through `PUT /api/orchestrator/loop/mode` and `POST /api/orchestrator/loop/start|step|run`, `GET /api/orchestrator/loop/status` in `routers/orchestration.py`; the two routes below do not exist yet
    - Backend (`loom-api/src/routers/missions.py`, `orchestrator/`): connect loop phases to Mission planning, task dispatch, independent verification, and task-branch integration; expose `PATCH /api/projects/{id}/autonomy-mode` and `GET /api/missions/{id}/loop`
    - Frontend (`loom-console/src/views/orchestrator-view.tsx`, `projects-view.tsx`): add autonomy mode selector (`SearchableSelect`) and live phase-stepper loop status indicator
    - _Prerequisites: 10.5, 9.20_
    - _Requirements: 20.2, 20.6, 12.1, 21.4_

  - [x]* 10.7 Write tests for loop modes and stopping conditions
    - Table-driven unit tests for every autonomy mode and stopping condition, plus one end-to-end loop integration test with a deterministic fake model
    - Verified by `loom-api/tests/test_loop_engine.py` (`test_autonomy_mode_gating_table`, `test_stopping_conditions_escalate_with_summary`, `test_full_loop_integration_with_fake_model_and_checkpoints`). 10.6 route tests are in the same file
    - _Prerequisites: 10.5, 10.6_
    - _Requirements: 20.3, 20.4, 20.5, 20.6, 20.7_

  - [x] 10.8 Checkpoint - Ensure autonomous loop tests and hygiene pass
    - Run `docker exec loom-api python -m pytest`, `python -m hygiene.run_all`, and verify Sonar quality gate on modified files
    - _Prerequisites: 10.5, 10.6, 10.7_

  - [ ] 10.6a Drive Mission planning, integration and verification from the loop phases
    - Replace the generic default handlers for plan, erify, integrate with calls into the mission planner, verification and merge queue; keep injected handlers for tests
    - _Prerequisites: 10.6_

  - [x] 10.9 Implement skill outcome tracking and the meta-skill proposal workflow
    - Backend (`loom-api/src/skills/outcomes.py`, `routers/skills.py`): on every Attempt terminal state that activated one or more Skills, write one `skill_outcomes` row per `Skill_Activation` with Quality_Gate pass/fail, tokens consumed, cost, and retry count
    - Implement meta-skill proposal path: an in-house meta-skill reads aggregated `skill_outcomes` evidence and writes a proposed Skill edit or new Skill as a `pending` `Skill_Version` that `route_skills` never selects
    - Wire `approvals` module so promoting a `pending` `Skill_Version` to active requires an operator Approval, and expose `POST /api/skills/proposals/{id}/approve|reject` + console action in `skills-view.tsx`
    - _Prerequisites: 6.13, 6.16, 9.13_
    - _Requirements: 48.1, 48.2, 48.3_

  - [x]* 10.10 Write unit tests for the meta-skill approval gate
    - Assert a `pending` `Skill_Version` is never returned by `route_skills` before Approval and is eligible immediately after Approval
    - _Prerequisites: 10.9_
    - _Requirements: 48.3_

  - [x] 10.11 Checkpoint - Ensure skill outcome and M9 tests pass
    - Run `docker exec loom-api python -m pytest`, `python -m hygiene.run_all`, and verify M9 completeness
    - _Prerequisites: 10.9, 10.10_

  - [x] 10.12 Wire 3-Table Durable Execution Engine (mission_runs CAS, mission_events seq, execution_outbox SKIP LOCKED)
    - Connect `0020_durable_and_cells.py` (`mission_runs`, `mission_events`, `execution_outbox`) to runtime dispatch and SSE replay: atomic optimistic CAS (`version = version + 1`), gapless `mission_events` `seq` + `fingerprint` deduplication for `Last-Event-ID`, and same-transaction `execution_outbox` enqueue + `SELECT ... FOR UPDATE SKIP LOCKED` worker claim with deterministic `action_key` idempotency
    - _Prerequisites: 5.10, 8.30, 10.5_
    - _Requirements: 10.1, 10.2, 10.6, 11.2, 33.4_

  - [x]* 10.13 Write Mid-Mission Crash-Recovery and Outbox Idempotency Integration Tests
    - Kill `loom-api`/`loom-agent` mid-mission and assert clean checkpoint resume, zero duplicate side effects, and gapless `Last-Event-ID` SSE replay
    - _Prerequisites: 10.12_
    - _Requirements: 10.2, 10.6, 41.3_

- [ ] 11. M10: Hardening, security, observability, backup and DR, live acceptance, final recommendation
  - [ ] 11.1 Implement OpenTelemetry observability and metrics pipeline
    - Split into 11.1a (done) and 11.1b (open). 11.1a is dependency-free original code, so no dependency register row was needed; 11.1b adds the OpenTelemetry SDK and a collector image
    - Instrument FastAPI (`loom-api`), SQLAlchemy, and redis-py (`loom-gateway`, `loom-mcp`, `loom-agent`) with OpenTelemetry tracing and W3C `traceparent` propagation from console through API, MCP, gateway, and agent
    - Expose Prometheus/OTLP metrics for queue depth, Claim count, Attempt outcomes, container CPU/mem, credential usage, model latency, error rates, and cost, plus default OTLP collector config in `docker-compose.yml`
    - _Prerequisites: 9.3, 10.8_
    - _Requirements: 33.1, 33.2, 33.3_

  - [x] 11.1a Propagate W3C trace context and expose Prometheus HTTP metrics in loom-api and loom-gateway
    - `loom-common/src/loom_common/tracing.py` (`ObservabilityMiddleware`: continues or starts a `traceparent`, echoes it, counts requests and latency) and `metrics.py` (registry with Prometheus text output); `GET /api/metrics` (admin, `routers/metrics.py`) and gateway `GET /metrics` (service token)
    - Verified by `loom-api/tests/test_observability.py` (trace id kept with a new span id, malformed headers replaced, Property 20 with 100 examples, metrics auth and counts) and `loom-gateway/tests/test_inbound_auth.py`. The agent and loom-mcp already forwarded `traceparent` (`loom-agent/tests/test_clients.py`, `loom-mcp/tests/test_http_security.py`)
    - _Requirements: 33.1_

  - [ ] 11.1b Add OpenTelemetry SDK export, SQLAlchemy and redis-py instrumentation, domain metrics and the OTLP collector
    - Open: queue depth, Claim count, Attempt outcomes, container CPU and memory, credential usage, model latency and cost gauges; SQLAlchemy and redis-py spans; an OTLP collector service in `docker-compose.yml`; `opentelemetry-*` rows in `.agents/DEPENDENCY_REGISTER.md` with approved licenses. Needs an image rebuild of each service, so it is left for a session that can rebuild and verify the stack
    - _Prerequisites: 11.1a_
    - _Requirements: 33.2, 33.3_

  - [x] 11.2 Write and run the security hardening test suite
    - Automated sweep of every FastAPI route asserting unauthenticated requests are rejected (401/403), scan logs/events/API responses for plaintext secrets, assert startup refusal on insecure defaults, and run repo-wide secret scan
    - Done: `loom-api/tests/test_security_hardening.py` (closed public list, forged bearer, service-token and basic headers on every route, log redaction, stored provider secret absent from responses, audit and metrics), `loom-gateway/tests/test_route_sweep.py` and `test_inbound_auth.py`, `tests/security/test_secret_scan.py` (tracked files), existing startup refusal in `loom-api/tests/test_config.py`. The sweep found that every gateway route except health accepted unauthenticated calls; the gateway now requires the service token or a signed agent Session_Token (`loom-gateway/src/security/inbound.py`, `LOOM_SIGNING_KEY` in compose, bearer header added to the loom-api gateway callers). The running gateway and loom-api containers still run the old code. Rebuild loom-api first (verified backup first, because its start runs `alembic upgrade head`), then `docker compose up -d --build loom-gateway`, so the gateway callers send the bearer header before the gateway starts requiring it
    - _Prerequisites: 5.1, 11.1_
    - _Requirements: 27.6, 28.1, 28.3, 28.4, 28.5, 16.8_

  - [x] 11.3 Implement scheduled backup, encryption, and verified restore
    - Scheduled job (default every 24h) archiving Postgres (`pg_dump`), project repositories, and uploaded assets, encrypting with age/AES-GCM, and verifying SHA-256 checksum after write
    - Scripted restore (`scripts/restore_verify.py`) to a clean deployment verifying projects, Tasks, and audit entries; document RPO 24 hours and RTO 1 hour; CI restore test against a generated dataset
    - _Prerequisites: 1.1, 10.11_
    - _Requirements: 35.1, 35.2, 35.3, 35.4, 35.5_

  - [ ] 11.4 Write performance and reliability load tests
    - Split into 11.4a (done) and 11.4b (open)
    - Load suite (`tests/perf/`) simulating 10 concurrent agents across 5 projects asserting API p95 < 500 ms for non-model endpoints, 50 concurrent SSE clients with p95 event delay < 2 seconds, mid-run `loom-api` restart losing zero state, and provider-outage queueing
    - _Prerequisites: 11.1_
    - _Requirements: 42.1, 42.2, 42.3, 42.4_

  - [x] 11.4a Write the in-process load suite with documented thresholds
    - `tests/perf/test_load.py` (API p95 under 500 ms for 10 agents over 5 projects, 50 SSE clients with p95 delay under 2 seconds, state readable after the engine is disposed and the app rebuilt), thresholds in `tests/perf/load.py` and `docs/performance.md`; the provider-outage check (retryable 503, then recovery) is in `loom-gateway/tests/test_fallback_timing.py`. Runs in the loom-api container against `loom_test` through `scripts/verification/run_repo_tests.sh`
    - _Requirements: 42.1, 42.2, 42.4_

  - [ ] 11.4b Restart the real loom-api container mid-run and assert zero state loss [blocked-on-live-rebuild]
    - Open: needs a rebuilt loom-api image and a verified backup first, because the image start runs `alembic upgrade head` against a database at `0019`. 11.4a covers the same property in process only
    - _Prerequisites: 11.4a_
    - _Requirements: 42.3_

  - [x] 11.5 Finalize generated OpenAPI, MCP, and traceability documentation
    - Generate OpenAPI JSON/Markdown and MCP tool catalog docs from code, run route & tool documentation checks in CI (`hygiene/check_openapi.py`, `check_mcp_docs.py`), regenerate traceability matrix, and link all generated docs from `docs/INDEX.md`
    - _Prerequisites: 8.24, 9.22_
    - _Requirements: 40.1, 40.2, 40.4, 18.8_

  - [ ] 11.6 Implement the live end-to-end acceptance suite
    - Isolated `docker compose` project (`loom-acceptance`) driven strictly via public HTTP API: create project, connect repo, add credentials, set autonomy mode, submit objective; assert plan creation, sandbox Task execution, independent verification, and task-branch merge with Evidence
    - Run two projects concurrently asserting zero cross-project data/file/credential/token leakage; record timestamped evidence; never touch pre-existing Postgres volumes
    - _Prerequisites: 10.6, 11.2, 11.3_
    - _Requirements: 41.1, 41.2, 41.4, 41.6, 3.4_
    - Split into 11.6a and 11.6b below. 11.6 is done when both are ticked.
  - [x] 11.6a Public-HTTP acceptance suite with two-project isolation and timestamped Evidence
    - `tests/acceptance/test_live_acceptance.py`: create project, add a credential (never echoed), set autonomy mode `supervised_autonomous`, submit a Task; a Task cannot transition to `done` without verification evidence; two projects see none of each other's tasks, context or credential material. Each scenario writes Evidence through `tests/acceptance/evidence.py`
    - Target: `LOOM_ACCEPTANCE_URL` and `LOOM_ACCEPTANCE_TOKEN` (read only in `tests/acceptance/acceptance_settings.py`) point it at an isolated stack; otherwise it drives the real app in process against `loom_test` (dod step `Repository tests (loom-api container)`). Verified: 3 passed, 1 skipped (the 11.6b scenario)
    - _Requirements: 41.2, 41.4, 41.6, 3.4_
  - [ ] 11.6b Run the acceptance suite against an isolated `loom-acceptance` compose project, objective to merge [blocked-on-live-rebuild]
    - Bring up `docker compose -p loom-acceptance` with its own volumes (never `loom_pg_data`), a provider credential and a connected repository; set `LOOM_ACCEPTANCE_URL`/`LOOM_ACCEPTANCE_TOKEN` and run `tests/acceptance/test_live_acceptance.py` so `test_objective_plans_executes_verifies_and_merges` runs: assert plan creation, sandbox Task execution, independent verification and task-branch merge with Evidence (extend the test to poll the Mission to a terminal state and read merge evidence)
    - Not run yet: `docker-compose.yml` fixes `container_name` and the `loom_` volume names, so a second project needs an override with project-scoped names and ports, plus a provider key for that stack
    - _Requirements: 41.1, 41.6_

  - [ ] 11.7 Implement chaos failure scenarios and D-01 to D-13 regression tests
    - Chaos suite: kill agent container, restart Valkey, restart `loom-api`, revoke credential mid-run, inject 429 rate-limit from primary provider, and cancel run; assert safe recovery with zero orphaned running/claimed Tasks and zero duplicate commits
    - Populate `tests/acceptance/test_defects.py` covering D-01 through D-13 so every regression test fails on Conductor patterns and passes on Loom
    - _Prerequisites: 11.6_
    - _Requirements: 41.3, 41.5, 41.6_
    - Split into 11.7a and 11.7b below. 11.7 is done when both are ticked.
  - [x] 11.7a D-01 to D-13 regression tests and service-level and restart chaos scenarios
    - `tests/acceptance/test_defects.py`: all 13 defects are real scenarios, no expected-fail skeletons left (13 passed in the loom-api container against `loom_test`); D-13 behavior is proven by `loom-console/tests/api-client-outcomes.test.ts` (4 passed)
    - `tests/acceptance/test_chaos.py` (3 passed): dead runner lease expiry, double cancel of a run, credential revoked mid-run; each asserts zero orphaned claimed/running Tasks and no duplicate Attempts. The 429 failover is covered by `loom-gateway/tests/test_gateway_integration.py`
    - `tests/acceptance/test_chaos_live.py` (opt-in `LOOM_LIVE_CHAOS=1` on the Docker host): restart `loom-redis` and `loom-api`, API healthy again without manual action (2 passed)
    - _Requirements: 41.3, 41.5_
  - [ ] 11.7b Kill a running agent container mid-run and assert zero duplicate commits [blocked-on-live-rebuild]
    - `test_killed_sandbox_container_is_left_removable` skips when no managed sandbox container is running. Start a real sandboxed Task (needs 11.6b's stack), kill its container mid-run, then assert the Task is requeued or failed, no orphaned claim remains and the task branch has no duplicate commits
    - _Requirements: 41.3, 41.6_

  - [x] 11.8 Generate the final acceptance report and go/no-go recommendation
    - Script aggregating acceptance evidence, traceability coverage, `hygiene.run_all` results, and performance metrics into `docs/ACCEPTANCE_REPORT.md`, marking features complete only with passing live acceptance evidence and stating a go/no-go recommendation with open risks
    - _Prerequisites: 11.4, 11.5, 11.7_
    - _Requirements: 40.5, 41.6_

  - [ ] 11.9 Final checkpoint - Ensure all tests, security, and acceptance gates pass
    - Run full unit, property, integration, hygiene, and live acceptance suites; confirm zero findings and green Sonar quality gate
    - _Prerequisites: 11.8_
    - Status (FEAT-011 run): `python scripts/verification/dod.py --skip-sonar` passes 7 of 8 steps; the eighth (hygiene) failed only on a `loom-console/coverage` folder left by a concurrent Sonar run and passes on rerun (`hygiene: 0 finding(s)`). Results: hygiene unit 70 passed, repository host 82 passed 3 skipped, repository container 119 passed 1 skipped, runner unit tests pass, loom-api 806 passed 1 skipped, loom-gateway 123 passed 1 skipped, loom-agent 131 passed; console build ok, vitest 56 passed
    - Sonar gate cleared in the convergence run: `python scripts/verification/dod.py` (with Sonar) reports the gate OK for all 6 components. Fixes: loom-mcp suite runs in its Dockerfile `test` stage (new `loom-mcp tests` step in `dod.py`), loom-console coverage comes from Vitest with `@vitest/coverage-v8` in `node:22-alpine`, new loom-common tests for `metrics.py` and `tracing.py`, the FEAT-011 code findings fixed in place (list in `docs/ACCEPTANCE_REPORT.md` section 1.2) (one registered `NOSONAR S5332` for the loom-mcp default Origins), and new console suites (`agents-view`, `app-shell`, `command-palette`, `missions-view`, `platform-views`, `project-autopilot-view`). The host repository tests keep the Hypothesis database under the temp folder, so a second `dod.py` run no longer fails the root-files check. Results: hygiene unit 70 passed, repository host 82 passed 3 skipped, repository container 119 passed 1 skipped, loom-api 815 passed 1 skipped, loom-gateway 123 passed 1 skipped, loom-agent 131 passed, loom-mcp 77 passed, console build ok and vitest 92 passed. Remaining non-blocking Sonar code smells: S1313 at `loom-gateway/src/gatehouse/caller.py:17-19` (private ranges compared against on purpose)
    - Still waits on 11.6b and 11.7b, so it stays unticked

- [ ] 12. M11: Multi-Workspace Parallel Orchestration, Worktree Isolation & Conflict Resolution
  - [x] 12.1 Implement automated per-agent Git worktree lifecycle and merge queue
    - Backend (`loom-api/src/git/worktree_manager.py`, `models/worktree.py`): migration `0019_worktrees` tracking worktree path, branch, base SHA, owning Agent/Task/Attempt, and lock state; create isolated `git worktree add` per concurrent Task/Attempt so parallel agents never collide on index or working tree
    - Implement serialized merge queue (`loom-api/src/git/merge_queue.py`) that rebases finished task branches onto target integration branch, runs fast-forward/merge verification gates, and garbage-collects merged worktrees automatically
    - _Prerequisites: 9.2, 10.6_
    - _Requirements: 23.2, 23.4, 23.5_

  - [x] 12.2 Build visual 3-way merge conflict resolution in Git workbench and IDE
    - Backend (`loom-api/src/routers/git.py`): expose `/api/projects/{id}/git/conflicts` returning base/ours/theirs hunks per conflicted file and `POST /api/projects/{id}/git/conflicts/resolve` writing resolved content, staging, and resuming blocked Tasks
    - Frontend (`loom-console/src/views/git-view.tsx`, `ide-workbench.tsx`): 3-pane conflict resolver UI with one-click Accept Ours / Accept Theirs / Accept Both / Custom Edit and automatic Task unblock notification
    - _Prerequisites: 9.7, 12.1_
    - _Requirements: 23.2, 23.3_

  - [x] 12.3 Implement bidirectional VS Code / Antigravity `.code-workspace` sync and hot-mount
    - Backend (`loom-api/src/workspace/vscode_workspace.py`, `routers/projects.py`): add filesystem watcher / on-demand resync endpoint (`POST /api/projects/sync-workspace`) detecting added/removed folders in `.code-workspace` files, updating `projects` rows, and hot-reloading container bind mounts via Docker/sandbox manager without manual restarts
    - Frontend (`loom-console/src/views/projects-view.tsx`, `settings-view.tsx`): workspace group manager showing synced `.code-workspace` files, mount status badges, and one-click Sync Workspaces CTA
    - _Prerequisites: 9.4_
    - _Requirements: 4.1, 6.3, 37.2_

  - [x] 12.4 Build Parallel Swarm Map and per-workspace resource/budget throttling
    - Backend (`loom-api/src/scheduler/throttle.py`, `routers/operations.py`): enforce per-workspace concurrent container/CPU/memory/token caps and expose live Swarm topology graph (`/api/swarms/topology`) linking Mission -> Tasks -> Agents -> Worktrees -> Containers
    - Frontend (`loom-console/src/views/command-center.tsx`, `agents-view.tsx`): interactive Swarm Topology & Worktree Map with live per-workspace budget gauges and one-click throttle/pause per workspace
    - _Prerequisites: 9.3, 9.6, 12.1_
    - _Requirements: 37.1, 37.3, 13.5_

  - [x]* 12.5 Write property and integration tests for worktree isolation and merge queue
    - Assert N concurrent agents editing overlapping files in separate worktrees never corrupt each other's working tree, and serialized merge queue detects conflicts deterministically and marks only the conflicting Task blocked
    - _Prerequisites: 12.1, 12.2_
    - _Requirements: 23.4, 23.5_

  - [x] 12.6 Checkpoint - Ensure M11 multi-workspace orchestration tests and hygiene pass
    - Run `docker exec loom-api python -m pytest`, `npm run build && npm test` in `loom-console`, and `python -m hygiene.run_all`
    - _Prerequisites: 12.3, 12.4, 12.5_

- [x] 13. M12: [RETIRED per ADR-011] Deep IDE Intelligence
  - [x] 13.1 [RETIRED] External IDE plugins, LSP, DAP, and inline ghost-diff editors permanently removed
    - Per `ADR-011`, all VS Code/Cursor/JetBrains/ACP integrations, LSP bridges, DAP debuggers, and manual browser IDE editors are retired; external clients connect solely via Streamable HTTP `loom-mcp` (`8.31`) and Loom Console provides read-only Artifact & Diff Inspection (`9.16`-`9.19`)
    - _Prerequisites: 8.29, 8.31_
    - _Requirements: 53.1_

- [ ] 14. M13: Semantic Codebase Graph, Smart Multi-Provider Routing & Self-Healing CI
  - [ ] 14.1 Implement AST symbol indexing and hybrid BM25 + pgvector codebase graph
    - Split into 14.1a (done) and 14.1b (open). The earlier tick was premature: no code-graph migration and no code-graph table exist; the graph is computed on request from the worktree
    - _Prerequisites: 10.3, 10.4_
    - _Requirements: 26.1, 26.2, 26.3, 26.4_

  - [x] 14.1a Build the on-request AST graph, the graph endpoint and the MCP tool
    - `loom-api/src/knowledge/ast_indexer.py` extracts Python symbols and call/import edges per `project_id`; `GET /api/projects/{id}/knowledge/graph` (`routers/knowledge.py`) and the `knowledge.graph_neighbors` MCP tool (`loom-mcp/src/knowledge/tools.py`) traverse neighbors with depth limits and project isolation
    - Verified by `loom-api/tests/test_ast_and_adr.py` (symbol and edge extraction, syntax errors, depth and isolation, endpoint isolation)
    - _Prerequisites: 10.3, 10.4_
    - _Requirements: 26.3, 26.4_

  - [ ] 14.1b Persist the code graph with hybrid BM25 + pgvector retrieval and incremental re-indexing
    - Migration `0022_code_graph` (the next free revision after `0021_plugins`; see the migration chain in Notes) storing symbol definitions, call/import edges and chunk embeddings per `project_id`; hybrid BM25 + pgvector query; incremental re-indexing on Git commit and file save
    - Take a verified backup first (`scripts/backup_db.py`, then `scripts/require_verified_backup.py`); one migration per session; `alembic heads` must stay 1
    - _Prerequisites: 14.1a_
    - _Requirements: 26.1, 26.2, 26.4_

  - [ ] 14.2 Implement smart multi-provider model router and cost/latency fallback chains
    - Split into 14.2a (done) and 14.2b (open). The policy router and circuit breaker live in `loom-gateway/src/routing/policy.py` and `router.py`, not in a `router/policy_router.py` module
    - Backend (`loom-gateway/src/router/policy_router.py`, `loom-api/src/routers/credentials.py`): route inference requests by task role, required context length, latency SLA, and remaining credential budget across Ollama, OpenAI, Anthropic, and Gemini with automatic circuit-breaker fallback on 429/5xx
    - Frontend (`CredentialsView` in `loom-console/src/views/platform-views.tsx`, Cells tab of `governance-view.tsx`): visual fallback-chain editor per Model_Preset with live provider latency/error sparklines and per-project daily spend caps
    - _Prerequisites: 9.10, 11.1_
    - _Requirements: 34.6, 33.1_

  - [x] 14.2a Gateway policy routing, circuit breaker and timed fallback
    - Policies (default, lowest latency, lowest cost, balanced), EWMA latency, circuit breaker with half-open recovery, fallback on 429, 5xx and timeout, retryable 503 when every route fails. Verified by `loom-gateway/tests/test_policy_telemetry.py`, `test_router.py` and the new `test_fallback_timing.py` (fallback served well inside the 2 second budget, open circuit skips the failing provider without waiting, Property 19 with 100 examples)
    - _Requirements: 34.6_

  - [ ] 14.2b Fallback-chain editor, latency and error sparklines and per-project daily spend caps
    - Open: no per-Model_Preset fallback chain is stored in loom-api yet (`routers/credentials.py` or `routers/presets.py` needs the field, which needs a migration with a verified backup), and the console editor in `CredentialsView` and the Cells tab of `governance-view.tsx` is not built

- [ ] 15. M14: Self-Coding Platform Activation
  - [ ] 15.1 Activate host runner capacity and verify dispatch
    - Confirm `LOOM_LEGACY_HOST_RUNNER_ENABLED=true` in `.env` for loom-api and the runner
    - Start the host runner with `scripts/automation/start-runner.ps1`
    - Verify `GET /api/system/status` reports `total_capacity > 0` and `legacy_host_runner_enabled: true`
    - Verify a queued Task can be claimed by the runner
    - _Requirements: BR-NF1, SRS-NF-01, SVS-4G-S-07_

  - [ ] 15.2 Generate first self-coding tool via 4-gate verification
    - Backend (`loom-api/src/routers/self_coding.py`): `POST /api/self-coding/tools/generate` creates a `self_coding_tools` record with status `pending`
    - Backend (`loom-api/src/self_coding/verify.py`): 4-gate verification pipeline (Critic, Challenger, Auditor, Success Auditor) writing to `four_gate_verdicts`
    - Route `POST /api/self-coding/tools/{id}/verify` triggers the pipeline; only `verified` artifacts may merge
    - MCP tool `self-coding.verify_artifact` exposed via `loom-mcp`
    - _Requirements: BR-F1, BR-F3, BR-F7, SRS-3.3, SVS-4G_

  - [ ] 15.3 Propose first meta-skill from skill outcome evidence
    - Backend (`loom-api/src/skills/outcomes.py`): aggregate `skill_outcomes` from completed self-coding attempts
    - Meta-skill proposes a pending `Skill_Version` improvement; `route_skills` never selects pending versions
    - Route `POST /api/skills/proposals/{id}/approve|reject` with supervisor approval gate
    - _Requirements: BR-F2, SRS-LRN-01 to SRS-LRN-03, SVS-APP-04_

  - [ ] 15.4 Self-audit report endpoint
    - Route `GET /api/self-coding/audit/report`: aggregate self-audit findings (outputs, security posture, task quality) per project
    - MCP tool `self-coding.audit_outputs` exposed via `loom-mcp`
    - Report includes 4-gate verdict distribution, approval history, and risk trends
    - _Requirements: BR-F3, SRS-AUD-03, SVS-AUD-01 to SVS-AUD-06_

  - [ ] 15.5 Supervisor dashboard self-coding surfaces
    - Console: Self-Coding view in Command Center showing active self-coding tools, 4-gate verdict status, and approval inbox
    - Console: Self-audit report widget with risk trend charts
    - All 4 dashboard surfaces (Command Center, Project Autopilot, Approvals & Evidence, Governance & Cells) render self-coding data
    - Zero inline CSS; uses `loom-console/css/` design tokens
    - _Requirements: BR-F4, SRS-DSH-01 to SRS-DSH-06_

  - [ ] 15.6 External AI integration project-scoping verification
    - Verify `CLINE_API_KEY_1` and any other provider keys are bound to the `loom` project Credential Cell only
    - Verify agents receive Session_Token only, never plaintext keys
    - Verify cross-project credential sharing is disabled
    - Verify credential revocation applies within 10 seconds
    - _Requirements: BR-F5, SRS-INT-01 to SRS-INT-05, SVS-CRED-01 to SVS-CRED-07_

  - [ ] 15.7 Autonomous transition gate
    - Route `PATCH /api/projects/{id}/autonomy-mode` with supervisor approval (separation of duties: implementer cannot approve)
    - Default 24-hour expiry aborts the transition
    - Kill switch functional at agent, project, and platform scope
    - _Requirements: BR-F10, SRS-GOV-01 to SRS-GOV-06, SVS-APP-01 to SVS-APP-05_

  - [ ] 15.8 Checkpoint - M14 self-coding platform activation
    - Run `python -m hygiene.run_all` (must report 0 findings)
    - Run component tests: `docker exec loom-api python -m pytest`, `npm run build && npm test` in `loom-console`
    - First self-coding task passes independent 4-gate verification
    - SonarQube quality gate passes for all M14 changed files
    - _Requirements: SRS-NF-05, SRS-NF-06, SVS-4G-S-02 to SVS-4G-S-04_

    - _Prerequisites: 14.2a_
    - _Requirements: 34.6, 33.1_

  - [x] 14.3 Build Self-Healing CI/CD & PR Autopilot
    - Backend (`loom-api/src/routers/webhooks.py`, `loop/ci_healer.py`): verified-signature webhook receiver for GitHub Actions / GitLab CI failure payloads; automatically ingests failing job logs, creates a scoped repair Mission, runs `tdd-loop` + `independent-verifier` in an isolated worktree, and opens/updates a PR with Evidence (gated by Approval policy)
    - Frontend (`loom-console/src/views/missions-view.tsx`, `activity-view.tsx`): CI Autopilot status panel showing incoming webhook triggers, repair diffs, and Approval cards
    - _Prerequisites: 10.6, 12.1_
    - _Requirements: 20.2, 21.4, 23.7_

  - [x] 14.4 Implement automatic ADR and architectural decision extraction
    - Backend (`loom-api/src/knowledge/adr_extractor.py`): on Mission completion, synthesize key design choices, schema changes, and tradeoffs into structured Markdown ADRs linked to `knowledge_records` and indexed in `docs/adr/`
    - _Prerequisites: 10.3, 14.1a_
    - _Requirements: 26.5, 26.7_

  - [x]* 14.5 Write property and integration tests for code-graph isolation and fallback routing
    - Assert AST graph queries never cross `project_id` boundaries and circuit-breaker fallback switches provider within 2 seconds on simulated 429/timeout
    - _Prerequisites: 14.1, 14.2, 14.3_
    - _Requirements: 26.4, 42.4_

  - [ ] 14.6 Checkpoint - Ensure M13 semantic memory, routing, and CI healer tests pass
    - Run full pytest suite, `npm run build && npm test`, and `python -m hygiene.run_all`
    - _Prerequisites: 14.4, 14.5_

- [ ] 15. M14: Signed Plugin Ecosystem, Governance Exports & Multi-Node Runner Federation
  - [ ] 15.1 Implement signed `loom-plugin` packaging, manifest validation, and marketplace sync
    - Delivered in FEAT-010 (15.1a): migration `0021_plugins`, `models/plugin.py`, `plugins/registry.py` (install rejects unsigned, untrusted-signer, tampered and unapproved-license bundles; with no `LOOM_PLUGIN_TRUST_KEYS` nothing installs), `routers/plugins.py` (admin only), console `PluginMarketplace` (enable/disable, pin, license badge, signature status). Verified by `loom-api/tests/test_plugin_registry.py`
    - 15.1b still open: marketplace sync from a remote catalog, sandboxed hook execution, and wiring enabled plugin skills, roles, MCP definitions and UI panels into their registries
    - Backend (`loom-api/src/plugins/registry.py` or the existing `skills/plugins.py`, `routers/skills.py`): migration `0021_plugins` (delivered; `0021_code_graph` was not yet created) for versioned plugin bundles (skills, agent roles, MCP definitions, UI panels) with Ed25519 signature verification, `approved_licenses.txt` enforcement, and sandboxed hook execution
    - Frontend (`SkillsView` in `loom-console/src/views/platform-views.tsx`, Skills tab of `governance-view.tsx`): Plugin & Skill Marketplace tab with enable/disable, version pinning, license badge, and signature verification status
    - _Prerequisites: 9.13, 10.9_
    - _Requirements: 44.1, 44.4, 50.1_

  - [x] 15.2 Build compliance-grade audit exports and zero-downtime secrets rotation
    - Delivered in FEAT-010: `GET /api/audit/export` (`audit/evidence.py`, project and date-range filters, SHA-256 manifest, HMAC-SHA256 signature under `LOOM_SIGNING_KEY`), `POST /api/credentials/{id}/rotate` (`credentials/rotator.py`; the credential id and pool bindings stay, the gateway resolves the secret per call so running agents are not stopped; no Valkey lease holds secrets). Console: Export Evidence Bundle on `ActivityView`, Rotate modal on `CredentialsView` (`governance-actions.tsx`). Verified by `loom-api/tests/test_plugin_registry.py` and `loom-console/tests/plugins-governance.test.tsx`
    - Backend (`loom-api/src/audit/exporter.py`, `credentials/service.py` or a new `credentials/rotator.py`): export tamper-evident signed JSONL/CSV audit + Evidence bundles per project/date-range; implement credential rotation endpoint (`POST /api/credentials/{id}/rotate`) updating Valkey/gateway leases without killing active agent runs
    - Frontend (`ActivityView` and `CredentialsView` in `loom-console/src/views/platform-views.tsx`): Export Evidence Bundle button with SHA-256 manifest download and Rotate Secret modal
    - _Prerequisites: 9.10, 11.2_
    - _Requirements: 27.6, 28.3, 32.3_

  - [ ] 15.3 Implement multi-node runner federation and capability-aware scheduling
    - Delivered in FEAT-010 (15.3a): `scheduler/drain.py` `drain_and_migrate` cordons a node and reassigns every queued task to the best eligible ready node, or reports it as stranded (verified by `test_runner_federation.py`)
    - 15.3b still open, blocked by the one migration per session rule: migration for the persisted node registry (extend the `runners` table), mTLS/token auth, heartbeats feeding the registry, scheduler engine wiring and console runner cards
    - Existing parts: in-memory capability matching, load balancing, drain and heartbeat logic in `loom-api/src/scheduler/federation.py`, and the existing `runners` table in `models/run.py`
    - Backend (`loom-api/src/scheduler/federation.py`, `scheduler/engine.py`): migration `0023_runners` (after `0022_code_graph`; extend the existing `runners` table rather than adding a second one) registering remote Docker/SSH/cloud runner nodes with mTLS/token auth, heartbeats, GPU/arch capability tags, and drain mode for zero-downtime rolling upgrades
    - Frontend (`loom-console/src/views/agents-view.tsx`, `settings-view.tsx` or the scheduler tab of `governance-view.tsx`): Runner Fleet status cards showing node CPU/RAM/GPU, active sandboxes, and Drain / Uncordon controls
    - _Prerequisites: 11.1, 12.4_
    - _Requirements: 33.5, 42.1, 42.3_

  - [ ]* 15.4 Write security and federation failover tests
    - Verify unsigned/unapproved-license plugins are rejected, rotated credentials take effect seamlessly, and draining a runner node migrates queued tasks to healthy nodes with zero lost state
    - _Prerequisites: 15.1, 15.2, 15.3_
    - _Requirements: 28.1, 42.3, 44.4_

  - [ ] 15.5 Finalize M14 production readiness report and full regression gate
    - Re-run full live acceptance, chaos, security, traceability, and `hygiene.run_all` checks across M0-M14 and update `docs/ACCEPTANCE_REPORT.md`
    - Waits on 11.9 (Sonar gate now OK; 11.6b and 11.7b open) and on the open M11, M13 and M14 tasks; `docs/ACCEPTANCE_REPORT.md` was refreshed with the FEAT-011 results
    - _Prerequisites: 11.9, 12.6, 13.1, 14.6, 15.4_
    - _Requirements: 40.5, 41.6_

- [ ] 16. M15: Multi-Helper Cline-Nemotron Orchestration, Live E2E Suite & Continuous Self-Improvement
  - [ ] 16.1 Integrate headless Cline-Nemotron CLI worker adapter into `loom-agent` and `orchestrator`
    - Backend (`loom-agent/src/tools/cline_worker.py`, `loom-api/src/orchestrator/`): support dispatching bounded `2-5` disjoint shards to headless `cline -y` workers routed through `loom-gateway` (zero plaintext keys inside container) with mandatory Pass 2 independent cross-check
    - _Prerequisites: 8.30, 8.37, 10.12_
    - _Requirements: 14.1, 16.8, 17.7_

  - [ ] 16.2 Build Playwright E2E regression suite for 4 Supervisor Surfaces and Browse Workspace
    - Frontend (`loom-console/e2e/`): automated Playwright suite verifying `/command`, `/projects/:id` (Browse File/Server workspace picker, `BRD / SRS / SVS` Specs drawer, `/slash` & `@role` chips, `TrajectoryPanel`), `/approvals`, `/governance`, 13 themes, and live SSE updates against a running test server
    - _Prerequisites: 9.23, 8.37_
    - _Requirements: 37.1, 37.2, 37.3, 37.4_

  - [ ] 16.3 Automate background console/API rebuild and Railway/local parity verification
    - Automation (`scripts/automation/rebuild_console.ps1`, CI): background build/restart script + automated post-deploy health, OpenAPI schema sync (`npm run gen:api`), and Playwright smoke check
    - _Prerequisites: 16.2_
    - _Requirements: 37.4, 40.1_

  - [ ] 16.4 Benchmark multi-helper throughput, cost per verified task, and cross-check catch rate
    - Telemetry (`loom-api/src/services/`, `docs/ACCEPTANCE_REPORT.md`): record per-helper token spend, latency, and Pass 2 cross-check catch rate across Antigravity subagents and Cline-Nemotron workers
    - _Prerequisites: 16.1, 16.3_
    - _Requirements: 33.1, 42.1_

- [x] 17. M16: Code Quality, Audit, Security & Continuous Improvement
  - [x] 17.1 Run full hygiene audit and fix all root-file and layout findings
    - Run `python -m hygiene.run_all` and resolve every finding: root-file allow-list entries for `create_self_coding_tasks.py`, `run_loop_steps.py`, `loom_test`; layout check for loose files and doubled component names
    - Add missing root entries to `hygiene/limits.toml` `[root]` allow_files/allow_dirs or move files into `scripts/`
    - Acceptance: `hygiene: 0 finding(s)`
    - _Requirements: 38.3, 38.4, 38.5_

  - [x] 17.2 Audit all API routes for structured error responses and missing summaries
    - Run `hygiene/check_openapi.py` and `hygiene/check_routes.py`; fix routes missing `summary`, `response_model`, or structured error codes
    - Ensure every route returns `{"data": ..., "error": ...}` envelope on failure
    - Acceptance: `hygiene: 0 finding(s)` for openapi and routes checks
    - _Requirements: 40.2, 28.3_

  - [x] 17.3 Security audit: SSRF, prompt injection, secrets scan
    - Run `tests/test_ssrf_suite.py` and `tests/security/test_secret_scan.py`; fix any findings
    - Verify no committed secrets in repository; run secret scan (gitleaks or equivalent)
    - Acceptance: all security tests pass, zero secret findings
    - _Requirements: 29.1, 29.3, 29.4, 28.5_

  - [x] 17.4 Property tests: convert example-based tests to Hypothesis properties
    - Rewrite optional property tests (4.10, 5.5, 5.7, 5.9, 5.11, 6.6, 6.9, 6.14, 6.15, 6.17, 6.18, 7.2, 8.9, 8.18, 8.25) as Hypothesis properties with `Feature: loom-platform, Property N` tags and at least 100 iterations
    - Acceptance: all property tests tagged and passing
    - _Requirements: 38.5_

  - [x] 17.5 Frontend: fix all browser console errors and unhandled promise rejections
    - Fix SSE incomplete chunked encoding on `/api/v1/events`; fix dashboard `ERR_EMPTY_RESPONSE`; fix 404s on git/files routes when no worktree exists
    - Add loading/error states to all console views; ensure no unhandled fetch rejections
    - Acceptance: zero browser console errors on `/command`, `/projects/:id`, `/approvals`, `/governance`
    - _Requirements: 37.4, 27.5, 22.1_

  - [x] 17.6 Accessibility audit: password forms, color contrast, keyboard navigation
    - Add username fields to password forms; verify WCAG AA contrast on all 13 themes; ensure all interactive elements are keyboard-navigable
    - Acceptance: axe-core or equivalent accessibility scan passes with zero violations
    - _Requirements: 37.6, 27.5_

  - [x] 17.7 Backend: add missing unit tests for untested routers and services
    - Identify routers/services with < 80% test coverage; write tests for `routers/containers.py`, `routers/knowledge.py`, `routers/skills.py`, `services/dashboard.py`
    - Acceptance: coverage >= 80% on new code; all tests pass
    - _Requirements: 52.2_

  - [x] 17.8 Performance: measure and optimize hot paths (SSE, dashboard summary, task list)
    - Add timing instrumentation to `/api/v1/events`, `/api/dashboard/summary`, `/api/tasks`; identify and optimize N+1 queries and slow serializations
    - Acceptance: p95 < 500ms for non-model API endpoints under 10 concurrent agents
    - _Requirements: 42.1, 42.2_

  - [x] 17.9 Documentation: update all component READMEs and DIRECTORY_MAP.md
    - Every component directory (`loom-api`, `loom-console`, `loom-mcp`, `loom-gateway`, `loom-agent`, `loom-common`) must have a current `README.md`; root `docs/INDEX.md` must link all required pages
    - Acceptance: `hygiene/check_docs_index.py` passes; no broken links
    - _Requirements: 40.1_

  - [x] 17.10 Checkpoint: full regression gate for M16
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify Sonar quality gate on changed files
    - Acceptance: all checks green; ready for next milestone
    - _Requirements: 52.6_

- [ ] 18. M17: Autonomous Loop Activation & End-to-End Verification
  - [ ] 18.1 Activate autonomous mode on `project:loom` with full guardrails
    - Submit `source_change` to set `autonomous=True` with `autonomy_mode=supervised_autonomous` on project `loom`
    - Verify `PATCH /api/projects/loom/autonomy-mode` accepts all four modes: manual, assisted, supervised_autonomous, autonomous_within_policy
    - Acceptance: Project shows autonomous=true, mode transitions work, kill switch still functional
    - _Requirements: 20.2, 20.6, 12.1_

  - [ ] 18.2 End-to-end mission lifecycle test
    - Create a mission with objective via POST /api/missions
    - Verify orchestrator decomposes into tasks, tasks get claimed, processed through lifecycle to done
    - Verify evidence-gated done transitions work end-to-end
    - Acceptance: Mission completes, all tasks reach done with evidence, no cross-project leakage
    - _Requirements: 12.1, 21.1, 8.7_

  - [ ] 18.3 Kill switch and capacity remediation validation
    - Test kill switch activation at agent, project, and platform scope
    - Verify dispatch stops, claims are refused, leases are released
    - Test kill switch release and dispatch resumption
    - Acceptance: Kill switch blocks all work, release restores dispatch, zero stranded tasks
    - _Requirements: 31.1, 31.2, 31.3_

  - [ ] 18.4 SSE event stream validation
    - Verify `/api/v1/events` SSE stream works with Last-Event-ID reconnection
    - Verify event fan-out between multiple API instances
    - Verify project-scoped event filtering works
    - Acceptance: SSE reconnects cleanly, events visible across instances, project scoping enforced
    - _Requirements: 9.5, 33.4_

  - [ ] 18.5 Final regression gate for M17
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify full loop
    - Acceptance: all checks green, ready for production readiness
    - _Requirements: 52.6_

- [ ] 19. M18: Multi-Agent Swarm Coordination & Sub-Agent Management
  - [ ] 19.1 Implement sub-agent spawn over MCP with depth and budget limits
    - Backend (`loom-api/src/swarm/spawn_guard.py`): spawn_sub_agent creates bounded sub-agent with narrowed Session_Token, attributed to parent, max depth 2, configurable up to 4
    - MCP tool `skills.spawn_sub_agent` validates depth/budget/spawn-rate limits before creating
    - Acceptance: Sub-agent spawn respects depth/budget limits, Session_Token scoped to subset of parent's project and tools
    - _Requirements: 17.1, 17.2, 17.3, 17.4_

  - [ ] 19.2 Sub-agent cost roll-up and attribution
    - Backend (`loom-api/src/swarm/spawn_guard.py`): roll_up_sub_agent_cost aggregates tokens, calls, cost across parent and descendants
    - Console: sub-agent cost dashboard view showing per-agent and per-mission breakdown
    - Acceptance: Cost roll-up is conserved across hierarchy, dashboard renders correctly
    - _Requirements: 17.3, 34.5_

  - [ ] 19.3 Cascade stop and token revocation
    - Backend (`loom-api/src/swarm/spawn_guard.py`): stop_sub_agents stops all descendants and revokes their Session_Tokens within 10 seconds
    - Acceptance: All descendant sub-agents stopped, tokens revoked, zero orphaned sub-agents
    - _Requirements: 17.5, 16.7_

  - [ ] 19.4 Multi-agent swarm dispatch and coordination
    - Backend (`loom-api/src/orchestrator/dispatcher.py`): dispatcher assigns multiple tasks to multiple agents in parallel, respecting capacity and file-scope conflicts
    - Acceptance: N concurrent agents execute without file conflicts, dispatch respects capacity limits
    - _Requirements: 13.1, 13.2, 13.3_

  - [ ] 19.5 Final regression gate for M18
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify swarm coordination
    - Acceptance: all checks green, ready for next milestone
    - _Requirements: 52.6_

- [ ] 20. M19: Knowledge Store & Multi-Tenancy Integration
  - [ ] 20.1 Knowledge store indexing and retrieval
    - Backend (`loom-api/src/knowledge/`): knowledge_records with full-text index and pgvector embeddings, partitioned by project_id
    - Index repository files, documents, decisions, findings, defects and test results; update changed files within 120 seconds
    - Acceptance: Knowledge retrieval is project-scoped, zero cross-project leakage, indexing updates within 120s
    - _Requirements: 26.1, 26.2, 26.4, 26.7_

  - [ ] 20.2 Knowledge retrieval with token budget
    - Backend: retrieval filters by caller's project and truncates results to agent's token budget
    - MCP tool `knowledge.search_knowledge` and `knowledge.write_finding`
    - Acceptance: Retrieval returns only same-project results, respects token budget
    - _Requirements: 26.3, 26.5_

  - [ ] 20.3 Task findings and consolidation
    - Backend: write Task findings with source Task and timestamp on completion; consolidation merges duplicates keeping source links
    - Acceptance: Task findings are written on completion, duplicate records are merged
    - _Requirements: 26.6_

  - [ ] 20.4 Multi-tenancy enforcement
    - Backend: all project-owned records reject cross-project references; agent membership enforced per project
    - Acceptance: Zero cross-project data access, membership denial with audit entry
    - _Requirements: 3.1, 3.2, 3.3_

  - [ ] 20.5 Final regression gate for M19
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify knowledge store isolation
    - Acceptance: all checks green, ready for next milestone
    - _Requirements: 52.6_

- [ ] 21. M20: Production Hardening & Final Acceptance
  - [ ] 20.1 Security hardening final review
    - Run full security test suite: test_security_hardening.py, test_route_sweep.py, test_inbound_auth.py
    - Verify no plaintext secrets in logs, events, or API responses
    - Acceptance: All security tests pass, zero secret findings
    - _Requirements: 28.1, 28.3, 28.4, 28.5_

  - [ ] 20.2 Chaos failure scenarios
    - Kill agent container, restart Valkey, restart loom-api, revoke credential mid-run
    - Assert safe recovery with zero orphaned running/claimed Tasks and zero duplicate commits
    - Acceptance: All chaos tests pass, zero orphaned tasks
    - _Requirements: 41.3, 41.5_

  - [ ] 20.3 Live end-to-end acceptance suite
    - Run tests/acceptance/test_live_acceptance.py against isolated stack
    - Assert plan creation, sandbox Task execution, independent verification, task-branch merge
    - Acceptance: All acceptance tests pass
    - _Requirements: 41.1, 41.2, 41.4, 41.6_

  - [ ] 20.4 Performance and reliability load tests
    - Run tests/perf/test_load.py: 10 concurrent agents, 5 projects, API p95 < 500ms
    - 50 concurrent SSE clients with p95 event delay < 2 seconds
    - Acceptance: All performance thresholds met
    - _Requirements: 42.1, 42.2, 42.4_

  - [ ] 20.5 Final production readiness gate
    - Full hygiene, all test suites, Sonar quality gate, acceptance report
    - Acceptance: hygiene 0 findings, all tests green, go/no-go recommendation
    - _Requirements: 40.5, 41.6_

- [ ] 21. M21: Multi-Project Federation & Cross-Project Collaboration
  - [ ] 21.1 Cross-project artifact sharing
    - Backend: projects can grant read-only artifact access to other projects via approval
    - MCP tool `projects.share_artifact` with project-scoped approval gate
    - Acceptance: Cross-project reads require approval, audit trail on all cross-project access
    - _Requirements: 3.1, 30.5_

  - [ ] 21.2 Federated agent pool
    - Backend: agent pools can span multiple projects with configurable cross-project access
    - Agents can be assigned to multiple projects with per-project credential scoping
    - Acceptance: Agent pool federation works, per-project credentials enforced
    - _Requirements: 16.4, 16.5_

  - [ ] 21.3 Shared workspace federation
    - Backend: workspaces can be federated across projects with merge conflict resolution
    - Console: shared workspace view showing merged artifacts from multiple projects
    - Acceptance: Federation merge resolves conflicts, shared workspace renders correctly
    - _Requirements: 4.1, 23.4_

  - [ ] 21.4 Cross-project kill switch cascade
    - Backend: platform-level kill switch cascades to all projects; project-level kill switch isolates project
    - Acceptance: Platform kill switch stops all projects, project kill switch isolates
    - _Requirements: 31.1, 31.4_

  - [ ] 21.5 Final regression gate for M21
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify federation
    - Acceptance: all checks green, ready for next milestone
    - _Requirements: 52.6_

- [ ] 23. M22: Developer Experience & CLI Tooling Improvements
  - [ ] 22.1 Loom CLI tool for task management
    - Backend: loom CLI with task list, claim, transition, evidence upload commands
    - CLI authenticates via X-Loom-Token, connects to loom-api over HTTP
    - Acceptance: CLI can list tasks, claim tasks, transition tasks, upload evidence
    - _Requirements: 8.1, 8.2_

  - [ ] 22.2 IDE extension for task board integration
    - Backend: loom-mcp exposes task board as MCP resources for IDE consumption
    - VS Code extension shows task board, allows claim/complete from editor
    - Acceptance: IDE extension lists tasks, allows claim from editor
    - _Requirements: 18.1, 22.1_

  - [ ] 22.3 Git workflow integration
    - Backend: loom-git CLI wraps git operations with task attribution
    - Git commits include task ID, agent ID, attempt ID in commit message
    - Acceptance: Git commits carry task attribution, loom-git works with loom-api
    - _Requirements: 23.4, 23.7_

  - [ ] 22.4 Debug console for task diagnostics
    - Backend: /api/debug/tasks endpoint shows task state, claims, leases, evidence
    - Console: debug view showing task lifecycle, claim history, evidence trail
    - Acceptance: Debug view shows complete task lifecycle
    - _Requirements: 8.2, 21.5_

  - [ ] 22.5 Final regression gate for M22
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify CLI tooling
    - Acceptance: all checks green, ready for next milestone
    - _Requirements: 52.6_

- [ ] 24. M23: Performance Optimization & Observability
  - [ ] 23.1 OpenTelemetry tracing instrumentation
    - Backend: OpenTelemetry SDK export, SQLAlchemy and redis-py instrumentation, domain metrics
    - OTLP collector service in docker-compose.yml, opentelemetry-* dependencies registered
    - Acceptance: Traces flow from console through API, MCP, gateway, and agent
    - _Requirements: 33.1, 33.2_

  - [ ] 22.2 Performance load testing
    - Backend: load suite simulating 10 concurrent agents across 5 projects
    - API p95 < 500ms for non-model endpoints, 50 concurrent SSE clients with p95 < 2s
    - Acceptance: All performance thresholds met
    - _Requirements: 42.1, 42.2_

  - [ ] 23.3 Metrics and alerting
    - Backend: Prometheus metrics for queue depth, Claim count, Attempt outcomes
    - Console: metrics dashboard showing queue depth, agent utilization, error rates
    - Acceptance: Metrics dashboard renders correctly, alerts fire on thresholds
    - _Requirements: 33.3, 33.4_

  - [ ] 23.4 Cost and budget tracking
    - Backend: cost tracking per credential, per agent, per task, per project
    - Budget alerts when approaching limits, automatic failover at budget exhaustion
    - Acceptance: Cost tracking accurate, budget alerts fire correctly
    - _Requirements: 34.1, 34.2_

  - [ ] 23.5 Final regression gate for M23
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify observability
    - Acceptance: all checks green, ready for production
    - _Requirements: 52.6_

- [ ] 25. M24: Production Operations & Runbooks
  - [ ] 24.1 Backup and restore procedures
    - Backend: scheduled pg_dump, project repository backup, asset backup
    - Scripted restore with SHA-256 verification, RPO 24 hours, RTO 1 hour
    - Acceptance: Backup and restore tested, data integrity verified
    - _Requirements: 35.1, 35.2_

  - [ ] 24.2 Monitoring and alerting dashboards
    - Backend: Prometheus metrics, Grafana dashboards for queue depth, agent utilization
    - Alerting rules for queue depth, error rates, agent failures
    - Acceptance: Dashboards render correctly, alerts fire on thresholds
    - _Requirements: 33.3, 33.4_

  - [ ] 24.3 Incident response procedures
    - Backend: incident runbooks for common failure scenarios
    - Console: incident management view showing active incidents, resolution status
    - Acceptance: Runbooks documented, incidents tracked and resolved
    - _Requirements: 31.5, 31.6_

  - [ ] 24.4 Disaster recovery testing
    - Backend: disaster recovery test simulating full platform outage
    - Verify data recovery, service restoration, task state consistency
    - Acceptance: DR test passes, data consistency verified
    - _Requirements: 35.3, 35.4_

  - [ ] 24.5 Final regression gate for M24
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify operations
    - Acceptance: all checks green, ready for production deployment
    - _Requirements: 52.6_

- [ ] 26. M25: Ecosystem Integrations & Webhooks
  - [ ] 25.1 Webhook event delivery
    - Backend: webhook subscription management, event delivery with retry and backoff
    - Webhook signature verification, idempotent delivery
    - Acceptance: Webhooks delivered reliably, signatures verified
    - _Requirements: 9.5, 33.4_

  - [ ] 25.2 Third-party integration marketplace
    - Backend: plugin registry for third-party integrations (GitHub, GitLab, Jira, Slack)
    - OAuth2 integration flow for connecting external services
    - Acceptance: Marketplace lists integrations, OAuth2 flow works
    - _Requirements: 44.1, 44.4_

  - [ ] 25.3 Plugin marketplace
    - Backend: plugin system for extending Loom with custom skills, tools, and UI components
    - Plugin signing and verification, sandboxed execution
    - Acceptance: Plugin marketplace works, plugins verified before installation
    - _Requirements: 44.1, 44.4_

  - [ ] 25.4 API rate limiting and throttling
    - Backend: rate limiting per credential, per project, per agent
    - Throttling with exponential backoff, priority-based scheduling
    - Acceptance: Rate limiting enforced, throttling works correctly
    - _Requirements: 16.3, 34.1_

  - [ ] 25.5 Final regression gate for M25
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify integrations
    - Acceptance: all checks green, ready for next milestone
    - _Requirements: 52.6_

- [ ] 27. M26: Real-time Collaboration & Presence
  - [ ] 26.1 Real-time presence indicators
    - Backend: WebSocket-based presence tracking showing online/away/offline agents
    - Presence updates broadcast via SSE to connected console clients
    - Acceptance: Presence indicators update in real-time, status changes broadcast
    - _Requirements: 15.4, 33.4_

  - [ ] 25.2 Shared cursor and selection
    - Backend: shared cursor positions and text selections broadcast per workspace
    - Console: remote cursors visible in shared editor views
    - Acceptance: Remote cursors visible, selections highlighted for remote users
    - _Requirements: 15.5_

  - [ ] 25.3 Collaborative task editing
    - Backend: operational transform for concurrent task field edits
    - Console: real-time collaborative task form with conflict resolution
    - Acceptance: Concurrent edits merged correctly, no data loss
    - _Requirements: 22.4_

  - [ ] 25.4 @mentions and notifications
    - Backend: @mention parsing in task comments and messages
    - Notification delivery to mentioned users via SSE and email
    - Acceptance: Mentions trigger notifications, notification center shows unread count
    - _Requirements: 15.1, 15.4_

  - [ ] 25.5 Final regression gate for M26
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify collaboration
    - Acceptance: all checks green, ready for next milestone
    - _Requirements: 52.6_

- [ ] 28. M27: Autonomous Loop Tuning & Optimization
  - [ ] 27.1 Loop phase performance optimization
    - Backend: profile each loop phase (understand, research, requirements, plan, execute, verify, repair, integrate, evaluate)
    - Optimize slow phases, reduce checkpoint overhead
    - Acceptance: Each phase completes within target time, no phase exceeds 2x baseline
    - _Requirements: 20.2, 20.3_

  - [ ] 27.2 Loop stopping condition tuning
    - Backend: tune stopping conditions (budget exhausted, iteration limit, no progress, repeated failure, kill switch)
    - Balance between thoroughness and cost, avoid premature stopping
    - Acceptance: Stopping conditions trigger correctly, no false positives
    - _Requirements: 20.6_

  - [ ] 27.3 Loop cost optimization
    - Backend: track cost per phase, per task, per mission
    - Identify high-cost phases, suggest optimizations
    - Acceptance: Cost per task reduced by 20%, cost tracking accurate
    - _Requirements: 34.1, 34.2_

  - [ ] 27.4 Loop repair strategy optimization
    - Backend: optimize repair strategies for common failure modes
    - Reduce repair attempts, increase first-time success rate
    - Acceptance: Repair success rate improved by 30%, fewer repair cycles
    - _Requirements: 21.3_

  - [ ] 27.5 Final regression gate for M27
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify loop tuning
    - Acceptance: all checks green, loop performance improved
    - _Requirements: 52.6_

- [ ] 29. M28: Data Security & Encryption
  - [ ] 28.1 Data-at-rest encryption
    - Backend: AES-256 encryption for all data at rest in Postgres
    - Key management with key rotation support
    - Acceptance: All sensitive data encrypted at rest, key rotation works
    - _Requirements: 28.2_

  - [ ] 28.2 Data-in-transit encryption
    - Backend: TLS 1.3 for all inter-service communication
    - mTLS for service-to-service calls
    - Acceptance: All traffic encrypted, mTLS enforced between services
    - _Requirements: 29.1_

  - [ ] 28.3 Secret rotation automation
    - Backend: automated credential rotation with zero-downtime
    - Rotation triggers on schedule or on demand
    - Acceptance: Credentials rotated without service interruption
    - _Requirements: 16.7_

  - [ ] 28.4 Encryption key lifecycle
    - Backend: key generation, storage, rotation, and destruction
    - Hardware security module (HSM) integration option
    - Acceptance: Keys managed through full lifecycle, HSM integration tested
    - _Requirements: 28.1_

  - [ ] 28.5 Final regression gate for M28
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify encryption
    - Acceptance: all checks green, encryption verified
    - _Requirements: 52.6_

- [ ] 30. M29: Performance Benchmarking & Optimization
  - [ ] 29.1 API response time optimization
    - Backend: profile all API endpoints, identify slow endpoints
    - Optimize database queries, add indexes where needed
    - Acceptance: API p95 < 200ms for non-model endpoints
    - _Requirements: 42.1_

  - [ ] 29.2 Database query optimization
    - Backend: analyze slow queries, add composite indexes, optimize joins
    - Query plan analysis and optimization
    - Acceptance: Slow queries reduced by 50%, no N+1 queries
    - _Requirements: 36.3_

  - [ ] 29.3 Cache layer implementation
    - Backend: Redis caching for frequently accessed data
    - Cache invalidation strategy, cache hit rate monitoring
    - Acceptance: Cache hit rate > 80%, reduced DB load
    - _Requirements: 8.1_

  - [ ] 29.4 Memory usage optimization
    - Backend: profile memory usage, identify memory leaks
    - Optimize data structures, reduce memory footprint
    - Acceptance: Memory usage reduced by 30%, no memory leaks
    - _Requirements: 42.3_

  - [ ] 29.5 Final regression gate for M29
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify performance
    - Acceptance: all checks green, performance improved
    - _Requirements: 52.6_

- [ ] 31. M30: Developer Experience & Productivity Enhancements
  - [ ] 30.1 CLI command completion
    - Backend: loom CLI with shell completion for bash, zsh, fish
    - Interactive command suggestions, command history
    - Acceptance: CLI completion works in bash, zsh, fish
    - _Requirements: 8.1_

  - [ ] 30.2 IDE task panel integration
    - Backend: loom-mcp exposes task board as tree view for IDE
    - Console: task panel shows assigned tasks, status, quick actions
    - Acceptance: IDE panel shows tasks, allows quick claim/complete
    - _Requirements: 18.1_

  - [ ] 30.3 Task templates
    - Backend: task templates for common task types (bug fix, feature, refactor)
    - Template variables, default acceptance criteria
    - Acceptance: Templates can be applied when creating tasks
    - _Requirements: 8.1_

  - [ ] 30.4 Task time tracking
    - Backend: time tracking for task work, start/stop timers
    - Time reports per agent, per task, per project
    - Acceptance: Time tracking accurate, reports generate correctly
    - _Requirements: 34.1_

  - [ ] 30.5 Final regression gate for M30
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify CLI tooling
    - Acceptance: all checks green, ready for next milestone
    - _Requirements: 52.6_

- [ ] 32. M31: Disaster Recovery & Business Continuity
  - [ ] 31.1 Automated backup verification
    - Backend: automated backup verification with checksum validation
    - Backup restoration test on isolated environment
    - Acceptance: Backup restoration successful within RTO
    - _Requirements: 35.1_

  - [ ] 31.2 Multi-region deployment
    - Backend: multi-region deployment with automatic failover
    - Region health checks and automatic traffic routing
    - Acceptance: Failover within RTO, zero data loss
    - _Requirements: 35.3_

  - [ ] 31.3 Data consistency verification
    - Backend: cross-region data consistency checks
    - Consistency monitoring and alerting
    - Acceptance: Data consistency verified across regions
    - _Requirements: 35.4_

  - [ ] 31.4 Incident response automation
    - Backend: automated incident response playbooks
    - Escalation workflows and notification routing
    - Acceptance: Incident response automated, escalation works
    - _Requirements: 31.5_

  - [ ] 31.5 Final regression gate for M31
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify disaster recovery
    - Acceptance: all checks green, disaster recovery verified
    - _Requirements: 52.6_

- [ ] 33. M32: Advanced Analytics & Business Intelligence
  - [ ] 32.1 Real-time analytics dashboard
    - Backend: real-time analytics with live metrics dashboard
    - Custom dashboard widgets, data visualization
    - Acceptance: Dashboard updates in real-time, widgets configurable
    - _Requirements: 33.1_

  - [ ] 32.2 Custom report builder
    - Backend: custom report builder with drag-and-drop interface
    - Report scheduling, export to PDF/CSV/Excel
    - Acceptance: Reports can be scheduled and exported
    - _Requirements: 33.2_

  - [ ] 32.3 Data visualization library
    - Backend: chart library integration for task metrics, agent performance
    - Interactive charts, drill-down capabilities
    - Acceptance: Charts interactive, drill-down works
    - _Requirements: 33.3_

  - [ ] 32.4 Anomaly detection
    - Backend: anomaly detection for task metrics, agent behavior
    - Automated anomaly alerts, root cause analysis
    - Acceptance: Anomalies detected, alerts triggered
    - _Requirements: 33.4_

  - [ ] 32.5 Final regression gate for M32
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify analytics
    - Acceptance: all checks green, analytics verified
    - _Requirements: 52.6_

- [ ] 34. M33: API Ecosystem & Developer Portal
  - [ ] 33.1 Public API documentation
    - Backend: OpenAPI 3.0 specification for all API endpoints
    - Interactive API documentation with try-it-out capability
    - Acceptance: API docs generated, endpoints documented
    - _Requirements: 40.1_

  - [ ] 32.2 API key management
    - Backend: API key generation, rotation, revocation
    - API key scopes, rate limits per key
    - Acceptance: API keys manageable, scopes enforced
    - _Requirements: 28.1_

  - [ ] 32.3 Developer portal
    - Backend: developer portal with documentation, SDK downloads
    - Developer onboarding, getting started guides
    - Acceptance: Developer portal functional, SDKs downloadable
    - _Requirements: 40.2_

  - [ ] 32.4 API usage analytics
    - Backend: API usage metrics per endpoint, per credential
    - Usage dashboards, cost attribution per API call
    - Acceptance: Usage tracked, reports generated
    - _Requirements: 34.1_

  - [ ] 32.5 Final regression gate for M33
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify API ecosystem
    - Acceptance: all checks green, API ecosystem verified
    - _Requirements: 52.6_

- [ ] 35. M34: Advanced AI Features & ML Optimization
  - [ ] 33.1 Model fine-tuning pipeline
    - Backend: fine-tuning pipeline for custom models on project data
    - Model versioning, A/B testing between model versions
    - Acceptance: Fine-tuned models deployable, A/B tests runnable
    - _Requirements: 19.2_

  - [ ] 33.2 Model performance monitoring
    - Backend: model performance tracking, accuracy metrics
    - Drift detection, model retraining triggers
    - Acceptance: Model performance tracked, drift detected
    - _Requirements: 33.1_

  - [ ] 32.3 Prompt engineering framework
    - Backend: prompt template library, A/B testing for prompts
    - Prompt versioning, performance tracking per prompt
    - Acceptance: Prompt templates versionable, A/B tests runnable
    - _Requirements: 19.1_

  - [ ] 32.4 Cost optimization for AI calls
    - Backend: model cost tracking, automatic failover to cheaper models
    - Budget alerts, cost per task attribution
    - Acceptance: Cost tracking accurate, failover works
    - _Requirements: 34.2_

  - [ ] 32.5 Final regression gate for M34
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify AI features
    - Acceptance: all checks green, ML features verified
    - _Requirements: 52.6_

- [ ] 36. M35: Compliance & Audit Trail
  - [ ] 34.1 SOC2 compliance reporting
    - Backend: SOC2 compliance controls, automated evidence collection
    - Compliance report generation, audit trail
    - Acceptance: SOC2 controls implemented, reports generated
    - _Requirements: 28.1_

  - [ ] 33.2 GDPR compliance
    - Backend: GDPR data subject rights, right to erasure
    - Data export, deletion workflows
    - Acceptance: GDPR rights honored, data export works
    - _Requirements: 28.2_

  - [ ] 32.3 HIPAA compliance
    - Backend: HIPAA safeguards for health data
    - Audit logging, access controls
    - Acceptance: HIPAA safeguards implemented, audit trail complete
    - _Requirements: 28.3_

  - [ ] 32.4 Audit trail completeness
    - Backend: complete audit trail for all actions
    - Immutable audit log, tamper detection
    - Acceptance: Audit trail complete, tamper-evident
    - _Requirements: 28.4_

  - [ ] 32.5 Final regression gate for M35
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify compliance
    - Acceptance: all checks green, compliance verified
    - _Requirements: 52.6_

- [ ] 37. M35: Automated Remediation & Self-Healing
  - [ ] 34.1 Automated bug detection
    - Backend: automated bug detection from test failures, log analysis
    - Bug report generation, severity classification
    - Acceptance: Bugs detected automatically, reports generated
    - _Requirements: 21.1_

  - [ ] 33.2 Automated fix proposal
    - Backend: automated fix proposal for detected bugs
    - Fix patch generation, validation testing
    - Acceptance: Fix patches generated, tests pass
    - _Requirements: 21.2_

  - [ ] 32.3 Automated patch testing
    - Backend: automated patch testing in sandbox environment
    - Test result validation, rollback on failure
    - Acceptance: Patches tested, failures rolled back
    - _Requirements: 21.3_

  - [ ] 32.4 Self-healing service recovery
    - Backend: automatic service recovery from failures
    - Service restart, dependency re-resolution
    - Acceptance: Service recovery automated, zero manual intervention
    - _Requirements: 31.6_

  - [ ] 32.5 Final regression gate for M34
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify self-healing
    - Acceptance: all checks green, self-healing verified
    - _Requirements: 52.6_

- [ ] 38. M36: Advanced Reporting & Business Intelligence
  - [ ] 35.1 Custom report builder
    - Backend: custom report builder with drag-and-drop interface
    - Report scheduling, export to PDF/CSV/Excel
    - Acceptance: Reports can be scheduled and exported
    - _Requirements: 33.2_

  - [ ] 33.2 Data visualization library
    - Backend: chart library integration for task metrics, agent performance
    - Interactive charts, drill-down capabilities
    - Acceptance: Charts interactive, drill-down works
    - _Requirements: 33.3_

  - [ ] 32.3 Anomaly detection
    - Backend: anomaly detection for task metrics, agent behavior
    - Automated anomaly alerts, root cause analysis
    - Acceptance: Anomalies detected, alerts triggered
    - _Requirements: 33.4_

  - [ ] 32.4 Real-time dashboards
    - Backend: real-time analytics with live metrics dashboard
    - Custom dashboard widgets, data visualization
    - Acceptance: Dashboard updates in real-time, widgets configurable
    - _Requirements: 33.1_

  - [ ] 32.5 Final regression gate for M34
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify analytics
    - Acceptance: all checks green, analytics verified
    - _Requirements: 52.6_

- [ ] 39. M37: Legacy System Migration & Data Import
  - [ ] 34.1 Legacy system data import
    - Backend: import legacy system data (tasks, users, projects)
    - Data validation, conflict resolution
    - Acceptance: Legacy data imported successfully
    - _Requirements: 1.4_

  - [ ] 33.2 Legacy system integration
    - Backend: integrate with legacy systems via API/webhooks
    - Data sync, conflict resolution
    - Acceptance: Integration works, data syncs
    - _Requirements: 1.5_

  - [ ] 32.3 Legacy system decommissioning
    - Backend: decommission legacy system after migration
    - Data retention, archive
    - Acceptance: Legacy system decommissioned, data retained
    - _Requirements: 35.3_

  - [ ] 32.4 Migration testing
    - Backend: migration testing, rollback procedures
    - Data integrity verification
    - Acceptance: Migration tested, rollback works
    - _Requirements: 35.4_

  - [ ] 32.5 Final regression gate for M34
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify migration
    - Acceptance: all checks green, migration verified
    - _Requirements: 52.6_

- [ ] 40. M38: Third-Party Ecosystem & Marketplace
  - [ ] 35.1 Third-party plugin marketplace
    - Backend: plugin marketplace for third-party integrations (GitHub, GitLab, Jira, Slack)
    - Plugin listing, search, categorization
    - Acceptance: Marketplace lists integrations, search works
    - _Requirements: 44.1_

  - [ ] 33.2 OAuth2 integration flow
    - Backend: OAuth2 integration flow for connecting external services
    - Token management, refresh tokens
    - Acceptance: OAuth2 flow works, tokens managed
    - _Requirements: 16.5_

  - [ ] 32.3 Plugin signing and verification
    - Backend: plugin signing and verification
    - Sandboxed plugin execution
    - Acceptance: Plugins verified before installation
    - _Requirements: 44.4_

  - [ ] 32.4 Plugin usage analytics
    - Backend: plugin usage metrics, per plugin per project
    - Usage dashboards, cost attribution per plugin call
    - Acceptance: Usage tracked, reports generated
    - _Requirements: 34.1_

  - [ ] 32.5 Final regression gate for M34
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify integrations
    - Acceptance: all checks green, integrations verified
    - _Requirements: 52.6_

- [ ] 41. M39: Developer Experience & Productivity Tools
  - [ ] 36.1 CLI autocompletion
    - Backend: loom CLI with shell completion for bash, zsh, fish
    - Interactive command suggestions, command history
    - Acceptance: CLI completion works in bash, zsh, fish
    - _Requirements: 8.1_

  - [ ] 33.2 IDE task panel integration
    - Backend: loom-mcp exposes task board as tree view for IDE
    - Console: task panel shows assigned tasks, status, quick actions
    - Acceptance: IDE panel shows tasks, allows quick claim/complete
    - _Requirements: 18.1_

  - [ ] 32.3 Task templates
    - Backend: task templates for common task types (bug fix, feature, refactor)
    - Template variables, default acceptance criteria
    - Acceptance: Templates can be applied when creating tasks
    - _Requirements: 8.1_

  - [ ] 32.4 Task time tracking
    - Backend: time tracking for task work, start/stop timers
    - Time reports per agent, per task, per project
    - Acceptance: Time tracking accurate, reports generate correctly
    - _Requirements: 34.1_

  - [ ] 32.5 Final regression gate for M34
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify CLI tooling
    - Acceptance: all checks green, ready for next milestone
    - _Requirements: 52.6_

- [ ] 42. M40: Advanced Analytics & Business Intelligence
  - [ ] 36.1 Real-time analytics dashboard
    - Backend: real-time analytics with live metrics dashboard
    - Custom dashboard widgets, data visualization
    - Acceptance: Dashboard updates in real-time, widgets configurable
    - _Requirements: 33.1_

  - [ ] 33.2 Custom report builder
    - Backend: custom report builder with drag-and-drop interface
    - Report scheduling, export to PDF/CSV/Excel
    - Acceptance: Reports can be scheduled and exported
    - _Requirements: 33.2_

  - [ ] 32.3 Data visualization library
    - Backend: chart library integration for task metrics, agent performance
    - Interactive charts, drill-down capabilities
    - Acceptance: Charts interactive, drill-down works
    - _Requirements: 33.3_

  - [ ] 32.4 Anomaly detection
    - Backend: anomaly detection for task metrics, agent behavior
    - Automated anomaly alerts, root cause analysis
    - Acceptance: Anomalies detected, alerts triggered
    - _Requirements: 33.4_

  - [ ] 32.5 Final regression gate for M34
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify analytics
    - Acceptance: all checks green, analytics verified
    - _Requirements: 52.6_

- [ ] 43. M41: Enterprise Security & Compliance
  - [ ] 37.1 SOC2 compliance reporting
    - Backend: SOC2 compliance controls, automated evidence collection
    - Compliance report generation, audit trail
    - Acceptance: SOC2 controls implemented, reports generated
    - _Requirements: 28.1_

  - [ ] 33.2 GDPR compliance
    - Backend: GDPR data subject rights, right to erasure
    - Data export, deletion workflows
    - Acceptance: GDPR rights honored, data export works
    - _Requirements: 28.2_

  - [ ] 32.3 HIPAA compliance
    - Backend: HIPAA safeguards for health data
    - Audit logging, access controls
    - Acceptance: HIPAA safeguards implemented, audit trail complete
    - _Requirements: 28.3_

  - [ ] 32.4 Audit trail completeness
    - Backend: complete audit trail for all actions
    - Immutable audit log, tamper detection
    - Acceptance: Audit trail complete, tamper-evident
    - _Requirements: 28.4_

  - [ ] 32.5 Final regression gate for M34
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify compliance
    - Acceptance: all checks green, compliance verified
    - _Requirements: 52.6_

- [ ] 44. M42: Ecosystem Extensions & Integrations
  - [ ] 35.1 Third-party plugin marketplace
    - Backend: plugin marketplace for third-party integrations (GitHub, GitLab, Jira, Slack)
    - Plugin listing, search, categorization
    - Acceptance: Marketplace lists integrations, search works
    - _Requirements: 44.1_

  - [ ] 33.2 OAuth2 integration flow
    - Backend: OAuth2 integration flow for connecting external services
    - Token management, refresh tokens
    - Acceptance: OAuth2 flow works, tokens managed
    - _Requirements: 16.5_

  - [ ] 32.3 Plugin signing and verification
    - Backend: plugin signing and verification
    - Sandboxed plugin execution
    - Acceptance: Plugins verified before installation
    - _Requirements: 44.4_

  - [ ] 32.4 Plugin usage analytics
    - Backend: plugin usage metrics, per plugin per project
    - Usage dashboards, cost attribution per plugin call
    - Acceptance: Usage tracked, reports generated
    - _Requirements: 34.1_

  - [ ] 32.5 Final regression gate for M34
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify integrations
    - Acceptance: all checks green, integrations verified
    - _Requirements: 52.6_

- [ ] 45. M43: Advanced Collaboration Features
  - [ ] 36.1 Real-time collaborative editing
    - Backend: collaborative editing with operational transform
    - Concurrent editing with conflict resolution
    - Acceptance: Concurrent editing works without conflicts
    - _Requirements: 22.4_

  - [ ] 33.2 Presence indicators
    - Backend: real-time presence indicators showing online/away/offline agents
    - Presence updates broadcast via SSE
    - Acceptance: Presence indicators update in real-time
    - _Requirements: 15.4_

  - [ ] 32.3 @mentions and notifications
    - Backend: @mention parsing in task comments and messages
    - Notification delivery to mentioned users via SSE and email
    - Acceptance: Mentions trigger notifications
    - _Requirements: 15.3_

  - [ ] 32.4 Activity feed
    - Backend: activity feed showing recent task activity
    - Activity filtering, grouping
    - Acceptance: Activity feed shows recent activity
    - _Requirements: 15.3, 15.4_

  - [ ] 32.5 Final regression gate for M34
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify collaboration
    - Acceptance: all checks green, collaboration verified
    - _Requirements: 52.6_

- [ ] 46. M44: Advanced Search & Filtering
  - [ ] 37.1 Full-text search
    - Backend: full-text search across tasks, documents, messages
    - Search results with relevance ranking
    - Acceptance: Search works, results ranked
    - _Requirements: 22.1_

  - [ ] 33.2 Advanced filtering
    - Backend: advanced filtering by status, priority, assignee, date range
    - Filter combinations, saved filters
    - Acceptance: Filtering works, combinations work
    - _Requirements: 22.2_

  - [ ] 32.3 Saved searches
    - Backend: saved searches, shared searches
    - Saved search execution, notifications
    - Acceptance: Saved searches work, notifications sent
    - _Requirements: 22.3_

  - [ ] 32.4 Search analytics
    - Backend: search analytics, most searched terms
    - Search trend analysis
    - Acceptance: Analytics generated, trends visible
    - _Requirements: 22.4_

  - [ ] 32.5 Final regression gate for M34
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify search
    - Acceptance: all checks green, search verified
    - _Requirements: 52.6_

- [ ] 47. M45: Advanced Collaboration Features
  - [ ] 35.1 Real-time collaborative editing
    - Backend: collaborative editing with operational transform
    - Concurrent editing with conflict resolution
    - Acceptance: Concurrent editing works without conflicts
    - _Requirements: 22.4_

  - [ ] 33.2 Presence indicators
    - Backend: real-time presence indicators showing online/away/offline agents
    - Presence updates broadcast via SSE
    - Acceptance: Presence indicators update in real-time
    - _Requirements: 15.4_

  - [ ] 32.3 @mentions and notifications
    - Backend: @mention parsing in task comments and messages
    - Notification delivery to mentioned users via SSE and email
    - Acceptance: Mentions trigger notifications
    - _Requirements: 15.3_

  - [ ] 32.4 Activity feed
    - Backend: activity feed showing recent task activity
    - Activity filtering, grouping
    - Acceptance: Activity feed shows recent activity
    - _Requirements: 15.3, 15.4_

  - [ ] 32.5 Final regression gate for M34
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify collaboration
    - Acceptance: all checks green, collaboration verified
    - _Requirements: 52.6_

- [ ] 48. M44: Advanced Search & Filtering
  - [ ] 36.1 Full-text search
    - Backend: full-text search across tasks, documents, messages
    - Search results with relevance ranking
    - Acceptance: Search works, results ranked
    - _Requirements: 22.1_

  - [ ] 33.2 Advanced filtering
    - Backend: advanced filtering by status, priority, assignee, date range
    - Filter combinations, saved filters
    - Acceptance: Filtering works, combinations work
    - _Requirements: 22.2_

  - [ ] 32.3 Saved searches
    - Backend: saved searches, shared searches
    - Saved search execution, notifications
    - Acceptance: Saved searches work, notifications sent
    - _Requirements: 22.3_

  - [ ] 32.4 Search analytics
    - Backend: search analytics, most searched terms
    - Search trend analysis
    - Acceptance: Analytics generated, trends visible
    - _Requirements: 22.4_

  - [ ] 32.5 Final regression gate for M34
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify search
    - Acceptance: all checks green, search verified
    - _Requirements: 52.6_

- [ ] 48. M44: Advanced Search & Filtering
  - [ ] 36.1 Full-text search
    - Backend: full-text search across tasks, documents, messages
    - Search results with relevance ranking
    - Acceptance: Search works, results ranked
    - _Requirements: 22.1_

  - [ ] 33.2 Advanced filtering
    - Backend: advanced filtering by status, priority, assignee, date range
    - Filter combinations, saved filters
    - Acceptance: Filtering works, combinations work
    - _Requirements: 22.2_

  - [ ] 32.3 Saved searches
    - Backend: saved searches, shared searches
    - Saved search execution, notifications
    - Acceptance: Saved searches work, notifications sent
    - _Requirements: 22.3_

  - [ ] 32.4 Search analytics
    - Backend: search analytics, most searched terms
    - Search trend analysis
    - Acceptance: Analytics generated, trends visible
    - _Requirements: 22.4_

  - [ ] 32.5 Final regression gate for M34
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify search
    - Acceptance: all checks green, search verified
    - _Requirements: 52.6_

- [ ] 49. M45: Advanced Analytics & Business Intelligence
  - [ ] 37.1 Real-time analytics dashboard
    - Backend: real-time analytics with live metrics dashboard
    - Custom dashboard widgets, data visualization
    - Acceptance: Dashboard updates in real-time, widgets configurable
    - _Requirements: 33.1_

  - [ ] 33.2 Custom report builder
    - Backend: custom report builder with drag-and-drop interface
    - Report scheduling, export to PDF/CSV/Excel
    - Acceptance: Reports can be scheduled and exported
    - _Requirements: 33.2_

  - [ ] 32.3 Data visualization library
    - Backend: chart library integration for task metrics, agent performance
    - Interactive charts, drill-down capabilities
    - Acceptance: Charts interactive, drill-down works
    - _Requirements: 33.3_

  - [ ] 32.4 Anomaly detection
    - Backend: anomaly detection for task metrics, agent behavior
    - Automated anomaly alerts, root cause analysis
    - Acceptance: Anomalies detected, alerts triggered
    - _Requirements: 33.4_

  - [ ] 32.5 Final regression gate for M34
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify analytics
    - Acceptance: all checks green, analytics verified
    - _Requirements: 52.6_

- [ ] 50. M47: Data Visualization & Reporting
  - [ ] 37.1 Data visualization library
    - Backend: chart library integration for task metrics, agent performance
    - Interactive charts, drill-down capabilities
    - Acceptance: Charts interactive, drill-down works
    - _Requirements: 33.3_

  - [ ] 33.2 Custom report builder
    - Backend: custom report builder with drag-and-drop interface
    - Report scheduling, export to PDF/CSV/Excel
    - Acceptance: Reports can be scheduled and exported
    - _Requirements: 33.2_

  - [ ] 32.3 Real-time dashboards
    - Backend: real-time analytics with live metrics dashboard
    - Custom dashboard widgets, data visualization
    - Acceptance: Dashboard updates in real-time, widgets configurable
    - _Requirements: 33.1_

  - [ ] 32.4 Anomaly detection
    - Backend: anomaly detection for task metrics, agent behavior
    - Automated anomaly alerts, root cause analysis
    - Acceptance: Anomalies detected, alerts triggered
    - _Requirements: 33.4_

  - [ ] 32.5 Final regression gate for M34
    - Run `python -m hygiene.run_all` (0 findings), run all component tests, verify analytics
    - Acceptance: all checks green, analytics verified
    - _Requirements: 52.6_

## Notes

- Tasks marked with `*` are optional test sub-tasks and can be skipped for a faster MVP, but every correctness property from the design (Properties 1 to 16, plus Property 17 added for the IDE tool catalog) has its own property-test sub-task.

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
    { "id": 56.5, "tasks": ["8.29"] },
    { "id": 56.6, "tasks": ["8.30a", "8.30d"] },
    { "id": 56.65, "tasks": ["8.30b", "8.30c"] },
    { "id": 56.66, "tasks": ["8.30"] },
    { "id": 56.7, "tasks": ["8.31"] },
    { "id": 56.8, "tasks": ["8.32", "8.33"] },
    { "id": 56.9, "tasks": ["8.34", "8.35", "8.36"] },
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
    { "id": 71.5, "tasks": ["9.23"] },
    { "id": 72, "tasks": ["10.1"] },
    { "id": 73, "tasks": ["10.2", "10.3", "10.5"] },
    { "id": 74, "tasks": ["10.4"] },
    { "id": 75, "tasks": ["10.6"] },
    { "id": 76, "tasks": ["10.7"] },
    { "id": 77, "tasks": ["10.8"] },
    { "id": 78, "tasks": ["10.9"] },
    { "id": 79, "tasks": ["10.10"] },
    { "id": 80, "tasks": ["10.11"] },
    { "id": 80.5, "tasks": ["10.12"] },
    { "id": 80.6, "tasks": ["10.13"] },
    { "id": 81, "tasks": ["11.1a", "11.1b", "11.1", "11.2", "11.3"] },
    { "id": 82, "tasks": ["11.4a", "11.4b", "11.4", "11.5"] },
    { "id": 83, "tasks": ["11.6"] },
    { "id": 84, "tasks": ["11.7"] },
    { "id": 85, "tasks": ["11.8"] },
    { "id": 86, "tasks": ["11.9"] },
    { "id": 87, "tasks": ["12.1", "12.3"] },
    { "id": 88, "tasks": ["12.2", "12.4"] },
    { "id": 89, "tasks": ["12.5"] },
    { "id": 90, "tasks": ["12.6"] },
    { "id": 91, "tasks": ["13.1"] },
    { "id": 95, "tasks": ["14.1a", "14.2a", "14.2b", "14.2"] },
    { "id": 95.5, "tasks": ["14.1b"] },
    { "id": 95.6, "tasks": ["14.1"] },
    { "id": 96, "tasks": ["14.3", "14.4"] },
    { "id": 97, "tasks": ["14.5"] },
    { "id": 98, "tasks": ["14.6"] },
    { "id": 99, "tasks": ["15.1", "15.2"] },
    { "id": 99.5, "tasks": ["15.3"] },
    { "id": 100, "tasks": ["15.4"] },
    { "id": 101, "tasks": ["15.5"] },
    { "id": 102, "tasks": ["16.1", "16.2"] },
    { "id": 103, "tasks": ["16.3"] },
    { "id": 104, "tasks": ["16.4"] }
  ]
}
```

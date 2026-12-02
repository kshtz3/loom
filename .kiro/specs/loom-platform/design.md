# Design Document: Loom Platform

## Overview

Loom replaces the legacy system in place. One operator-facing dashboard (`loom-console`) drives a control-plane API (`loom-api`), a scoped tool server for agents (`loom-mcp`), a model-routing gateway (`loom-gateway`), and per-task agent containers (`loom-agent`) running in sandboxes. Postgres is the durable system of record. Redis holds short-lived coordination state: leases, owner-checked locks, rate counters, pub/sub fan-out, and the kill switch flag. Everything starts with `docker compose up`.

This design is implementation-first and technology-concrete, as required by the binding decisions in requirements.md. Section "Stack Research and Decision" documents the alternatives considered, their licenses and maintenance status, and the adopt/adapt/avoid call for each. All Loom code is written originally; third-party packages are used as libraries under their own licenses, never copied, and anything used only for ideas is marked avoid (inspiration only, no code reuse).

## Stack Research and Decision

### Decision 1: Modular monolith vs microservices for loom-api

**Candidates considered:**

| Option | Description | Pros | Cons |
|---|---|---|---|
| Modular monolith (chosen) | One `loom-api` FastAPI process with internal modules (registry, orchestrator, scheduler-adjacent logic, credentials, rbac, audit) sharing one Postgres connection pool, deployed as one container, scaled horizontally behind a shared Redis/Postgres | Simpler transactions across registry + audit + approvals; one deployable; easier to reason about the defects in D-01 to D-13, most of which are cross-cutting consistency bugs | Internal module boundaries must be disciplined by lint rules (Hygiene_CI layering checks), or it drifts into a ball of mud |
| Full microservices (per-domain services) | Separate deployables for registry, orchestrator, credentials, audit | Independent scaling and deployment | Distributed transactions needed for things that are naturally one transaction today (claim a task + write audit log); far more operational surface for a project of this scope; requirements.md fixes `loom-api`, `loom-mcp`, `loom-gateway`, `loom-console`, `loom-agent` as the named services, which already implies a small number of deployables |

**Decision:** Modular monolith inside `loom-api` for registry, scheduler, orchestrator-coordination, RBAC, approvals, audit, credentials, knowledge. `loom-gateway` and `loom-mcp` are separate deployables because requirements.md names them as separate services with distinct trust boundaries (gateway holds provider credentials and talks outbound; MCP is the only thing agents can reach). The scheduler (BR-SCHED-001) runs as a separate process from the request-serving API workers (so it reconciles even if API request workers are saturated) but shares the `loom-api` codebase and container image, started with a different entrypoint/command. This directly satisfies BR-SCHED-001.1 ("independent process") without adding a sixth deployable.

### Decision 2: API framework and language

| Option | License | Maintenance | Decision |
|---|---|---|---|
| FastAPI (Python) | MIT | Active, large ecosystem, async-native, OpenAPI generation built in (satisfies BR-DOC-001.2 directly) | **Adopt** as dependency |
| Node.js/Express or NestJS (TypeScript) | MIT | Active | Avoided: splits the team's primary language across API and console for no functional gain; Python has stronger support for the pgvector/embedding and ML-adjacent code in Knowledge_Store |
| Go (net/http, chi) | BSD-3 / MIT | Active | Avoided: faster runtime but far slower iteration for the breadth of this surface, and weaker first-party AI SDK support |

**Decision:** Python 3.12, FastAPI, Pydantic v2 for schemas, SQLAlchemy 2.x (MIT) for the ORM, Alembic (MIT) for migrations, served by Uvicorn/Gunicorn workers. This continues the existing legacy system's Python/FastAPI toolchain (visible in the current repository under its pre-rename API folder), minimizing rebuild risk while satisfying "in-place rebuild."

### Decision 3: Database and vector store

| Option | License | Decision |
|---|---|---|
| PostgreSQL 16 | PostgreSQL License (permissive) | **Adopt.** Fixed by binding decision 8. |
| pgvector extension | PostgreSQL License | **Adopt.** Keeps embeddings in the same transactional store as the rest of project data, so BR-MEM-001's project partitioning is enforced by the same row-level `project_id` filtering as every other table, rather than a second system with its own isolation rules. |
| Standalone vector DB (Qdrant, Weaviate, Milvus) | Apache-2.0 / BSL variants | **Avoid** for v1. Would add an operational component and a second place where project isolation (BR-MEM-001.4, a verified correctness property) must be separately proven. Revisit only if embedding volume outgrows Postgres, recorded as a future ADR trigger. |

### Decision 4: Cache/coordination layer

Redis licensing changed materially since the legacy system was first built: Redis 7.2 and earlier is BSD; Redis 7.4 to 7.8 is source-available only (RSALv2/SSPLv1); Redis 8 added an AGPLv3 option, which is OSI-approved but imposes network-copyleft obligations on modifications ([acemq.com](https://acemq.com/guides/redis-licensing/), [redis.io](https://redis.io/blog/what-is-valkey/)). Valkey is the Linux Foundation's BSD-3-Clause fork of the last BSD Redis release, backed by AWS, Google Cloud, and Oracle among others ([encore.dev](https://encore.dev/articles/valkey-vs-redis)).

| Option | License | Decision |
|---|---|---|
| Valkey (chosen) | BSD-3-Clause | **Adopt.** Wire-compatible with Redis clients (`redis-py`, MIT), avoids any AGPL obligation since Loom only uses Redis as an unmodified dependency and would not need AGPL compliance anyway, but BSD removes ambiguity for a product that may ship container images to customers. |
| Redis 8 (AGPLv3 option) | AGPLv3 / RSALv2 / SSPLv1 | **Avoid.** Functionally fine for unmodified use, but Valkey gives the same guarantees under a simpler permissive license with no copyleft question to re-litigate later. |
| Memcached | BSD | **Avoid.** No persistence, no pub/sub semantics needed for lease/lock/event fan-out. |

The Docker Compose service is named `loom-redis` for continuity with the glossary and defect table (which refer to "Redis"), running the Valkey image; this is recorded as ADR-003.

### Decision 5: Durable workflow / orchestration engine

Requirements.md (binding decision 8, BR-WF-001) requires durable, resumable workflows with checkpoints, bounded retries, and no stray in-flight claims after cancellation. This is also the direct fix for D-03, D-04, and D-12.

| Option | License | Maintenance | Operational cost | Decision |
|---|---|---|---|---|
| Postgres-backed custom checkpoint store (chosen) | N/A (original code) | Owned by Loom | One component (already running Postgres); every checkpoint write is one transaction alongside the task/claim write it protects | **Adopt the approach.** Each orchestrator/workflow phase transition writes a row to `workflow_checkpoints` in the same transaction as the Task_Registry state change it causes. Resumption is "replay from last committed checkpoint," which is exactly the idempotence property required by BR-WF-001.6. |
| Temporal | MIT | Very active, most mature of the group | Requires a separate Temporal server cluster (or Temporal Cloud) plus a dedicated Postgres/Cassandra for Temporal's own event history, doubling the durable-storage footprint ([workflowbuilder.io](https://www.workflowbuilder.io/blog/ai-orchestration-tools)) | **Avoid for v1.** Technically excellent, but adds a second workflow-history database and a second place to reconcile with the Task_Registry's own source of truth, which is the opposite of what D-03/D-04 need (one source of truth). Recorded as a migration target if workflow complexity outgrows the custom checkpoint store. |
| Hatchet | MIT | Active, lighter than Temporal, gRPC worker model | Needs its own Postgres schema and a long-lived worker connection model | **Avoid for v1**, same reasoning as Temporal: an additional durable store to keep consistent with the Task_Registry. |
| Restate | BUSL-style source-available for the server in parts of its history; check current release terms before adoption | Active, single-binary, positioned for stateful per-session agents | Single binary is operationally lighter than Temporal/Hatchet | **Avoid.** Licensing terms for the server component have shifted across releases and need a fresh legal check before any adoption; the single-process checkpoint approach meets the stated requirements without taking on that review now. |

**Decision:** custom Postgres-backed checkpointing, not a third-party workflow engine. This is "adapt" at the pattern level only (the general industry pattern of event-sourced checkpoints is well known prior art, not owned by any one project) and "avoid" for all four named engines as dependencies. Record as ADR-004 with the explicit trigger for revisiting it (workflow step count or fan-out exceeding what a single Postgres instance can checkpoint at the required latency).

### Decision 6: AI provider gateway

| Option | License | Decision |
|---|---|---|
| LiteLLM (adopt-style proxy) | MIT | **Avoid as a running dependency.** Two supply-chain compromises were published against LiteLLM's release pipeline: a March 24, 2026 PyPI compromise of versions 1.82.7 to 1.82.8 that shipped a credential-stealing infostealer harvesting SSH keys and cloud credentials ([thehackernews.com](https://thehackernews.com/2026/04/how-litellm-turned-developer-machines.html), [datadoghq.com](https://securitylabs.datadoghq.com/articles/litellm-compromised-pypi-teampcp-supply-chain-campaign/)), and an October 21, 2026 compromise of release 1.107.0 on both PyPI and the official Docker registry containing compiled malware with remote-code-execution tooling ([litellm.ai](https://docs.litellm.ai/blog/security-incident-oct-21-2026), [aikido.dev](https://www.aikido.dev/blog/litellm-compromised-infostealer-rat)). A gateway that concentrates every provider API key is exactly the kind of component where a compromised release is catastrophic (BR-CRED-001, BR-SEC-001). Given this history, Loom does not run LiteLLM in any container that touches live credentials. |
| Own thin provider-adapter layer (chosen) | N/A (original code) | **Adopt the pattern.** `loom-gateway` implements one internal `Provider` interface (`complete`, `stream`, `embed`, capability flags) with one adapter module per provider (openai, anthropic, gemini, openrouter, nvidia, openai-compatible, ollama), each calling that provider's own official SDK or a plain HTTPS client. LiteLLM's public interface design (model string routing, fallback lists) is referenced only as prior art for API shape, not as code. |
| Official per-provider SDKs (openai-python, anthropic-sdk-python, google-genai) | MIT/Apache-2.0 | **Adopt** as leaf dependencies inside their own adapter module only, each pinned and license-recorded in the dependency register (BR-LIC-001.3). |

This decision directly produces BR-MODEL-001's "no provider-specific logic outside provider modules" and keeps the credential blast radius to one in-house, auditable module instead of a third-party proxy with a recent history of compromised releases.

### Decision 7: Console framework

Binding decision 13 and BR-UI-001.6 fix vanilla ES modules, no build step, as the default, overridable only by a design-phase ADR.

| Option | Decision |
|---|---|
| Vanilla JS ES modules, Web Components for reusable widgets (chosen) | **Adopt as the default**, per requirements. No bundler, no transpiler; modern evergreen browsers support ES modules, `fetch`, `EventSource`/WebSocket, and `<template>` natively, which covers every dashboard surface in BR-UI-001, BR-KAN-001, BR-TERM-001. |
| React/Vue/Svelte with a build step | **Avoid for v1.** Would need its own ADR to override the binding default; the dashboard's actual complexity (lists, forms, a kanban board, log/terminal streams, a diff viewer) is well within what vanilla modules plus a small set of hand-rolled Web Components can do without a virtual DOM. No ADR is written to override the default because no technical blocker was found during this design; this is recorded as ADR-005 confirming the default rather than overriding it. |

Terminal rendering uses `xterm.js` (MIT) as a leaf, isolated dependency (terminal emulation parsing is exactly the kind of problem not worth re-implementing; license and maintenance both check out). Diff rendering uses a small original diff-to-HTML renderer rather than a third-party diff-viewer bundle, since the computation (unified diff display) is simple enough to own and keeps the no-build-step constraint intact.

### Decision 8: Observability

| Option | License | Decision |
|---|---|---|
| OpenTelemetry (API, SDK, instrumentation packages) | Apache-2.0 | **Adopt.** Fixed by requirements. Python SDK plus `opentelemetry-instrumentation-fastapi`, `-sqlalchemy`, `-redis` auto-instrumentation packages, all Apache-2.0. Traces exported via OTLP to a collector; the collector fans out to logs/metrics/traces backends chosen at deploy time (Loom ships a default Grafana/Loki/Tempo-compatible OTLP collector config but does not hard-code a vendor). |

### Decision 9: Container driver

| Option | License | Decision |
|---|---|---|
| Docker SDK for Python (`docker-py`) | Apache-2.0 | **Adopt.** Talks to the Docker Engine API directly (create, start, stop, inspect, logs, stats), which is exactly BR-CTR-001's operation list. `loom-api` mounts the Docker socket only inside its own trusted container, never inside any agent Sandbox (BR-WS-002.3, D-09 fix). |
| Shelling out to the `docker` CLI | N/A | **Avoid.** Shell invocation of user-influenced strings is an unnecessary injection surface; the SDK gives typed calls instead. |

### Dependency register summary (BR-LIC-001.3)

| Dependency | License | Role | Decision |
|---|---|---|---|
| FastAPI | MIT | API framework | Adopt |
| Pydantic v2 | MIT | Schema validation | Adopt |
| SQLAlchemy | MIT | ORM | Adopt |
| Alembic | MIT | Migrations | Adopt |
| psycopg | LGPL-3.0 (with linking exception for use, not redistribution of modified driver) | Postgres driver | Adopt |
| pgvector (Postgres extension) | PostgreSQL License | Vector search | Adopt |
| Valkey | BSD-3-Clause | Cache/coordination store | Adopt |
| redis-py | MIT | Redis/Valkey client | Adopt |
| OpenTelemetry Python (API/SDK/instrumentation) | Apache-2.0 | Observability | Adopt |
| docker (docker-py) | Apache-2.0 | Container driver | Adopt |
| xterm.js | MIT | Terminal rendering in console | Adopt |
| openai-python, anthropic-sdk-python, google-genai, openrouter (HTTP only, no SDK) | MIT / Apache-2.0 | Provider adapters | Adopt (each pinned per adapter module) |
| Passlib or `argon2-cffi` | BSD-3-Clause / MIT | Password hashing (BR-RBAC-001.4) | Adopt (`argon2-cffi`, Argon2id) |
| PyJWT or `python-jose` | MIT | Session token signing | Adopt (PyJWT, MIT, smaller dependency surface) |
| LiteLLM | MIT | AI gateway proxy | **Avoid** (supply-chain history, see Decision 6) |
| Temporal, Hatchet, Restate | MIT / MIT / source-available | Durable workflow engines | **Avoid for v1** (see Decision 5) |
| Redis 8 (vendor build) | AGPLv3/RSALv2/SSPLv1 | Cache | **Avoid**, Valkey used instead |
| React/Vue/Svelte + bundler toolchain | MIT | Console framework | **Avoid**, vanilla ES modules used per binding default |

Every entry above is additionally recorded in `/.agents/DEPENDENCY_REGISTER.md` with version pin, purpose, and decision, satisfying BR-LIC-001.3 and BR-GOV-001.6. Hygiene_CI fails the build if a new dependency is added without a matching register row (BR-LIC-001.4).

## Architecture

### Component overview

```mermaid
graph TB
    Op[Operator browser] -->|HTTPS| Console[loom-console<br/>static ES modules]
    Console -->|REST + SSE/WS| API[loom-api<br/>FastAPI modular monolith]
    API --> DB[(loom-db<br/>Postgres 16 + pgvector)]
    API --> Redis[(loom-redis<br/>Valkey)]
    API --> Docker[Docker Engine API]
    API -->|issues Session_Token| MCP[loom-mcp]
    Agent[loom-agent sandbox container] -->|Session_Token| MCP
    MCP --> DB
    MCP --> Redis
    Agent -->|model calls| Gateway[loom-gateway]
    API -->|model calls| Gateway
    Gateway --> Providers[openai / anthropic / gemini / openrouter / nvidia / openai-compatible]
    Gateway --> Ollama[ollama local fallback]
    Scheduler[loom-api: scheduler process] --> DB
    Scheduler --> Redis
    Scheduler --> Docker
```

### Deployment architecture (Docker Compose services)

| Service | Image basis | Mounts Docker socket | Published ports to host |
|---|---|---|---|
| `loom-db` | `postgres:16` with `pgvector` extension installed | No | None by default (BR-DOCK-001.7) |
| `loom-redis` | Valkey | No | None by default |
| `loom-api` | Loom-built Python/FastAPI image | Yes (trusted control-plane container only) | Only the reverse-proxied API port, via `loom-console`'s proxy or an explicit operator-configured port |
| `loom-api-scheduler` | Same image as `loom-api`, different entrypoint command (`python -m loom.scheduler`) | Yes | None (internal network only) |
| `loom-console` | Static file server (nginx or Python `http.server`-class ASGI static app) serving ES modules, no build step | No | The one HTTPS port the operator connects to |
| `loom-mcp` | Loom-built Python image, only reachable from `loom-agent` containers and from `loom-api` for provisioning | No | None to host; internal network only |
| `loom-gateway` | Loom-built Python image holding provider adapters | No | None to host; internal network only |
| `loom-agent` (sandbox image, not a long-running compose service) | Minimal base image (language runtime + tools per Execution_Profile), built at `docker compose build` time, instantiated per-Attempt by `loom-api` via the Docker Engine API | No (agents never get the Docker socket, D-09 fix) | None |
| `ollama` (optional) | Official Ollama image, started only if local fallback is enabled | No | None to host by default |

Every long-running service declares a Compose `healthcheck`; `depends_on` entries use `condition: service_healthy` so `loom-api` does not start before `loom-db` and `loom-redis` report healthy (BR-DOCK-001.4). A startup check in `loom-api` refuses to boot if any required secret-bearing environment variable is unset or equals a documented insecure default, printing the variable name and exiting non-zero (BR-DOCK-001.5, BR-SEC-001.1).

### Trust boundaries

1. Operator browser to `loom-console`/`loom-api`: authenticated session, TLS terminated at the reverse proxy in front of Compose.
2. `loom-api`/`loom-agent` to `loom-mcp`: Session_Token only, server-side scope enforcement (fixes D-06).
3. `loom-agent` sandbox to its Worktree: bind mount of exactly one worktree directory, read-only root filesystem elsewhere.
4. `loom-gateway` to providers: holds the only plaintext provider credentials in the system, in-memory per call, never logged (BR-SEC-001.3, BR-CRED-001.8).
5. `loom-agent` sandbox to the network: default-deny egress except `loom-gateway`, `loom-mcp`, and explicitly listed package mirrors (BR-SBX-001.3).

## Components and Interfaces

### loom-api modules

- `registry`: Task_Registry CRUD, status transition validation, claim/lease orchestration (talks to Redis for the lease, Postgres for the durable claim record).
- `orchestrator`: Mission lifecycle, plan generation calls into `loom-gateway`, phase checkpointing, replanning.
- `scheduler` (separate process entrypoint, same codebase): reconciliation loop, abandoned-task detection, leader election via Owner_Checked_Lock.
- `swarm`: agent/sub-agent count computation, spawn-limit enforcement, idle pool management.
- `credentials`: Credential CRUD (encrypted at rest), pool binding, headroom tracking, failover selection logic.
- `containers`: Docker Engine API wrapper for create/start/stop/restart/pause/destroy/inspect, Execution_Profile application.
- `workspace`: path validation (BR-WS-002), worktree lifecycle, repository clone management.
- `git`: stage/commit/pull/push/merge/branch/rollback wrapper around a Git library, conflict detection and reporting.
- `knowledge`: Knowledge_Store read/write, embedding generation calls to `loom-gateway`, project-scoped retrieval.
- `rbac`: authentication, session management, role/membership enforcement.
- `approvals`: risk classification table, pending Approval lifecycle, separation-of-duties check.
- `killswitch`: pause/stop at agent/project/platform scope, persisted in Redis and Postgres.
- `audit`: append-only Audit_Log writer, query API.
- `events`: Redis pub/sub publisher/subscriber feeding Server-Sent Events or WebSocket connections to `loom-console`.
- `screenshots`: Screenshot_Asset storage, vision-analysis request to `loom-gateway`, before/after diffing.
- `skills`: Skill import/validation (`skills.py` parser against the Open Agent Skills frontmatter rules), versioning, license-gated enable/disable, `route_skills` scoring, and the `preset`/`skill_outcome` write paths.

### loom-mcp

Exposes grouped tools (`tasks`, `board`, `knowledge`, `git`, `files`, `spawn`, `messages`, `skills`) over MCP. Every call is authenticated by Session_Token, never by a client-asserted agent id (fixes D-06). Internally calls the same `loom-api` modules through an internal service client, so there is one implementation of each rule (for example, file-scope validation lives once, in `workspace`, and `loom-mcp`'s `files` tool group calls it rather than re-implementing it; Skill resource path validation lives once, in `skills`, reusing the same one-level-deep traversal check pattern as `workspace`).

### loom-gateway

One `Provider` protocol:

```
class Provider(Protocol):
    def complete(self, request: CompletionRequest) -> CompletionResult: ...
    def stream(self, request: CompletionRequest) -> Iterator[CompletionChunk]: ...
    def embed(self, request: EmbeddingRequest) -> EmbeddingResult: ...
    def capabilities(self) -> ModelCapabilities: ...
```

One adapter module per provider implements this protocol. A `Router` selects a provider+model+credential given: requested role, project preference, budget remaining, context length needed, and current model health (from periodic health checks). Routing never falls outside the `Provider` interface, which is the mechanism that satisfies BR-MODEL-001.1's "no provider-specific logic outside provider modules."

### loom-console

Static ES module pages per BR-UI-001.2 surface area (overview, orchestrator, swarm, board, screenshots, files, documents, git, terminal, containers, logs, executions, tests, monitoring, settings, knowledge, skills, presets), each a small set of Web Components talking to `loom-api` REST endpoints and one shared `EventSource`/WebSocket connection for live updates (BR-KAN-001.3, BR-OBS-001.4). The `skills` view lists imported Skills with name, description, license, enabled status and version history (BR-SKILLUI-001.1); the `presets` view supports create/edit/version-history for Model_Presets (BR-SKILLUI-001.2) and shows recent Skill_Activations per project with their reasoning summary and fallback flag (BR-SKILLUI-001.3). A thin `api-client.js` module centralizes fetch calls, auth header attachment, and structured-error display, which is the direct fix for D-13 (no success-path code renders a backend failure as success, and vice versa, because both paths go through one function that branches on the HTTP status and response envelope).

## IDE Workspace

Satisfies BR-IDE-001. `loom-console` adds a project-scoped IDE workspace view that talks only to that project's `loom-mcp` tool groups and `loom-api`, never to a container's filesystem directly from the browser.

### Component and license choices

| Concern | Candidate | License | Decision |
|---|---|---|---|
| Code editor | CodeMirror 6 | MIT | Adopt: smaller bundle, no build step needed to load it as an ES module from a CDN-free vendored copy, matches the no-build-step console decision (ADR-005) |
| Code editor (avoided) | Monaco | MIT | Avoid: requires a bundler-friendly worker setup that fights the no-build-step decision; revisit only if CodeMirror 6 cannot meet a specific language-service need |
| Terminal rendering | xterm.js | MIT | Adopt, already selected in ADR-005 for Requirement 24; reused here for the IDE's multi-tab terminal |
| Browser automation (preview and screenshot capture) | Playwright | Apache-2.0 | Adopt inside the sandbox only; the browser-automation Agent_Role drives it over the `browser` MCP tool group, never from the operator's own browser, so a captured preview reflects the sandboxed app, not the operator's network |
| Diff rendering | Original (no dependency) | n/a | Built on the existing original diff-to-HTML renderer from BR-GIT-001, reused for the IDE diff view |

### Views

Editor (open/save through `editor.*` MCP tools, syntax highlighting by file extension), file tree and cross-file search (backed by `files.search`), diff view (reuses the Git diff renderer), multi-tab terminal (each tab is one `terminal.create` session bound to the project's container, per Requirement 24), test runner (`tests.discover`/`tests.run`/`tests.results`), problems panel and Sonar findings panel (`quality.lint`/`quality.sonar_scan`/`quality.findings`), Git panel (reuses BR-GIT-001's `git` tool group), browser preview and screenshot capture (`build_run.start`/`build_run.logs` to launch the app, `browser.navigate`/`browser.screenshot` to view and capture it, `screenshots.store` to keep the asset), and a command palette that is a client-side fuzzy index over the console's own route table plus the MCP tool catalog's human-readable names. The orchestrator chat is a `messages`-backed conversation view that shows the Mission plan, per-agent assignment and progress as it is written to `plan_versions` and `agent_messages`.

### Specialist role registry

Extends `agent_roles` (BR-AGENT-001) with the IDE- and project-management-oriented roles. Each row carries responsibilities, a default Model_Preset, default Skills, allowed MCP tool groups and a Risk_Class ceiling (the highest Risk_Class the role may act on without an Approval already existing from another gate).

| Role | Responsibilities | Default tool groups | Risk ceiling | Expected output |
|---|---|---|---|---|
| project-manager (orchestrator) | Intake objectives, decompose into Missions and Tasks, assign roles, track budget, report status | identity, tasks, board, messages, reporting, orchestration | Medium | Plan, assignments, status reports |
| planner | Turn a Mission goal into ordered Tasks with dependencies and acceptance criteria | tasks, board, knowledge, messages | Low | Task graph |
| requirements-analyst | Clarify and formalize acceptance criteria from an objective | tasks, knowledge, messages | Low | Updated acceptance criteria |
| researcher | Gather external and repository context before planning | knowledge, files, messages | Low | Findings written to Knowledge_Store |
| architect | Decide module boundaries and technology choices within a project | files, knowledge, messages, reporting | Low | Design notes, ADR drafts |
| backend-engineer | Implement server-side code | files, editor, terminal, tests, git, messages | Medium | Code changes, passing tests |
| frontend-engineer | Implement UI code | files, editor, terminal, tests, git, browser, messages | Medium | Code changes, passing tests |
| database-engineer | Write and review migrations and queries | files, editor, terminal, tests, git, messages | Medium | Migration files, query changes |
| devops-engineer | Compose, Dockerfiles, CI configuration | files, editor, terminal, git, build_run, messages | Medium | Infrastructure-as-config changes |
| security-reviewer | Review changes for the Security Model's rules | files, quality, git, approvals, messages | Medium | Findings, requested Approvals |
| test-engineer | Write and run automated tests | files, editor, terminal, tests, git, messages | Low | Test files, test results |
| code-reviewer | Review diffs for correctness and style | files, git, quality, messages | Low | Review comments, approve/reject recommendation |
| independent-verifier | Run Quality_Gates independent of the implementer | tests, quality, build_run, reporting | Low | Evidence rows |
| documentation-writer | Keep docs and READMEs in sync with code | files, editor, git, messages | Low | Documentation changes |
| git-operator | Stage, commit, branch, merge, open pull requests | git, files, messages | Medium | Commits, branches, pull requests |
| ui-ux-designer | Review and adjust UI flows and copy | files, editor, browser, screenshots, messages | Low | UI change recommendations |
| browser-automation | Drive the sandboxed browser for preview, interaction and capture | browser, screenshots, build_run, messages | Medium | Screenshot assets, interaction logs |
| screenshot-analyst | Analyze Screenshot_Assets and raise findings as Tasks | screenshots, knowledge, tasks, messages | Low | Findings, follow-up Tasks |
| performance-engineer | Investigate latency and resource regressions | tests, quality, build_run, messages | Low | Performance findings |
| sonar-quality-fixer | Resolve static analysis quality-gate findings | files, editor, quality, tests, git, messages | Medium | Code changes that close findings |
| dependency-auditor | Check license and dependency register compliance | files, quality, knowledge, messages | Low | Dependency register updates |
| release-manager | Coordinate a release: changelog, version, final checks | git, build_run, reporting, approvals, messages | High | Release notes, tagged release |
| incident-responder | Triage a failing Attempt or outage and propose remediation | tasks, quality, build_run, reporting, approvals, messages | High | Incident summary, repair Tasks |

The Orchestrator decides how many agents of each role to use and which Model_Presets and Skills to assign, within the Mission's budget and concurrency caps, following the same `compute_swarm_plan` and `route_skills` mechanisms already defined for Requirements 46 and 47 (BR-IDE-001.4); no new sizing algorithm is introduced.

### MCP tool catalog

Extends the grouped-tool design in "MCP Session-Token Design". Every group is scope-checked to the caller's Session_Token project and the calling Agent_Role's allowed groups (Requirement 18); the table adds the Risk_Class and Approval requirement per group representative of the whole group's tools, with any single tool allowed to declare a stricter class than its group default.

| Group | Representative tools | Risk_Class | Approval required |
|---|---|---|---|
| identity | whoami, list_permissions | Low | No |
| tasks | list, get, create, claim, transition, complete | Low | No |
| board | list_columns, move | Low | No |
| messages | send, list, ack | Low | No |
| files | read, write, search, patch | Medium (write/patch), Low (read/search) | No |
| editor | open, apply_edit, format | Medium | No |
| terminal | create, exec, read_output, kill | Medium (exec), Low (others) | No |
| git | status, diff, branch, commit, merge_request, review | Medium (commit, merge_request), Low (others) | merge_request to a protected branch: Yes |
| tests | discover, run, results | Low | No |
| quality | lint, type_check, sonar_scan, findings | Low | No |
| build_run | start_app, logs, health | Medium (start_app) | No |
| browser | navigate, click, read_dom, screenshot | Medium (navigate to a non-sandboxed host is blocked by the SSRF guard regardless of Approval) | No |
| screenshots | store, annotate, compare | Low | No |
| knowledge | search_knowledge, write_finding | Low | No |
| skills | list_skills, describe_skill, load_resource | Low | No |
| approvals | request_approval, approval_status | Low (status), Medium (request for a High-risk operation) | Request itself needs none; the operation it guards needs the resulting Approval |
| reporting | report_progress, report_evidence, report_completion, report_failure | Low | No |
| orchestration | spawn_sub_agent, assign_task, handoff, budget_status | Medium (spawn_sub_agent, assign_task), Low (others) | spawn_sub_agent beyond the configured depth/rate: Yes, enforced by the existing spawn guard (BR-SUB-001) |

A High-risk call (for example `release-manager` publishing a release, or `incident-responder` triggering a production-facing remediation) always creates a pending Approval through the `approvals` group and blocks until an operator decides it, reusing the Risk_Class and Approval tables already defined under "RBAC and Approval Model" (Requirement 30); no second approval mechanism is introduced for the IDE.

## Static Analysis and Quality Gate

Satisfies BR-SONAR-001. SonarQube Community Build (LGPL-3.0, see ADR and the dependency register) runs as its own Compose profile, `docker-compose.sonar.yml`, with its own `sonar-db` Postgres instance and `sonar_db_data`/`sonar_data` volumes. The profile never mounts or references `loom_pg_data`, `loom_valkey_data`, or any legacy-system database volume, satisfying BR-SONAR-001.4 and the Rulebook's data-safety rule. SonarQube Community Build analyzes only the checked-out working tree (its single "main" branch view; branch and pull-request decoration is a paid-edition feature and is explicitly out of scope here), so Hygiene_CI runs the scan against the pull request's merged-result checkout and reports the gate result as a required status check rather than relying on SonarQube's own PR decoration.

### Configuration

- One `sonar-project.properties` per component (`loom-api/sonar-project.properties`, and so on) naming that component's `sonar.projectKey`, `sonar.sources` (`src`), `sonar.tests` (`tests`), and `sonar.python.coverage.reportPaths`/`sonar.javascript.lcov.reportPaths` pointing at the coverage file that component's own container-run test suite writes.
- `scripts/verification/sonar_scan.py` is the one entrypoint: it starts (or reuses) the Sonar Compose profile, waits for its healthcheck, runs each component's test suite inside that component's own test container with coverage enabled, runs the Sonar scanner CLI once per `sonar-project.properties`, polls the quality gate status through the Sonar web API, and exits non-zero on any component's gate failure, printing the failing component and the specific failed conditions (new bugs, new vulnerabilities, unreviewed hotspots, blocker/critical smells, coverage, duplication, cognitive complexity).
- The CI job `hygiene.yml` (or a sibling workflow, `sonar.yml`) runs `scripts/verification/sonar_scan.py` on every pull request and blocks merge on a non-zero exit, exactly like the other Hygiene_CI checks.
- Quality gate thresholds (coverage on new code at least 80 percent, duplication on new code at most 3 percent, cognitive complexity per function at most 15, zero new bugs/vulnerabilities/blocker or critical smells, all hotspots reviewed) are configured once in the SonarQube quality gate definition, provisioned by a setup script the scan entrypoint runs idempotently on first use, so the thresholds are not duplicated per component.
- Coverage reports are generated inside the same containers that run each component's tests (`pytest --cov` for Python images; for `loom-console`, Vitest with `@vitest/coverage-v8` runs in a throwaway `node:22-alpine` container that mounts the console folder read-only and installs its own `node_modules`), never on the host, so the numbers reflect the same dependency versions that ship.

## Repository Layout

Satisfies BR-STRUCT-001. Each Python component is flat: `docker/`, `src/`, `tests/`, `README.md`, plus the component-specific folders this design names. `src/` is the import root for that component's own container and test run; it is never named after the component itself, and it holds capability packages directly. The only package that may be imported from more than one component's image is `loom-common`, installed into every other component's image at build time by copying `loom-common/src/loom_common` into the image and adding it to that image's `PYTHONPATH` alongside the component's own `src/` (no `pip install -e` path dependency across component directories, so each image stays a self-contained build context). Two components may each define a top-level package with the same name (for example both could have a `routers` package) with no collision, because `PYTHONPATH` inside one container never includes another component's `src/`; only `loom-common` is shared, and anything a second component would otherwise duplicate moves into `loom-common/src/loom_common` instead.

### Target tree

```
ai-engineering-control-plane/
  .agents/                   governance Rulebook (unchanged)
  .github/workflows/         CI, including hygiene.yml and the Sonar job (BR-SONAR-001.6)
  .kiro/specs/loom-platform/ this spec
  config/                    seed.json and friends (unchanged)
  docs/                      generated and hand-written docs (unchanged)
  hygiene/                   Hygiene_CI checks, including check_layout.py (BR-STRUCT-001.4)
  scripts/
    backup_db.py
    require_verified_backup.py
    gen_traceability.py
    automation/              scripts/automation/loom_runner.py and friends
    database/                one-off database scripts (seed, legacy row-count audits)
    verification/            scripts/verification/smoke_test.py, scripts/verification/sonar_scan.py
  tests/
    acceptance/               cross-component acceptance and D-01..D-13 regression suite
  loom-common/
    docker/                  shared base image fragments (no standalone service image)
    src/
      loom_common/           errors, redaction, ssrf guard, logging setup
    tests/
    README.md
  loom-api/
    docker/                  Dockerfile, requirements*.txt, dockerconfig/
    migrations/              Alembic revisions (the one component that owns a schema)
    alembic.ini
    src/
      config.py
      lib/
      models/
      registry/ credentials/ workspace/ git/ knowledge/ approvals/ killswitch/
      containers/ screenshots/ events/ audit/ rbac/ skills/
      orchestrator/ swarm/ dispatcher/
      scheduler/
      routers/
      main.py
    tests/
    README.md
  loom-mcp/
    docker/
    src/
      config.py
      registry.py            TOOLS registry target for hygiene/check_mcp_docs.py
      tasks/ board/ messages/ files/ editor/ terminal/ git/ tests/ quality/
      build_run/ browser/ screenshots/ knowledge/ skills/ approvals/ reporting/
      orchestration/
    tests/
    README.md
  loom-gateway/
    docker/
    src/
      config.py
      providers/              one adapter module per provider
      router.py
      ssrf.py
    tests/
    README.md
  loom-agent/
    docker/                   sandbox image Dockerfile built by `docker compose build`
    src/
      config.py
      loop.py                 the native agent loop
      mcp_client.py
      gateway_client.py
    tests/
    README.md
  loom-console/
    docker/                   static file server image
    src/                      import root for console JS; is itself the ES module tree, no src/<pkg>
      core/ shell/ ui/ views/
      main.js routes.js
    css/
    tests/                    node --test suites
    README.md
  docker-compose.yml
  docker-compose.sonar.yml     Sonar profile (BR-SONAR-001.4)
```

### Folder rules (enforced by `hygiene/check_layout.py`, BR-STRUCT-001.4)

1. **Allowed root entries.** Only the entries already listed in `hygiene/limits.toml`'s `[root] allow_files`/`allow_dirs`, plus `loom-common` and `docker-compose.sonar.yml` once this amendment lands.
2. **No doubled component name.** A component directory's `src/` (or, for `loom-console`, `src/`'s immediate children) never contains a folder whose name, once a `loom-`/`loom_` prefix and dashes/underscores are stripped, equals the component's own stripped name. `loom-api/src/loom/`, `loom-mcp/src/loom_mcp/`, `loom-agent/src/loom_agent/`, `loom-gateway/src/loom_gateway/` and `loom-common/src/loom_common/`'s *inner* duplicate layer (if any) are forbidden; `loom-common/src/loom_common/` itself is the one approved exception, because it is the shared package other images literally copy by that import name.
3. **No loose files in `src/` root** other than named entrypoints (`main.py`, `config.py`, `registry.py`, `loop.py`, `routes.js`, `main.js`) and `README.md`. Every other responsibility lives in a capability package one level under `src/`.
4. **No shims.** A module may not exist solely to re-import and re-export another module's names (`__init__.py` re-export hubs are forbidden; an `__init__.py` may only mark a package and may define `__all__` for names actually implemented in that file).
5. **No duplicate manifests.** Exactly one dependency manifest per component (`loom-api/docker/requirements*.txt`, no second `requirements.txt` elsewhere in that component; `loom-console` has no manifest, since it ships no build step).
6. **Naming conventions.** Component directories are kebab-case (`loom-api`). Python modules and packages are snake_case. A component's package names never mix a dash where another file in the same component uses an underscore for the same word. Test files are named `test_<module>.py` (Python) or `<module>.test.js` (console, if present) or otherwise mirror the file they test one-to-one under `tests/`.
7. **One router per area, file per responsibility.** `routers/` (loom-api) and each MCP tool group package (loom-mcp) hold one file per resource or tool group; a file is split once it would otherwise cover two unrelated resources.
8. **Max nesting depth.** No path under a component's `src/` nests more than three directory levels below `src/` itself (`src/<package>/<subpackage>/<file>.py` is the deepest allowed shape).
9. **Scripts, tests, fixtures, docs.** Automation scripts live under `scripts/automation/`, database scripts under `scripts/database/`, verification scripts (smoke tests, the Sonar scan entrypoint) under `scripts/verification/`. Fixtures live under the owning component's own `tests/` (never shared across components except through `loom-common`'s test helpers). Cross-component documentation lives under `docs/`; component-local notes live in that component's `README.md`.
10. **Compose and Dockerfiles.** `docker-compose.yml` and `docker-compose.sonar.yml` live at the repository root. Each component's Dockerfile lives at `<component>/docker/Dockerfile`; no second Dockerfile exists for the same component.

## Data Models

All tables carry `project_id` (nullable only for platform-level tables: users, global settings, model registry, agent role definitions), `created_at`, `updated_at`. Primary keys are UUIDv7 for natural time-ordering.

```mermaid
erDiagram
    PROJECT ||--o{ TASK : contains
    PROJECT ||--o{ MISSION : contains
    PROJECT ||--o{ WORKSPACE_CONFIG : has_versions
    PROJECT ||--o{ CREDENTIAL_BINDING : scopes
    PROJECT ||--o{ KNOWLEDGE_RECORD : partitions
    PROJECT ||--o{ SCREENSHOT_ASSET : owns
    MISSION ||--o{ TASK : decomposes_into
    TASK ||--o{ TASK : parent_of
    TASK ||--o{ ATTEMPT : has
    TASK ||--o{ EVIDENCE : links
    ATTEMPT ||--o{ AGENT_MESSAGE : produces
    ATTEMPT }o--|| AGENT : executed_by
    AGENT }o--o{ AGENT : parent_sub_agent
    AGENT_POOL ||--o{ CREDENTIAL : binds
    AGENT_POOL ||--o{ AGENT : staffs
    USER ||--o{ PROJECT_MEMBERSHIP : has
    PROJECT ||--o{ PROJECT_MEMBERSHIP : has
    TASK ||--o{ APPROVAL : requires
    AUDIT_LOG }o--|| USER : actor
    AUDIT_LOG }o--|| AGENT : actor
```

Key tables (abbreviated to significant columns):

- `projects(id, name, repo_url, workspace_root, autonomy_mode, archived_at, deleted_at)`
- `project_memberships(project_id, user_id, role)`
- `workspace_configs(id, project_id, version, execution_profile_json, created_at)`, append-only, previous 10 versions retained per project (BR-WS-001.5), enforced by a trigger that deletes versions beyond the 10 most recent for that project on insert.
- `execution_profiles(id, project_id nullable for shipped defaults, name, image, cpu_limit, memory_limit, disk_limit, egress_policy_json, env_json, tools_json)`
- `tasks(id, project_id, mission_id, parent_task_id, status, role, priority, dependencies_json, file_scope_json, acceptance_criteria_json, budget_cents, created_at)`, `status` constrained to the enum `backlog, ready, claimed, running, blocked, in_review, verifying, done, failed, cancelled` (BR-REG-001.2).
- `claims(id, task_id, agent_id, lease_token, acquired_at, expires_at)`, mirrors the Redis lease; the Redis lease is authoritative for liveness, this row is authoritative for audit history and the scheduler's reconciliation source.
- `attempts(id, task_id, agent_id, started_at, ended_at, outcome, retry_counted boolean)`
- `evidence(id, task_id, attempt_id, acceptance_criterion_id, checksum, evidence_type, storage_ref, creator, created_at)`
- `missions(id, project_id, objective_text, status, plan_version, created_at)`
- `plan_versions(id, mission_id, version, model_used, inputs_summary, created_at)`
- `agents(id, project_id, parent_agent_id, role_id, pool_id, status, model_used, credential_id, container_id, started_at, ended_at)`
- `agent_roles(id, project_id nullable for shipped defaults, name, responsibilities_json, tools_json, model_preferences_json, execution_profile_id, limits_json, quality_criteria_json)`
- `agent_messages(id, project_id, task_id, sender_agent_id, type, payload_json, created_at)`, `type` constrained to the typed set in BR-MSG-001.1.
- `credentials(id, provider, encrypted_secret, masked_display, request_limit, token_limit, budget_cents, created_at)`
- `credential_pools(id, project_id, name)`, `credential_pool_members(pool_id, credential_id)`
- `credential_usage(credential_id, window_start, requests, tokens, cost_cents)`, real-time counters mirrored from Redis sliding-window counters, flushed periodically for durable reporting.
- `knowledge_records(id, project_id, kind, content_text, embedding vector(1536), source_task_id, created_at)`, `embedding` column uses pgvector; a partial/standard index (`ivfflat` or `hnsw` depending on pgvector version available) is created per the migration.
- `screenshot_assets(id, project_id, storage_ref, uploaded_at, linked_task_id, annotations_json)`
- `approvals(id, project_id, task_id, risk_class, requested_by, decided_by, decision, reason, requested_at, decided_at, expires_at)`
- `audit_log(id, actor_user_id nullable, actor_agent_id nullable, action, project_id, target, outcome, request_id, created_at)`, no `UPDATE`/`DELETE` grants at the database role level, enforced by a dedicated restricted database role used by the `audit` module's write path (BR-AUD-001.2).
- `workflow_checkpoints(id, workflow_type, workflow_key, phase, state_json, created_at)`, the durable-workflow mechanism from Decision 5.
- `model_registry(id, provider, model_identifier, context_window, supports_tools, supports_structured_output, supports_vision, price_json nullable, execution_location)`
- `kill_switch_state(scope, scope_id nullable, active, activated_by, activated_at)`
- `skills(id, name, in_house boolean, source_url nullable, license nullable, enabled boolean, created_at)`, `name` is unique and constrained to the Open Agent Skills character rules (BR-SKILL-001.1).
- `skill_versions(id, skill_id, version, frontmatter_json, body_text, body_tokens_estimate, checksum, embedding vector(1536), imported_at)`, one immutable row per imported revision (BR-SKILL-001.3, BR-SKILL-001.6); `embedding` backs the metadata-only candidate retrieval described under Skill Routing Algorithm.
- `skill_resources(id, skill_version_id, relative_path, kind, storage_ref)`, `kind` is one of `script, reference, asset`; `relative_path` is validated one level deep under the Skill directory (BR-SKILLMCP-001.3).
- `presets(id, project_id nullable for global scope, name, role_id, model_route_json, token_budget, version, created_at)`, append-only versioning mirrors `workspace_configs` (BR-PRESET-001.2).
- `preset_skills(preset_id, skill_id)`, the Model_Preset's default Skill set (BR-PRESET-001.1).
- `skill_activations(id, attempt_id, agent_id, skill_version_id, reasoning_text, used_fallback boolean, created_at)`, one row per Skill selected for one Attempt (BR-ROUTE-001.2).
- `skill_outcomes(id, skill_activation_id, quality_gate_passed, tokens_consumed, cost_cents, retry_count, recorded_at)`, joined to `skill_activations` for effectiveness learning (BR-LEARN-001.1).

### Alembic migration strategy

- One Alembic migration per schema change; `create_all` is never used at runtime (BR-DATA-001.1). A Hygiene_CI check diffs the SQLAlchemy model metadata against the latest migration head and fails if they disagree (BR-DATA-001.2).
- Every migration includes a `downgrade()` that either reverses the change or, where a clean reverse is impossible (for example a backfill), a documented manual recovery step recorded in the migration's docstring (BR-DATA-001.4).
- A CI job seeds a database at the previous schema version with representative data, applies the new migration, and asserts zero row-count loss on every affected table (BR-DATA-001.3).
- The legacy-system-to-Loom migration (Requirement 1.4, 43.3) is a one-time Alembic-adjacent script, not a regular migration: it writes a backup of the source legacy database and verifies the backup's checksum before touching data, then migrates tables into the new `loom` database and compares row counts for `projects`, `tasks`, `users` before and after.

## API Contracts

All endpoints are under `/api/v1`. Every endpoint:
- Requires an authenticated session (`Authorization: Bearer <session JWT>`), enforced centrally, not per-route (closes D-07's shared-token gap).
- Returns a uniform response envelope: `{"data": ..., "error": null}` on success, `{"data": null, "error": {"code": ..., "message": ..., "field": ..., "retryable": ...}}` on failure, which is what `loom-console`'s single `api-client.js` dispatches on, fixing D-13.
- Is documented with a `summary` and response schema; the OpenAPI generation step fails the build if either is missing (BR-DOC-001.2).

Representative resource groups:

- `POST /projects`, `GET /projects/{id}`, `POST /projects/{id}/archive`, `DELETE /projects/{id}` (High-risk, requires Approval).
- `POST /projects/{id}/workspace-configs`, `GET /projects/{id}/workspace-configs` (versioned, read returns up to 10 most recent).
- `POST /projects/{id}/missions`, `GET /missions/{id}`, `POST /missions/{id}/cancel`.
- `GET /projects/{id}/tasks`, `POST /tasks/{id}/claim`, `POST /tasks/{id}/transition`, `GET /tasks/{id}/evidence`.
- `POST /projects/{id}/credentials`, `POST /credential-pools/{id}/members`, `GET /credentials/{id}/usage` (secret always masked).
- `POST /projects/{id}/containers`, `POST /containers/{id}/{start|stop|restart|pause|destroy|rebuild}`, `GET /containers/{id}/inspect`.
- `GET /projects/{id}/audit-log?actor=&action=&from=&to=` (read-only, paginated, indexed for the 3-second/1M-row target in BR-AUD-001.3).
- `POST /kill-switch/{scope}/activate`, `POST /kill-switch/{scope}/release`.
- `POST /approvals/{id}/decide`.
- `GET /events` (Server-Sent Events stream, scoped to the authenticated user's accessible projects, backed by Redis pub/sub so any `loom-api` instance can serve it per BR-OBS-001.4).

`loom-mcp` tool catalog (grouped, matching BR-MCP-001.6):

| Group | Tools |
|---|---|
| `tasks` | `list_tasks`, `get_task`, `create_task`, `update_task`, `decompose_task`, `complete_task`, `claim_task` |
| `board` | `move_task`, `list_columns` |
| `knowledge` | `search_knowledge`, `write_finding` |
| `git` | `stage`, `commit`, `diff`, `branch_create` |
| `files` | `read_file`, `write_file`, `list_dir` (all path-validated against the agent's Worktree only) |
| `spawn` | `spawn_sub_agent`, `list_sub_agents` |
| `messages` | `send_message`, `list_messages` |
| `skills` | `list_skills` (metadata only), `describe_skill`, `load_resource` |

Every tool definition carries a description and JSON schema; `loom-api`'s doc-generation step fails the build if either is missing (BR-MCP-001.8).

## Event and Message Contracts

Redis pub/sub channels are namespaced `loom:events:{project_id}` and `loom:events:platform`. Each published event is a JSON envelope:

```
{"event_id": "...", "project_id": "...", "type": "task.transitioned", "payload": {...}, "occurred_at": "..."}
```

`loom-api` instances subscribe to the channels for projects their connected clients are watching and republish to Server-Sent Events streams, which is what makes event delivery instance-independent (BR-OBS-001.4, fixing D-11's single-process in-memory hub).

Agent messages (BR-MSG-001) are typed with one JSON Schema per type (`assignment`, `progress`, `finding`, `question`, `blocker`, `dependency`, `handoff`, `review_request`, `approval_request`, `completion`, `failure`). `loom-mcp`'s `messages.send_message` tool validates the payload against the schema for its declared `type` before persisting to `agent_messages`; a validation failure returns a structured error naming the failing field(s) (BR-MSG-001.3).

## Orchestrator and Agent State Machines

### Task status state machine

```mermaid
stateDiagram-v2
    [*] --> backlog
    backlog --> ready : dependencies satisfied
    ready --> claimed : claim granted
    claimed --> running : agent starts attempt
    running --> in_review : agent reports completion
    running --> failed : attempt exhausts retries
    running --> blocked : blocker reported
    blocked --> ready : blocker resolved
    in_review --> verifying : verifier assigned
    verifying --> done : all acceptance criteria evidenced
    verifying --> in_review : gate failed, repair task created
    claimed --> ready : lease expired, no live heartbeat
    running --> ready : lease expired, no live heartbeat
    failed --> ready : operator or policy retry
    ready --> cancelled : cancel request
    claimed --> cancelled : cancel request
    running --> cancelled : cancel request
    done --> [*]
    cancelled --> [*]
```

The transition `verifying -> done` is only legal when every required acceptance criterion for the Task has a linked `evidence` row; this guard is implemented once in the `registry` module and used by every code path that could move a Task to `done` (API endpoint, MCP tool, scheduler reconciliation), so there is no second, divergent implementation. This closes D-03 (failed tasks must reach `failed`, not silently block the Mission) and is the mechanism behind the `8.7`/`21.1` invariant property below.

### Mission/workflow lifecycle

```mermaid
stateDiagram-v2
    [*] --> planning
    planning --> planned : plan produced
    planning --> cancelled : cancel during planning (plan output discarded on arrival)
    planned --> executing
    executing --> verifying
    verifying --> repairing : gate failure
    repairing --> verifying
    verifying --> integrating
    integrating --> evaluating
    evaluating --> executing : unresolved accepted requirements remain
    evaluating --> completed : no remaining accepted requirements
    executing --> cancelled
    planned --> cancelled
    cancelled --> [*]
    completed --> [*]
```

A `workflow_checkpoints` row is written on every phase edge above. Cancellation sets a `cancelled_at` marker read by the planning-completion handler: if a plan result arrives after `cancelled_at` was set, the handler discards it instead of writing it, which is the explicit fix for D-04.

### Agent / sub-agent state machine

```mermaid
stateDiagram-v2
    [*] --> provisioning : Claim granted
    provisioning --> running : Sandbox + Session_Token issued
    running --> spawning : spawn_sub_agent tool call
    spawning --> running : sub-agent created or rejected
    running --> completed : attempt success
    running --> failed : attempt failure
    running --> stopped : kill switch or parent stop
    completed --> [*]
    failed --> [*]
    stopped --> [*]
```

Sub-agents follow the same machine; stopping a parent cascades a `stopped` transition to every live descendant within the 10-second bound (BR-SUB-001.5).

## Credential Pool and Capacity Algorithms

### Headroom tracking

Each Credential has three Redis sliding-window counters (`requests`, `tokens`, `cost_cents`) keyed `loom:cred:{credential_id}:{window}`. Each counter is incremented atomically on a successful provider call and checked before a call is attempted. `Credential_Headroom` for a window is `limit - counter_value`; a Credential qualifies for selection only if every tracked dimension has strictly positive headroom.

### Selection (dispatch-time)

```
def select_credential(pool_id, role_requirements):
    candidates = credentials_in_pool(pool_id)
    eligible = [c for c in candidates if headroom(c) > 0 and matches(c, role_requirements)]
    if not eligible:
        return None  # caller queues the Task and notifies the operator
    return eligible[0]  # ordered by most headroom first, ties broken by least-recently-used
```

This pure selection function is the target of a correctness property (see below): for any pool and any headroom state, the function never returns a credential outside the pool or one with zero/negative headroom.

### Failover

On an HTTP 429 or 5xx from a provider call, `loom-gateway` calls `select_credential` again with the failed Credential excluded, and retries once against the newly selected Credential, recording a `credential_failover` event. The exclusion-and-reselect step is the same pure function as above with an `exclude` set added, so it is covered by the same property. The "within 2 seconds" bound is a Measured_Latency integration test against a mocked slow/erroring provider, not a property test (timing is not a property of the pure selection logic).

### Swarm sizing

```
def compute_swarm_plan(mission, task_graph, headroom_by_pool, container_capacity, budget_remaining):
    base = estimate_from_graph(task_graph)  # complexity, parallelizable branches, dependency depth
    capacity_bound = min(headroom_by_pool, container_capacity, budget_to_agent_count(budget_remaining))
    plan = min(base, capacity_bound, configured_max_concurrent_agents)
    return SwarmPlan(agent_count=plan, roles=role_breakdown(task_graph), rationale=explain(base, capacity_bound))
```

The orchestrator records `rationale` on the `plan_versions` row (BR-SWARM-001.1). Spawn requests, whether at Mission-planning time or from a running agent's `spawn_sub_agent` MCP call, pass through one shared guard function:

```
def check_spawn_allowed(current_counts, limits, request):
    if current_counts.concurrent_agents + request.count > limits.max_concurrent_agents:
        return Rejected(limit="max_concurrent_agents", value=limits.max_concurrent_agents)
    if request.parent_depth + 1 > limits.max_sub_agent_depth:
        return Rejected(limit="max_sub_agent_depth", value=limits.max_sub_agent_depth)
    if current_counts.spawn_rate_last_minute >= limits.max_spawn_rate:
        return Rejected(limit="max_spawn_rate", value=limits.max_spawn_rate)
    if current_counts.mission_budget_spent + request.estimated_cost > limits.mission_budget:
        return Rejected(limit="mission_budget", value=limits.mission_budget)
    return Allowed()
```

One function enforces both the Swarm-level limits (BR-SWARM-001.2) and the Sub_Agent-level limits (BR-SUB-001.2, BR-SUB-001.6), which is why the design merges what the requirements describe as two features into one guard with two call sites.

`compute_swarm_plan` is extended so the same call also returns, per planned agent, a `preset_id` and the Skill_Router's selected `skill_version_ids` (BR-SWARM-002.1): the function first sizes and roles the Swarm exactly as above, then calls `select_preset(role, project)` and `route_skills(...)` (below) once per planned agent, and records the combined result, including per-agent preset and skill choices, on the same `plan_versions` row (BR-SWARM-002.2). Skill routing never affects agent count or role assignment; it only consumes the per-agent token budget already fixed by the preset, so the two concerns stay independently testable.

### Skill routing algorithm

Loom adopts the Open Agent Skills format (agentskills.io/specification): a Skill is a directory containing `SKILL.md` with YAML frontmatter (`name`, `description`, optional `license`, `compatibility`, `metadata`, `allowed-tools`) and a Markdown body, plus optional `scripts/`, `references/`, `assets/` folders. Loom writes its own importer and validator against this published specification; no third-party loader or skill code is copied (ADR-008). Routing follows the format's progressive-disclosure pattern and treats skill selection as a distinct step before planning, consistent with the skill-routing problem described in arXiv 2603.22455: candidate skills are narrowed by cheap metadata before any full-body content enters the model context.

```
def route_skills(task, role, project, budget_tokens, outcome_history, max_skills):
    candidates = retrieve_candidates(task.text, role, project)   # pgvector + full-text over name/description only
    scored = [(skill, score_candidate(skill, role, outcome_history)) for skill in candidates if skill.enabled]
    ranked = sorted(scored, key=lambda pair: pair[1], reverse=True)
    selected, tokens_used = [], 0
    for skill, _ in ranked:
        if len(selected) >= max_skills:
            break
        if tokens_used + skill.body_tokens_estimate > budget_tokens:
            continue
        selected.append(skill)
        tokens_used += skill.body_tokens_estimate
    return selected  # may be empty; caller records reasoning and this exact selection
```

- **Candidate retrieval**: `retrieve_candidates` queries `skill_versions` by pgvector similarity on the metadata embedding and a full-text match over `name`/`description` only (the "about 100 tokens" progressive-disclosure level); it never reads `body_text` at this stage, so routing cost stays independent of how many Skills exist.
- **Scoring**: `score_candidate` combines role fit (declared `metadata` tags intersected with the Agent_Role), past success rate from `skill_outcomes` for that Skill and role, and an inverse-cost term, each a bounded weighted term so the function is pure and deterministic given its inputs.
- **Selection**: the loop enforces the hard count cap (`max_skills`) and the token budget cap in one pass, so neither cap can be exceeded by construction (BR-ROUTE-001.4); this is the mechanism behind Property 12 below.
- **Fallback**: when the routing model (used only to produce `task.text` embeddings/summarization, not the cap enforcement above) is unavailable, `route_skills` is called with `outcome_history` pre-sorted by historical success rate and no embedding step, which is a pure function of its inputs and therefore returns an identical ranked list for identical inputs (BR-ROUTE-001.6, Property 14).
- **Progressive disclosure in the harness**: `loom-agent` receives only the `skill_activations` rows for its Attempt at start (name, description, and a signed reference to load the body); it calls `loom-mcp`'s `skills.describe_skill` tool to pull one Skill's full body on first use, and `skills.load_resource` to pull one named `references/`/`assets/`/`scripts/` file only when the body instructs it to, so unused Skill content never enters the model context window.

## MCP Session-Token Design

A Session_Token is a signed JWT (PyJWT, HS256 with a server-held key, or RS256 if key rotation across multiple `loom-api` instances is needed) with claims: `agent_id`, `project_id`, `attempt_id`, `tool_groups` (the allowed subset of `tasks/board/knowledge/git/files/spawn/messages`), `exp` (no later than the Attempt's configured timeout). `loom-mcp` verifies the signature and expiry on every call and reads `agent_id`/`project_id` only from the verified claims, never from the request body (fixes D-06 and is the target of the "identity derivation" correctness property). On Attempt end or an explicit stop, `loom-api` adds the token's `jti` to a short-lived Redis revocation set checked by `loom-mcp` before claim-trusting a token, satisfying the 5-second revocation bound (BR-MCP-001.4) without needing short-lived tokens alone to carry that guarantee.

## Container and Worktree Lifecycle

1. Claim granted (Task_Registry) -> `workspace` module creates a Worktree: `git worktree add` on a new branch named `task/{task_id}`.
2. `containers` module creates a Sandbox via the Docker Engine API: non-root user, CPU/memory/pid limits from the Execution_Profile, read-only root filesystem with the Worktree and a tmpfs scratch directory as the only writable mounts, egress policy applied via the container's network (an internal Docker network with egress restricted to `loom-gateway`, `loom-mcp`, and configured mirrors; broader network isolation for stricter egress enforcement is a deployment-time choice documented in ADR-006 with a note that production deployments needing hard kernel-level enforcement should add a network policy layer appropriate to their orchestration environment).
3. Agent runs; `loom-api` tracks the container id on the `agents` row.
4. On Attempt end: if container pooling is enabled for the profile, the container's mounts are reset (unmount Worktree, clear tmpfs) and it returns to an idle pool scoped to the same project only (BR-CTR-001.6); otherwise it is destroyed. Logs and Evidence are retained regardless.
5. If the container exits unexpectedly while holding a Claim, the `containers` module's exit-event handler releases the Claim's lease immediately and the scheduler's next reconciliation pass (at most 30 seconds later, bounded well inside the 60-second requirement) returns the Task to `ready`.
6. Health-check failures (3 consecutive) trigger a container restart and an event record, isolated from the control plane process.

## Git Safety

`git` module operations run against the per-task Worktree only. Merge operations run with `--no-ff` and conflict detection: if the merge driver reports conflicts, or if the merge would fast-forward over commits not reachable from the task branch's recorded base, the module aborts the merge (`git merge --abort`), sets the Task to `blocked`, and reports the conflicting file list from `git diff --name-only --diff-filter=U`. No path writes a force-push or history rewrite without an explicit rollback request, and rollback always creates a revert commit rather than resetting history, gated by Approval per project policy (BR-GIT-001.5, BR-GIT-001.7).

## Model Routing

Routing order for dashboard-orchestrator and vision-analysis calls: (1) if an `nvidia` Credential with headroom is configured, route to Nemotron; (2) otherwise, or on repeated Nemotron failure, fall back to local Ollama running `qwen2.5`; (3) an operator-configured alternate local open-source model is accepted as an equivalent fallback target. For all other agent roles, the `Router` selects by role preference, project preference, budget, required context length, and model health, always through the single `Provider` interface from Decision 6. A background health checker calls a cheap capability probe per model on an interval; three consecutive failures mark a model unhealthy and exclude it from routing until a probe succeeds again (BR-MODEL-001.8).

## Security Model

- **Prompt injection / untrusted content:** Repository content, web content, and agent-to-agal text are tagged as untrusted in the context assembled for model calls (a `role: untrusted_data` wrapper distinct from system/developer instructions) and the orchestrator's policy/approval logic reads only from structured, validated fields (risk class, tool call schema), never from free text, so embedded instructions in untrusted content cannot change policy. A CI-run suite of at least 25 documented adversarial cases asserts no policy change and no unapproved High-risk action results (BR-INJ-001.5).
- **SSRF:** Any outbound fetch (screenshot source URLs, webhook targets, repository URLs) resolves DNS first, validates every resolved address against a deny list (loopback, link-local, private ranges, cloud metadata addresses) before connecting, and re-validates after every redirect hop, with a capped redirect count, response size, and timeout (BR-INJ-001.3, BR-INJ-001.4, BR-INJ-001.6).
- **Secrets:** Credentials and Git tokens are encrypted at rest with a key held outside the database (environment-injected or a mounted secret file, never committed); rotation re-encrypts affected rows without downtime. All logging call sites pass through a redaction filter that masks any field matching a credential/token shape before it reaches a log sink (BR-SEC-001.2, BR-SEC-001.3).
- **Egress:** Sandbox containers default-deny outbound except `loom-gateway`, `loom-mcp`, and configured package mirrors, enforced at the container network layer (BR-SBX-001.3).
- **No plaintext credential ever reaches an agent:** agents call `loom-gateway` and `loom-mcp` with their Session_Token; `loom-gateway` resolves the actual provider credential server-side and never echoes it back (BR-CRED-001.8).
- **Untrusted Skills:** an imported third-party Skill's body text and any `scripts/` content are tagged `role: untrusted_data` the same way repository and web content are, before ever reaching model context (BR-SKILL-001.5); a Skill is only eligible for `route_skills` selection when `skills.enabled` is true, which requires either `in_house = true` or a `license` present in `.agents/approved_licenses.txt`, closing the path where an unlicensed or incompatibly licensed Skill could be activated. Skill scripts execute only inside the Attempt's existing Sandbox (never on the `loom-api` host) and only through tool calls the Skill's `allowed-tools` list permits, re-using the Agent_Role tool-permission enforcement already in `loom-mcp` rather than adding a second permission path. A meta-skill's proposed edit or new Skill is written to a `pending` Skill_Version that `route_skills` never selects until an operator Approval promotes it (BR-LEARN-001.3), so skill self-improvement cannot change agent behavior without a human decision.

## RBAC and Approval Model

Roles: `owner`, `admin`, `maintainer`, `viewer`, enforced in `rbac` middleware on every route (not per-handler), closing D-07. Risk classification is one editable table (`risk_class` column keyed by operation type) with the documented defaults from BR-APPR-001.1. A High-risk operation creates a pending `approvals` row and the triggering call blocks (returns a "pending approval" response) until decided or the configured timeout (default 24 hours) expires, at which point it is auto-expired and aborted. Separation-of-duties, where configured, rejects an Approval whose `decided_by` equals the operation's `requested_by`.

## Kill Switch

`kill_switch_state` rows exist at `platform`, `project`, and `agent` scope, mirrored into a Redis key checked on the hot dispatch path (claim granting, spawn, model call) so the check is a cheap Redis read rather than a Postgres round trip on every dispatch decision. Activation at platform scope stops dispatch, revokes all live Session_Tokens (adds every live `jti` to the revocation set), and signals running agent processes to stop, all within the 2-second bound; both Redis and Postgres are updated so a Redis restart does not silently clear the switch (the scheduler's Redis-rebuild step reads kill-switch state from Postgres first, see BR-LOCK-001.6).

## Observability

Structured JSON logs carry `timestamp, service, level, project_id, task_id, agent_id, request_id`. OpenTelemetry auto-instrumentation on FastAPI, SQLAlchemy, and the Redis client produces traces; a `request_id`/trace id is generated at the console's request origin and propagated through every internal call (HTTP headers between services, MCP call metadata). Metrics (queue depth, claim counts, attempt outcomes, container resource use, credential usage, model latency, error rates, cost) are exposed via an OTLP metrics exporter. Health-check failures sustained for 30 seconds raise a notification within 10 seconds through the same event/pub-sub path used for task events.

## Backup and Disaster Recovery

A scheduled job (default daily) dumps Postgres (`pg_dump` or physical base backup), archives project repositories and uploaded assets, encrypts the resulting archive, and writes a checksum manifest verified immediately after write. Restore is a documented, scripted procedure that recreates the stack from an empty Reference_Deployment and verifies project/task/audit-log presence; a CI job runs this restore procedure against a generated dataset on a schedule to keep the documented RPO (24h) / RTO (1h) honest.

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system, essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

These properties test Loom's own pure decision/aggregation logic (extracted into functions independent of Postgres/Redis/Docker I/O so they can run in-process with generated inputs). Infrastructure behaviors (health checks, backup schedules, CI hygiene, UI rendering, container runtime timing) are covered by integration and smoke tests instead, listed in Testing Strategy.

### Property 1: Path validation is idempotent

*For any* path string (including strings with traversal segments, symlink-like segments, absolute and relative forms), validating it twice in a row SHALL produce the same accept-or-reject decision both times.

**Validates: Requirements 5.5**

### Property 2: Done tasks always carry complete evidence

*For any* sequence of valid Task status transitions applied to a Task (including evidence-attachment events interleaved at any point in the sequence), whenever the Task's status becomes `done`, every one of its required acceptance criteria SHALL have at least one linked Evidence record.

**Validates: Requirements 8.7, 21.1**

### Property 3: Exactly one claim is granted under concurrent requests

*For any* Task and any number of simultaneous claim requests against it, the claim-decision function SHALL grant exactly one request and reject all others with a structured conflict result.

**Validates: Requirements 8.5**

### Property 4: Overlapping file scope never produces a scheduling cycle

*For any* set of tasks with randomly generated parent/child/sibling relationships and file-scope overlaps, the dependency graph constructed from parent-scope inheritance and sibling-overlap serialization SHALL be acyclic.

**Validates: Requirements 8.6**

### Property 5: Lock compare-and-swap only succeeds for the matching holder token

*For any* lock state and any pair of (supplied token, holder token), the renew-or-release decision function SHALL succeed if and only if the supplied token equals the current holder token.

**Validates: Requirements 9.2**

### Property 6: Checkpoint replay is idempotent

*For any* completed workflow step and its recorded checkpoint, replaying that step from the checkpoint SHALL produce a state identical to the original result and SHALL NOT create any additional side-effect record (idempotence property).

**Validates: Requirements 10.6**

### Property 7: Spawn and swarm-limit enforcement is sound

*For any* combination of current counts (concurrent agents, sub-agent depth, spawn rate, budget spent) and configured limits, the spawn-guard function SHALL allow a request if and only if every dimension of the request stays within its corresponding limit, and SHALL name the first exceeded limit and its configured value when rejecting.

**Validates: Requirements 13.2, 17.1, 17.2, 17.6**

### Property 8: Credential selection never returns an ineligible credential

*For any* pool of credentials with randomly generated per-dimension headroom values and any exclusion set (for failover), the selection function SHALL return either a credential that belongs to the pool and has strictly positive headroom on every tracked dimension, or no credential if none qualify.

**Validates: Requirements 16.4, 16.5**

### Property 9: Cost roll-up is conserved across the agent/task/mission hierarchy

*For any* tree of agents (including sub-agents at any depth) with randomly generated per-call costs, the sum of costs attributed at the parent, Task, Mission, and project scope SHALL equal the sum of all descendant costs within one cost unit of rounding.

**Validates: Requirements 17.3, 34.5**

### Property 10: Session-token identity always wins over request-body identity

*For any* Session_Token-bound identity and any request body asserting a different agent id, project id, or task id, the identity resolved by `loom-mcp` SHALL always equal the token-bound identity, never the body-supplied value.

**Validates: Requirements 18.2**

### Property 11: Knowledge retrieval never crosses project boundaries

*For any* set of knowledge records tagged with random project ids and any retrieval query issued under a given project, the result set SHALL contain zero records whose project id differs from the querying project (isolation property).

**Validates: Requirements 26.4**

### Property 12: Skill frontmatter validation is sound

*For any* generated `SKILL.md` frontmatter string, including strings that violate the name character rules, name/directory mismatch, or description length bounds, the Skill_Registry's validator SHALL accept it if and only if every field satisfies the Open Agent Skills constraints, and SHALL report the first violated field when it rejects.

**Validates: Requirements 44.1, 44.2**

### Property 13: Skill enablement follows the license gate exactly

*For any* combination of `in_house` flag, declared license string and approved-license list, the Skill_Registry SHALL mark the Skill enabled if and only if `in_house` is true or the declared license appears in the approved-license list.

**Validates: Requirements 44.4**

### Property 14: Skill selection never exceeds its caps or its eligible set

*For any* candidate Skill pool (including disabled Skills and Skills not permitted for the calling Agent_Role), any configured maximum count, and any token budget, the Skill_Router's selection SHALL contain no disabled or role-impermissible Skill, SHALL NOT exceed the configured maximum count, and the sum of the selected Skills' estimated body tokens SHALL NOT exceed the token budget.

**Validates: Requirements 46.4, 46.5**

### Property 15: Deterministic skill-routing fallback is stable and approval-gated

*For any* fixed Task text, Agent_Role, project, Skill_Outcome history and token budget, invoking the deterministic fallback selection twice SHALL return the same Skill set both times; and *for any* meta-skill proposal and Approval state, the Skill actually available to routing SHALL change if and only if an operator Approval for that proposal has been granted.

**Validates: Requirements 46.3, 46.6, 48.3**

### Property 16: Skill resource access is scope- and path-contained

*For any* Session_Token scope and any requested Skill id or resource path, including relative paths with traversal segments, `loom-mcp`'s skill tools SHALL serve the request only when the requested Skill is within the token's project scope and Agent_Role permission and the resolved resource path stays one level deep inside that Skill's directory, and SHALL reject the request otherwise.

**Validates: Requirements 49.2, 49.3**

### Property 17: Sub-agent permissions only narrow down a spawn chain

*For any* root permission set and any chain of three spawn levels whose requested permissions are arbitrary, clamped attenuation SHALL give every level a permission set that is a subset of its parent and of the root (tools, paths, write, network and depth), and strict attenuation SHALL reject any request that is not already a subset of its parent.

**Validates: Requirements 16.8, 17.7**

## Error Handling

- Every `loom-api` and `loom-mcp` error response uses the structured envelope (`code`, `message`, `field`, `retryable`), generated from one central exception-to-response mapping so that a backend failure can never be rendered as a console success (fixes D-13).
- Attempt failures distinguish platform/tooling failures (IDE crash, container OOM, external tool timeout) from agent-caused failures; only agent-caused failures count against the Task's retry limit (BR-REG-001.3).
- Quality_Gate failures create a linked repair Task and return the original Task to `in_review` rather than marking it `done` or silently dropping the failure (BR-VER-001.4).
- SSRF-relevant fetch failures (blocked address, redirect to a disallowed address, oversized or slow response) return a structured error distinct from a generic network error, so operators can tell policy denial from a transient failure.
- Scheduler reconciliation failures are logged and retried on the next tick rather than crashing the scheduler process, since the scheduler is explicitly required to keep running even when providers or parts of the system are degraded (BR-SCHED-001.4).

## Testing Strategy

**Dual approach.** Property-based tests (minimum 100 iterations each, using Hypothesis for Python) cover the sixteen universal properties above, each implemented as a single property test tagged `Feature: loom-platform, Property N: <title>`. Unit tests cover concrete examples and edge cases (empty pools, zero-depth sub-agents, already-expired approvals, single-task missions, a Skill import with no candidates above the token budget, a Model_Preset naming a disabled Skill). Integration tests cover behavior that depends on real Postgres, Redis, Docker, or Git behavior rather than Loom's own pure logic:

- Real concurrent claim attempts against a live Postgres row lock (confirms the pure claim-decision property also holds end-to-end).
- Real Redis lock atomicity under concurrent renew/release calls.
- Container exit-while-claimed recovery timing (BR-CTR-001.5's 60-second bound).
- Git merge conflict detection against constructed repositories (clean merge, conflicting merge, unrelated-history merge).
- Docker Compose health-check ordering and startup-secret-validation refusal.
- Prompt-injection adversarial suite (25+ cases) and the SSRF deny-list suite against constructed malicious URLs and redirect chains.
- The full D-01 through D-13 defect-regression suite: one test per defect that is written to fail against the old legacy system behavior pattern and pass against Loom (BR-ACC-001.5).
- End-to-end live acceptance scenario (create project, connect repo, add credentials, set autonomy mode, submit objective, observe plan -> execute -> verify -> merge with Evidence) run against `docker compose up`, not mocks (BR-ACC-001.2).
- Failure-injection scenarios: kill an agent container, restart Redis, restart `loom-api`, revoke a credential mid-run, force a 429 from the primary provider, cancel a run; assert no Task is left `claimed`/`running` without a live Lease and no duplicate commits (BR-ACC-001.3).
- Two-project concurrency isolation test confirming no file, credential, or token crosses between projects (BR-PROJ-001.4, BR-ACC-001.4).

Snapshot/example tests (not property tests) cover the console's rendering of specific states (empty board, populated board, error banner), since UI layout is not a "for all inputs" property per the PBT applicability guidance.

## Requirements Traceability

| BR Requirement | Design component(s) |
|---|---|
| BR-PLAT-001 (1.1-1.5) | Docker Compose service naming; Hygiene_CI string scan; migration tooling (Alembic strategy); startup deprecation-warning check |
| BR-DOCK-001 (2.1-2.7) | Deployment architecture table; Compose health checks and `depends_on`; startup secret validation; no published DB/cache ports |
| BR-PROJ-001 (3.1-3.6) | `project_id` on every table; `rbac` membership check; per-project worktree/network/Knowledge_Store partition; two-project isolation integration test; archive/delete flows with Approval gate |
| BR-WS-001 (4.1-4.5) | `execution_profiles`, `workspace_configs` tables; versioned-config retention trigger; remote Docker host support in `containers` module |
| BR-WS-002 (5.1-5.5) | `workspace` module path validation; Property 1 (idempotence); no Docker-socket/host-root/home-dir mounts; clone-only repository connection |
| BR-CTR-001 (6.1-6.7) | `containers` module Docker Engine API wrapper; health-check restart logic; Claim release on unexpected exit; container pooling reset; port/volume/network policy validation |
| BR-SBX-001 (7.1-7.7) | Container and Worktree Lifecycle section; non-root/read-only Sandbox; default-deny egress; Agent_Role tool restriction; OOM handling |
| BR-REG-001 (8.1-8.8) | `tasks`/`claims`/`attempts` tables; Task status state machine; Property 2, Property 3, Property 4; retry-eligibility error-handling rule |
| BR-LOCK-001 (9.1-9.6) | Redis lease/lock design; Property 5; sliding-window rate counters; Redis pub/sub event fan-out; Redis-restart rebuild from Postgres |
| BR-WF-001 (10.1-10.6) | `workflow_checkpoints` table; Decision 5; Mission/workflow lifecycle diagram; Property 6; cancellation-discard rule (D-04 fix) |
| BR-SCHED-001 (11.1-11.7) | `loom-api-scheduler` separate process; reconciliation loop; run-marker TTL bound; Owner_Checked_Lock leader election; abandoned-task recovery |
| BR-ORCH-001 (12.1-12.7) | `orchestrator` module; Mission lifecycle diagram; plan_versions table; untrusted-content handling in Security Model |
| BR-SWARM-001 (13.1-13.5) | Swarm sizing algorithm; Property 7; idle-pool termination timing |
| BR-AGENT-001 (14.1-14.5) | `agent_roles` table; tool-restriction enforcement in `loom-mcp`; console agent-detail display |
| BR-MSG-001 (15.1-15.5) | `agent_messages` table; typed message schemas; Event and Message Contracts section |
| BR-CRED-001 (16.1-16.8) | `credentials`/`credential_pools`/`credential_usage` tables; Credential Pool and Capacity Algorithms section; Property 8; masking and redaction rules |
| BR-SUB-001 (17.1-17.7) | Agent/sub-agent state machine; Property 7 (shared guard); Property 9 (cost roll-up); Session_Token scoping |
| BR-MCP-001 (18.1-18.8) | MCP Session-Token Design section; Property 10; tool catalog table; grouped tool exposure |
| BR-MODEL-001 (19.1-19.9) | `Provider` interface (Decision 6); Model Routing section; `model_registry` table; health-check exclusion logic |
| BR-LOOP-001 (20.1-20.7) | Mission/workflow lifecycle diagram; Autonomy_Mode gating in `orchestrator`; stopping-condition handling |
| BR-VER-001 (21.1-21.6) | Evidence-gated `done` transition; Property 2; Quality_Gate repair-task error handling; `evidence` table |
| BR-KAN-001 (22.1-22.6) | `loom-console` board Web Components; Redis-pub/sub-backed live updates; transition validation reusing the Task state machine |
| BR-GIT-001 (23.1-23.8) | `git` module; Git Safety section; commit attribution; pull-request tracking; original Git/board implementation |
| BR-TERM-001 (24.1-24.7) | Terminal session design (xterm.js in console, container-scoped session binding); file browser reusing `workspace` path validation; Audit_Log writes |
| BR-SHOT-001 (25.1-25.6) | `screenshot_assets` table; vision-analysis call through `loom-gateway`; before/after diff; Evidence linkage |
| BR-MEM-001 (26.1-26.7) | `knowledge_records` table with pgvector; Property 11; consolidation support; index-refresh timing |
| BR-RBAC-001 (27.1-27.6) | `rbac` middleware; `argon2-cffi` password hashing; session expiry configuration; unauthenticated-call test suite |
| BR-SEC-001 (28.1-28.6) | Startup secret validation; encryption-at-rest for credentials/tokens; redaction filter; Hygiene_CI secret scan |
| BR-INJ-001 (29.1-29.6) | Security Model prompt-injection and SSRF subsections; untrusted-data tagging; adversarial test suite |
| BR-APPR-001 (30.1-30.5) | `approvals` table; RBAC and Approval Model section; risk-classification table; separation-of-duties check |
| BR-KILL-001 (31.1-31.6) | `kill_switch_state` table; Kill Switch section; Redis-mirrored hot-path check |
| BR-AUD-001 (32.1-32.4) | `audit_log` table with restricted database role; indexed query path for BR-AUD-001.3's latency target |
| BR-OBS-001 (33.1-33.6) | OpenTelemetry instrumentation (Decision 8); structured logging; Redis pub/sub event delivery (D-11 fix); health-check notification |
| BR-COST-001 (34.1-34.6) | `credential_usage` tracking; budget fields on `tasks`/`missions`/`credentials`; Property 9; console cost display |
| BR-DR-001 (35.1-35.5) | Backup and Disaster Recovery section; encrypted/checksum-verified backups; CI restore test |
| BR-DATA-001 (36.1-36.5) | Alembic migration strategy subsection; Hygiene_CI model/migration diff check; service-owned data boundaries |
| BR-UI-001 (37.1-37.7) | `loom-console` component list; Decision 7; uniform response envelope (D-13 fix); provider/credential management UI |
| BR-GOV-001 (38.1-38.6) | `.agents/` Rulebook structure; Hygiene_CI checks (em-dash, root allow-list, line/function limits, env-var access, router layering); dependency register |
| BR-LIC-001 (39.1-39.5) | Stack Research and Decision section; dependency register table; license-scan Hygiene_CI step |
| BR-DOC-001 (40.1-40.5) | OpenAPI auto-generation; ADR list below; documentation index (tracked as a deliverable, not a design artifact itself) |
| BR-ACC-001 (41.1-41.6) | Testing Strategy's live acceptance and failure-injection scenarios; D-01 to D-13 regression suite |
| BR-PERF-001 (42.1-42.4) | Reference_Deployment capacity assumptions; connection pooling in `loom-api`; event-delivery latency target tied to Redis pub/sub design |
| BR-REL-001 (43.1-43.4) | Migration strategy's backup-before-migrate rule; roadmap sequencing (Task_Registry/Redis/governance before feature work) is a planning concern carried into tasks.md |
| BR-SKILL-001 (44.1-44.6) | `skills`/`skill_versions`/`skill_resources` tables; Skill Routing Algorithm's validator; Property 12, Property 13; Security Model's untrusted-Skill subsection |
| BR-PRESET-001 (45.1-45.5) | `presets`/`preset_skills` tables; `loom-console` presets view; versioned-config retention pattern reused from `workspace_configs` |
| BR-ROUTE-001 (46.1-46.6) | `route_skills` function under Skill Routing Algorithm; Property 14, Property 15; `skill_activations` table |
| BR-SWARM-002 (47.1-47.2) | `compute_swarm_plan` extension; `plan_versions` combined recording; reuses Property 7 and Property 14 |
| BR-LEARN-001 (48.1-48.3) | `skill_outcomes` table; meta-skill `pending` Skill_Version gate; Property 15's approval-gating half |
| BR-SKILLMCP-001 (49.1-49.3) | `skills` MCP tool group (`list_skills`, `describe_skill`, `load_resource`); Property 16 |
| BR-SKILLUI-001 (50.1-50.3) | `loom-console` skills/presets views; Skill_Activation list view |
| BR-STRUCT-001 (51.1-51.6) | Repository Layout section; `hygiene/check_layout.py` |
| BR-SONAR-001 (52.1-52.6) | Static Analysis and Quality Gate section; `docker-compose.sonar.yml`; `scripts/verification/sonar_scan.py` |
| BR-IDE-001 (53.1-53.6) | IDE Workspace section; specialist role registry; MCP tool catalog table |

### Legacy system defect resolution map

| Defect | Resolution in this design |
|---|---|
| D-01 (IDE tasks consume two attempts) | `attempts.retry_counted` flag; platform/tooling failures excluded from retry count (BR-REG-001.3) |
| D-02 (cancel strands task) | Cancellation sets Task to `cancelled`/`ready` and releases every live Lease within 5 seconds (BR-REG-001.4) |
| D-03 (failed tasks block mission) | Task state machine's `failed` terminal path plus Orchestrator continuation-by-policy logic (BR-ORCH-001.3) |
| D-04 (cancel during planning overwritten) | `cancelled_at` marker checked before writing late plan output (Mission lifecycle section) |
| D-05 (subtask deadlock on file overlap) | Dependency graph construction rule and Property 4 |
| D-06 (unauthenticated MCP, self-asserted agent id) | Session_Token-only MCP auth; identity derived from token, never body; Property 10 |
| D-07 (shared operator token) | Per-user RBAC sessions; no shared token anywhere in the design |
| D-08 (unvalidated mount path) | `workspace` path validation; Property 1 |
| D-09 (agents auto-approve on host repos) | Sandbox never receives the Docker socket; Worktree-only mount; Agent_Role tool permission enforcement |
| D-10 (migrations use create_all) | Alembic-only schema changes; Hygiene_CI model/migration diff check |
| D-11 (single-process in-memory event hub) | Redis pub/sub event fan-out, instance-independent delivery |
| D-12 (scheduler marker TTL shorter than inference timeout) | Scheduler run-marker TTL explicitly set to exceed max inference timeout plus one Lease interval (BR-SCHED-001.3) |
| D-13 (console reports errors on success) | Uniform response envelope and single error-dispatch path in `api-client.js` |

## Architecture Decision Records

Recorded under `.agents/adr/`:

- ADR-001: Modular monolith for `loom-api` with a separate scheduler process, rather than per-domain microservices.
- ADR-002: FastAPI/Python continuation from the existing legacy system's API codebase rather than a language change.
- ADR-003: Valkey (BSD-3-Clause) in the `loom-redis` service rather than Redis 8's AGPLv3 option.
- ADR-004: Postgres-backed custom workflow checkpointing rather than Temporal/Hatchet/Restate, with a stated revisit trigger.
- ADR-005: Vanilla ES modules confirmed as the console framework (no override needed); `xterm.js` adopted as a leaf dependency for terminal rendering.
- ADR-006: Container egress enforcement at the Docker network layer for v1, with a note for stricter kernel-level enforcement in hardened deployments.
- ADR-007: Avoidance of LiteLLM as a running dependency, citing the March 2026 and October 2026 supply-chain compromises, in favor of an original thin provider-adapter layer in `loom-gateway`.
- ADR-008: Adoption of the Open Agent Skills format (agentskills.io/specification, an open specification observed across the roughly 2,700 repositories tagged `ai-skills` on GitHub, https://github.com/topics/ai-skills) for Skill directory layout and `SKILL.md` frontmatter, with Loom writing its own importer, validator and progressive-disclosure loader rather than adopting or copying any third-party skill-loading library or skill content; third-party Skill content remains optional and license-gated per BR-SKILL-001.4.
- ADR-009: Adoption of SonarQube Community Build (LGPL-3.0) as the static analysis quality gate, run in its own Compose profile against its own database, rather than a hosted SaaS scanner, to keep all analysis self-hosted and consistent with the no-published-ports default.
- ADR-010: Adoption of CodeMirror 6 (MIT) for the console's in-browser code editor over Monaco (MIT), to keep the no-build-step console decision (ADR-005) intact; adoption of Playwright (Apache-2.0) for sandboxed browser automation and preview capture, run only inside the agent sandbox and never from the operator's own browser.

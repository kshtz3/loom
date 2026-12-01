# Roadmap

Owning milestone: M1

Milestones M0 to M10 are ordered so that the task registry, Redis coordination and governance CI exist before any feature that runs as a registry task (Requirement 43.2). Every milestone that changes persistent data rolls back to the verified pre-migration backup (Requirement 43.4). For the Phase 0 reality audit and consolidation sequence, see [IMPLEMENTATION_AUDIT.md](IMPLEMENTATION_AUDIT.md), [ARCHITECTURE_GAPS.md](ARCHITECTURE_GAPS.md), and [CONSOLIDATION_PLAN.md](CONSOLIDATION_PLAN.md). Back to the [index](INDEX.md).

## M0 Governance and safety net

- **Objectives:** Make every later change safe, reviewable and reversible.
- **Scope:** Verified backup tooling, Hygiene_CI checks, the `.agents/` rulebook, supply-chain policy, pull-request workflow.
- **Prerequisites:** None.
- **Deliverables:** Backup and verified-marker scripts, `hygiene/` checks and `limits.toml`, `.agents/` files, `hygiene.yml` workflow.
- **Acceptance criteria:** All hygiene checks pass on the repository; a backup is written and its checksum verified.
- **Risks:** Overly strict checks block work; limits live in one file so they can be tuned.
- **Rollback strategy:** No persistent data changes. Revert the commits.
- **Definition of done:** CI runs on pull requests and the existing backups are untouched.

## M1 Product definition

- **Objectives:** Agree what Loom is, for whom, and how completeness is judged.
- **Scope:** Documentation index, roadmap, traceability matrix, defect regression skeletons, acceptance evidence recorder.
- **Prerequisites:** M0.
- **Deliverables:** `docs/` pages, `hygiene/check_docs_index.py`, `scripts/gen_traceability.py`, `tests/acceptance/` skeletons.
- **Acceptance criteria:** The docs index check passes; every requirement maps to at least one task.
- **Risks:** Stub pages stay stale; each stub names its owning milestone to prevent that.
- **Rollback strategy:** No persistent data changes. Revert the commits.
- **Definition of done:** Index, roadmap and traceability matrix are generated and checked in CI.

## M2 Technical definition and ADRs

- **Objectives:** Record each stack and architecture decision before building on it.
- **Scope:** ADR-001 to ADR-007, ADR presence check, dependency register, route and MCP documentation checks.
- **Prerequisites:** M1.
- **Deliverables:** `.agents/adr/`, `hygiene/check_adr.py`, populated dependency register, OpenAPI and MCP checks.
- **Acceptance criteria:** Each ADR states context, decision, alternatives, license notes and a revisit trigger.
- **Risks:** Decisions made without evidence; each ADR carries a revisit trigger.
- **Rollback strategy:** No persistent data changes. Revert the commits.
- **Definition of done:** All ADR and dependency checks pass in CI.

## M3 Platform foundation

- **Objectives:** Rename to Loom and stand up the base services, auth and audit.
- **Scope:** Rename, Docker base, config validation, error envelope, baseline migration, legacy migration tool, auth, audit, credentials, event bus, projects.
- **Prerequisites:** M2 and a verified backup.
- **Deliverables:** Renamed services, `docker-compose.yml`, migration `0001_loom_baseline`, new `loom_*` volumes.
- **Acceptance criteria:** `docker compose up` reaches healthy; legacy row counts match after migration.
- **Risks:** Data loss during migration; mitigated by refusing to run without a verified backup and by writing only to new volumes.
- **Rollback strategy:** Stop the new stack and restore the verified pre-migration backup. The old volume is never modified.
- **Definition of done:** Auth, audit and project isolation tests pass on the live stack.

## M4 Task registry, scheduler, leases, checkpoints, kill switch, approvals

- **Objectives:** Make task execution durable, exclusive and stoppable.
- **Scope:** Registry schema, evidence-gated transitions, Valkey leases, claims, checkpoints, kill switch, approvals, scheduler.
- **Prerequisites:** M3.
- **Deliverables:** Migration `0002_registry`, registry module, scheduler process, task routers.
- **Acceptance criteria:** Exactly one concurrent claim wins; the scheduler reclaims expired leases; the kill switch fails closed.
- **Risks:** Lease and lock races; covered by owner-checked scripts and property tests.
- **Rollback strategy:** Downgrade migration `0002_registry` or restore the verified backup.
- **Definition of done:** Registry integration tests pass against live Postgres and Valkey.

## M5 AI provider layer, cost, Nemotron-first router with Ollama fallback

- **Objectives:** Route model calls across providers with budgets and failover.
- **Scope:** Gateway, provider adapters, SSRF guard, model router, cost metering, failover, server-side credential resolution.
- **Prerequisites:** M3 and M4.
- **Deliverables:** `loom-gateway`, migration `0003_model_registry`, router and budget modules.
- **Acceptance criteria:** Failover on 429 within 2 seconds; the stack works offline with only Ollama.
- **Risks:** Provider API drift; adapters are isolated modules.
- **Rollback strategy:** Downgrade migration `0003_model_registry` or restore the verified backup.
- **Definition of done:** Gateway integration tests pass.

## M6 Execution sandbox, worktrees, container manager, native agent harness

- **Objectives:** Run agent work in isolated, hardened sandboxes.
- **Scope:** Path validation, execution profiles, worktrees, container manager, sandbox hardening, agent harness, dispatcher.
- **Prerequisites:** M4 and M5.
- **Deliverables:** `loom-agent`, sandbox image, migration `0004_workspace`.
- **Acceptance criteria:** No file readable across sandboxes; no Docker socket in any sandbox.
- **Risks:** Sandbox escape; mitigated by non-root, read-only filesystem and default-deny egress.
- **Rollback strategy:** Downgrade migration `0004_workspace`, destroy sandboxes, restore the verified backup if needed.
- **Definition of done:** Sandbox integration tests pass.

## M7 Scoped-session MCP, credential-segregated pools, sub-agents, hierarchical orchestrator, independent verification

- **Objectives:** Let agents coordinate through scoped tools with independent verification.
- **Scope:** Agent and mission schema, MCP server, sub-agents, hierarchical orchestrator, verification.
- **Prerequisites:** M6.
- **Deliverables:** Migration `0005_agents`, `loom-mcp`, orchestrator modules.
- **Acceptance criteria:** An agent cannot use a tool outside its role; verification is done by a different agent than the author.
- **Risks:** Runaway agent trees; bounded by budgets and quotas.
- **Rollback strategy:** Downgrade migration `0005_agents` or restore the verified backup.
- **Definition of done:** MCP and orchestration tests pass on the live stack.

## M8 Dashboard

- **Objectives:** Give operators a live view and control of the platform.
- **Scope:** Console shell, global and project dashboards, Kanban, Git, terminal and files, screenshots.
- **Prerequisites:** M4 and M7.
- **Deliverables:** `loom-console` views using static ES modules with no build step.
- **Acceptance criteria:** Live events reach the console with p95 delay under 2 seconds with 50 clients.
- **Risks:** Event fan-out load; events go through the shared Valkey bus.
- **Rollback strategy:** Redeploy the previous console image. No persistent data changes.
- **Definition of done:** Console unit tests and live view checks pass.

## M9 Autonomous lifecycle loop and knowledge memory

- **Objectives:** Close the loop from objective to merged result with project memory.
- **Scope:** Knowledge store, lifecycle loop, planning, retrospectives.
- **Prerequisites:** M7 and M8.
- **Deliverables:** Migration `0008_knowledge`, knowledge and lifecycle modules.
- **Acceptance criteria:** Retrieval is always filtered by project; the loop completes an objective end to end.
- **Risks:** Cross-project memory leakage; retrieval filters by the caller's project.
- **Rollback strategy:** Downgrade migration `0008_knowledge` or restore the verified backup.
- **Definition of done:** Lifecycle and knowledge tests pass.

## M10 Hardening, security, observability, backup and DR, live acceptance, final recommendation

- **Objectives:** Prove the platform on the running system and prepare release.
- **Scope:** Observability, security review, backup and disaster recovery, live acceptance suite, defect tests D-01 to D-13.
- **Prerequisites:** M0 to M9.
- **Deliverables:** Telemetry, runbooks, `acceptance-evidence/` records, final recommendation.
- **Acceptance criteria:** The acceptance suite passes on the Reference_Deployment and records Evidence.
- **Risks:** Late-found defects; the acceptance suite runs at every milestone gate.
- **Rollback strategy:** Restore the verified pre-migration backup and redeploy the previous release.
- **Definition of done:** Every requirement has passing live acceptance evidence.

## Post-M10 and Retired Milestones

- **M8-M10 Consolidation Decisions:** Guided by [IMPLEMENTATION_AUDIT.md](IMPLEMENTATION_AUDIT.md), [ARCHITECTURE_GAPS.md](ARCHITECTURE_GAPS.md), and [CONSOLIDATION_PLAN.md](CONSOLIDATION_PLAN.md), frontend delivery follows [ADR-010](../.agents/adr/ADR-010-frontend-stack-consolidation.md) (React + TypeScript + Vite + `fetch()`-based authenticated SSE), container/daemon isolation follows [ADR-012](../.agents/adr/ADR-012-credential-scoped-execution-cells-and-cetusguard.md) (Credential-Scoped Execution Cells + `CetusGuard`), and external access follows [ADR-011](../.agents/adr/ADR-011-zero-external-ide-mcp-only.md).
- **M11 Multi-Workspace Parallel Orchestration, Worktree Isolation and Conflict Resolution:** Planned in `.kiro/specs/loom-platform/tasks.md` with serialized Rebase-and-Verify Merge Queue and Single-Writer DB Schema Lock.
- **M12 Deep IDE Intelligence (RETIRED per ADR-011):** Permanently retired. All external IDE integrations, LSP/DAP bridges, and browser IDE editors are removed in favor of Streamable HTTP `loom-mcp` and read-only Artifact & Diff Inspection in Loom Console.
- **M13 Semantic Codebase Graph, Smart Multi-Provider Routing and Self-Healing CI:** Planned in `.kiro/specs/loom-platform/tasks.md`.
- **M14 Signed Plugin Ecosystem, Governance Exports and Multi-Node Runner Federation:** Planned in `.kiro/specs/loom-platform/tasks.md`.

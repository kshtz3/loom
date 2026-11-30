# Loom Agent Index

Every human and every automated agent must read this directory before changing anything in the repository. All agent-related files live in `.agents/`. There is no `.labour` folder and none may be created.

## Documents

| Document | Purpose | Priority |
|---|---|---|
| [RULES.md](RULES.md) | Non-negotiable rules for formatting, configuration, data access, security, size limits, folder structure and the SonarQube gate | P0 |
| [DO_AND_DONT.md](DO_AND_DONT.md) | Short catalogue of what to do and what to avoid, by area | P0 |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Services, flat component layout and import layering rules | P1 |
| [ORCHESTRATION_PLAN.md](ORCHESTRATION_PLAN.md) | Agent roles, RACI and directory ownership | P1 |
| [SCM_AND_RELEASE.md](SCM_AND_RELEASE.md) | Branching, commits, versioning, changelog and release steps | P0 |
| [WORKFLOWS.md](WORKFLOWS.md) | Task, review, migration and incident workflows | P2 |
| [STACK_ANALYSIS.md](STACK_ANALYSIS.md) | Chosen stack, alternatives and adopt, adapt or avoid decisions | P1 |
| [DEPENDENCY_REGISTER.md](DEPENDENCY_REGISTER.md) | One row per direct dependency, with license and decision | P0 |
| [approved_licenses.txt](approved_licenses.txt) | License identifiers the license scan accepts | P0 |

Architecture Decision Records live in `.agents/adr/` (created in milestone M2).

## Originality and licensing

Loom code is written originally. Open-source projects are inspiration only: study their ideas, then write our own implementation. Never paste, translate or closely paraphrase code from another project. OneDev is a benchmark for comparison in documentation only. Loom declares no dependency on it and never will.

## Folder structure and static analysis

Every component is flat: `docker/`, `src/`, `tests/`, `README.md`. `src/` is the import root and holds capability packages directly. `hygiene/check_layout.py` enforces the shape (RULES.md section 12, limits in `[layout]` of `hygiene/limits.toml`). Code must also pass the SonarQube quality gate (RULES.md section 13).

## Operating protocol

1. Read RULES.md and the document that owns the area you are changing.
2. Check the task scope. Edit only files in the directories your role owns (see ORCHESTRATION_PLAN.md).
3. Make small, atomic changes. One task at a time.
4. Update the documentation that your change makes stale, in the same change.
5. Run the hygiene checks and the relevant tests before reporting completion.

## Project identity

- Project: Loom, a control plane and multi-workspace IDE that coordinates AI engineering agents on software projects.
- Services: `loom-api`, `loom-mcp`, `loom-gateway`, `loom-agent`, `loom-console`, shared package `loom-common`.
- Languages: Python 3.12 for all backend services; React 18 + TypeScript + Vite with centralized CSS tokens (zero inline CSS) for `loom-console`.
- Task Board: `.kiro/specs/loom-platform/tasks.md` (single source of truth).
- Data: Postgres 16 with pgvector, Valkey for leases, locks and events.

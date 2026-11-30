# Orchestration Plan: Roles, RACI and Directory Ownership

This document defines how coding agents and humans split work on Loom so that parallel work does not collide. The spec in `.kiro/specs/loom-platform/` holds the milestone and task list. This file holds who may touch what.

## 1. Roles

| Role | Owns | Responsibilities |
|---|---|---|
| Coordinator | Task sequencing, merges, `.agents/` | Assigns tasks, resolves conflicts, approves final output, keeps the rulebook current |
| Platform | `loom-api/`, `loom-common/`, `docker-compose.yml`, `.env.example` | Config, auth, RBAC, audit, credentials, projects, migrations |
| Registry | `loom-api/src/registry/`, `scheduler/`, `killswitch/`, `approvals/` | Task registry, claims, leases, checkpoints, scheduler, kill switch |
| Gateway | `loom-gateway/` | Provider adapters, model router, usage and cost metering, failover |
| Sandbox | `loom-agent/`, `loom-api/src/containers/`, `workspace/` | Containers, worktrees, path validation, sandbox hardening, agent harness |
| MCP | `loom-mcp/` | Agent-facing tools, Session_Token enforcement |
| Console | `loom-console/` | Operator UI, API client, event stream views |
| Quality | `hygiene/`, `tests/`, `.github/workflows/` | Hygiene_CI, acceptance tests, evidence recorder, regression suite |
| Data safety | `scripts/`, `backups/` (read-only) | Backup, restore-check, legacy migration tooling |
| Docs | `docs/` | Documentation index, roadmap, traceability matrix |

One agent holds one role for the duration of a task. An agent that needs a change outside its directories files a request to the owning role instead of editing.

## 2. RACI

R = Responsible, A = Accountable, C = Consulted, I = Informed.

| Work item | Coordinator | Platform | Registry | Gateway | Sandbox | MCP | Console | Quality | Data safety | Docs |
|---|---|---|---|---|---|---|---|---|---|---|
| Rulebook and supply-chain policy | A | C | I | I | I | I | I | R | I | C |
| Backup and restore-check tooling | A | C | I | I | I | I | I | C | R | I |
| Hygiene_CI checks | A | C | C | C | C | C | C | R | I | I |
| Schema, auth, RBAC, audit, credentials | A | R | C | C | I | I | I | C | C | I |
| Task registry, leases, scheduler, kill switch | A | C | R | I | C | C | I | C | I | I |
| Provider layer and model router | A | C | I | R | I | I | I | C | I | I |
| Sandbox, worktrees, agent harness | A | C | C | C | R | C | I | C | I | I |
| MCP tool surface | A | C | C | I | C | R | I | C | I | C |
| Console views | A | C | C | C | I | I | R | C | I | C |
| Legacy migration | A | C | C | I | I | I | I | C | R | C |
| Documentation index and traceability | A | I | I | I | I | I | I | C | I | R |
| Release cut | A | C | C | C | C | C | C | R | C | C |

## 3. Directory ownership rules

1. Shared files (`docker-compose.yml`, `.env.example`, root `README`) are edited by their owner only. Other roles request changes.
2. Routers are auto-discovered from `routers/` and console views are discovered by naming convention. Adding a router or view does not require editing a shared registration file, so parallel work stays conflict free.
3. Alembic migrations are written in separate waves by one role at a time so the revision chain stays linear. The Coordinator assigns each wave.
4. `.agents/` is edited by the Coordinator and Quality roles only.
5. `backups/` is never written to by feature work. Only the backup tooling creates new files there, and it never overwrites an existing one.
6. Tests live beside the code they cover, in the service's `tests/` directory. Cross-service acceptance tests live in `tests/acceptance/`.

## 4. Task handoff

1. Coordinator marks a task ready and names the role.
2. The role reads the requirement and design sections the task cites, writes the failing test first, then the code, then wires it into the running service.
3. The role runs the hygiene checks and the task's tests, then reports files changed and results.
4. Quality verifies and the Coordinator accepts. Only the Coordinator changes task status.

## 5. Conflict resolution

- Two roles needing the same file: the owning role makes the change, the other waits.
- A rule that blocks work: raise it with the Coordinator. Never bypass a hygiene check or edit `hygiene/limits.toml` to make a change pass.
- A failing property test is triaged as test bug, code bug or spec gap. Spec gaps go to the user, and acceptance criteria are never changed without their approval.

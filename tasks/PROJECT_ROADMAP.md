# Autonomous Development Roadmap

Source of truth: `.kiro/specs/loom-platform/tasks.md` (task board)
This directory tracks autonomous execution: planned/ / in_progress/ / completed/ / blocked/

## Current State (baseline established)
- Hygiene_CI: 0 findings (passing)
- Pure property tests: passing
- Containers: loom-db, loom-redis, loom-api, loom-mcp, loom-gateway, loom-console, loom-api-scheduler, loom-ollama all healthy
- Migrations: 0001..0018 present in loom-api/migrations

## Unchecked tasks (from .kiro tasks.md) awaiting completion
4.5 migration upgrade/downgrade tests
5.16 registry/coordination integration tests
6.11 gateway integration tests
7.9 sandbox integration tests
8.15 MCP/sub-agents integration tests
8.25 IDE tool scope property test — DONE (this session)
9. M8 Dashboard — entire milestone NOT started (9.11, 9.14, 9.21 console tests)
10. M9 — NOT started (10.10 meta-skill approval gate)
11. M10 — NOT started

## Technical debt noted
- Artifact files with trailing `.pyX`: models/execution_profile.pyX, models/__init__.pyX, rbac/sessions.pyX, orchestrator/lifecycle.pyX, services/messages.pyX
- `loom-api/src/migrations` missing (migrations live at loom-api/migrations)

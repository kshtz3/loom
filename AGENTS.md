# Loom AI Agent Instructions

Single entry point for all AI coding agents (Antigravity, Claude Code, Codex, Cursor, Kiro, and Loom workers).

## Single Source of Truth
1. **Rules, Architecture & Workflows**: Read [.agents/INDEX.md](.agents/INDEX.md) and [.agents/RULES.md](.agents/RULES.md) before editing any file.
2. **Task List**: [.kiro/specs/loom-platform/tasks.md](.kiro/specs/loom-platform/tasks.md) is the **only** task board. Do not create duplicate `tasks/` folders or parallel roadmaps.
3. **Dependencies & Licenses**: Every direct dependency must be registered in [.agents/DEPENDENCY_REGISTER.md](.agents/DEPENDENCY_REGISTER.md) with an approved license in [.agents/approved_licenses.txt](.agents/approved_licenses.txt).

## Tech Stack
- **Backend (`loom-api`, `loom-mcp`, `loom-gateway`, `loom-agent`, `loom-common`)**: Python 3.12, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 16 + pgvector, Valkey (Redis).
- **Console (`loom-console`)**: React 18, TypeScript, Vite, Lucide React, CSS design tokens (`loom-console/css/`), zero inline CSS.
- **UI/UX Skill Pipeline**: Follow [skills/frontend-design-system/SKILL.md](skills/frontend-design-system/SKILL.md) (`Frontend Design -> Taste + Pro Max -> Impeccable + Web Design Guidelines`).

## Verification Before Completion
1. Run `python -m hygiene.run_all` (must report `hygiene: 0 finding(s)`).
2. Run relevant component tests (`docker exec loom-api python -m pytest ...`, `python -m pytest loom-mcp/tests`, `npm run build && npm test` in `loom-console`).
3. Update [.kiro/specs/loom-platform/tasks.md](.kiro/specs/loom-platform/tasks.md) in the same change.

## Additional Worker Suit (Cline-Nemotron)
- Follow [.agents/rules/04-cline-nemotron-delegation.md](.agents/rules/04-cline-nemotron-delegation.md) and [.agents/skills/cline-nemotron-suite/SKILL.md](.agents/skills/cline-nemotron-suite/SKILL.md): dispatch `cline-nemotron-worker` (or `cline` CLI with Nemotron when available) in bounded `2-5` disjoint shards for repetitive, multi-file, and cross-check work, with mandatory double cross-checking.

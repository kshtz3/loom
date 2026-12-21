# Architecture Decision Records

Owning milestone: M2

ADRs live in `.agents/adr/`. Each states context, decision, alternatives, license notes and a revisit trigger. `hygiene/check_adr.py` enforces this. New ADRs start from the [template](../.agents/adr/TEMPLATE.md).

| ADR | Decision |
|---|---|
| [ADR-001](../.agents/adr/ADR-001-modular-monolith.md) | Modular monolith with a separate scheduler process |
| [ADR-002](../.agents/adr/ADR-002-fastapi-python-continuation.md) | Continue with FastAPI and Python |
| [ADR-003](../.agents/adr/ADR-003-valkey-coordination.md) | Valkey for leases, locks, counters and events |
| [ADR-004](../.agents/adr/ADR-004-postgres-checkpointing.md) | Postgres-backed custom workflow checkpointing |
| [ADR-005](../.agents/adr/ADR-005-vanilla-es-modules-xterm.md) | Vanilla ES modules and xterm.js (superseded by ADR-010) |
| [ADR-006](../.agents/adr/ADR-006-container-egress-docker-network.md) | Container egress at the Docker network layer |
| [ADR-007](../.agents/adr/ADR-007-own-gateway-adapters.md) | No LiteLLM, own gateway adapters |
| [ADR-008](../.agents/adr/ADR-008-open-agent-skills-format.md) | Open Agent Skills format (`SKILL.md`) |
| [ADR-009](../.agents/adr/ADR-009-docker-socket-proxy.md) | Docker access through a least-privilege socket proxy (superseded by ADR-012) |
| [ADR-010](../.agents/adr/ADR-010-frontend-stack-consolidation.md) | Frontend stack consolidation (React + TypeScript + Vite + authenticated SSE) |
| [ADR-011](../.agents/adr/ADR-011-zero-external-ide-mcp-only.md) | Zero external IDE integrations, M12 retirement, and MCP-only external access |
| [ADR-012](../.agents/adr/ADR-012-credential-scoped-execution-cells-and-cetusguard.md) | Credential-scoped execution cells and CetusGuard socket hardening |
| [ADR-013](../.agents/adr/ADR-013-standalone-desktop-ide.md) | Standalone cross-platform Desktop IDE (Tauri v2 + Monaco + xterm.js, amends ADR-011) |

Back to the [index](INDEX.md).

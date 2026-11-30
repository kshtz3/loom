# Architecture Decision Records

Owning milestone: M2

ADRs live in `.agents/adr/`. Each states context, decision, alternatives, license notes and a revisit trigger. `hygiene/check_adr.py` enforces this. New ADRs start from the [template](../.agents/adr/TEMPLATE.md).

| ADR | Decision |
|---|---|
| [ADR-001](../.agents/adr/ADR-001-modular-monolith.md) | Modular monolith with a separate scheduler process |
| [ADR-002](../.agents/adr/ADR-002-fastapi-python-continuation.md) | Continue with FastAPI and Python |
| [ADR-003](../.agents/adr/ADR-003-valkey-coordination.md) | Valkey for leases, locks, counters and events |
| [ADR-004](../.agents/adr/ADR-004-postgres-checkpointing.md) | Postgres-backed custom workflow checkpointing |
| [ADR-005](../.agents/adr/ADR-005-vanilla-es-modules-xterm.md) | Vanilla ES modules and xterm.js |
| [ADR-006](../.agents/adr/ADR-006-container-egress-docker-network.md) | Container egress at the Docker network layer |
| [ADR-007](../.agents/adr/ADR-007-own-gateway-adapters.md) | No LiteLLM, own gateway adapters |
| [ADR-009](../.agents/adr/ADR-009-docker-socket-proxy.md) | Docker access through a least-privilege socket proxy |

Back to the [index](INDEX.md).

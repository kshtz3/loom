# ADR-001: Modular monolith for loom-api with a separate scheduler process

Status: Accepted

## Context

Loom needs registry, orchestration, credentials, RBAC, approvals, audit and knowledge features. Many of them must commit together, for example claiming a task and writing its audit entry. Most defects D-01 to D-13 of the legacy system were cross-cutting consistency bugs. Requirements name `loom-gateway` and `loom-mcp` as separate services because they hold different trust boundaries. The scheduler must keep reconciling when API workers are saturated.

## Decision

`loom-api` is one FastAPI deployable with internal modules that share one Postgres connection pool. Module boundaries are enforced by the layering rules in `.agents/ARCHITECTURE.md` and the layering hygiene check. The scheduler uses the same code base and image but starts as its own process with `python -m scheduler`. The gateway and the MCP server stay separate deployables.

## Alternatives

- Per-domain microservices for registry, orchestrator, credentials and audit. Rejected: claim plus audit would need distributed transactions, and the operational surface is far larger than this scope needs.
- A single process including the scheduler. Rejected: a saturated API worker pool would stall reconciliation.

## License notes

No new dependency. All code is original.

## Revisit trigger

Reopen when one module needs an independent scaling profile that a second `loom-api` replica cannot satisfy, or when the layering check reports repeated unavoidable violations between two modules.

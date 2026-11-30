# ADR-004: Postgres-backed custom workflow checkpointing

Status: Accepted

## Context

Workflows must be durable and resumable, retry in a bounded way and leave no stray claims after cancellation. This is the direct fix for defects D-03, D-04 and D-12. The task registry in Postgres is the single source of truth, and any second durable store must be kept consistent with it.

## Decision

Write a row to `workflow_checkpoints` in the same transaction as each task or phase state change it describes. Resume by replaying from the last committed checkpoint, which makes replay idempotent. This adapts the well known event-checkpoint pattern at the idea level only, with original code.

## Alternatives

- Temporal. Rejected for v1: needs its own server and history database, creating a second place to reconcile with the registry.
- Hatchet. Rejected for v1: needs its own schema and long-lived worker connections for the same reason.
- Restate. Rejected: server licensing terms have shifted between releases and need a fresh legal review before any adoption.

## License notes

No dependency is added. Temporal and Hatchet are MIT licensed and Restate server terms are unverified, so all three are recorded as avoid in the dependency register.

## Revisit trigger

Reopen when workflow step count or fan-out exceeds what one Postgres instance can checkpoint at the required latency, measured by the checkpoint latency metric against the target in the performance requirements.

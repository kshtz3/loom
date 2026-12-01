---
trigger: glob
globs: "**/*.py, alembic/**, pyproject.toml"
description: Python, FastAPI modular monolith, PostgreSQL transactional outbox, Valkey coordination, and linear Alembic migration standards.
---

# Backend Python, FastAPI, PostgreSQL & Valkey Standards

1. **Modular Monolith Boundaries:** Preserve clean service boundaries (`loom-api`, `loom-gateway`, `loom-mcp`, `loom-agent`, `loom-common`). One business rule has one authoritative implementation--never duplicate credential routing, policy compilation, or RBAC across services.
2. **API Contracts:** Every FastAPI route requires explicit Pydantic v2 request/response models, consistent error envelopes, central RBAC + project-scoped authorization dependencies, pagination/filtering on collections, idempotency keys on mutating dispatch endpoints, and OpenAPI schema generation.
3. **Durable State & Transactional Outbox:**
   - Persist mission runs (`id`, `state`, `version` optimistic lock), append-only `mission_events` (with `fingerprint` duplicate/conflict detection), and `execution_outbox` (`action_key`, `run_id`, `digest`) inside a **single PostgreSQL transaction**.
   - Claim pending tasks/outbox items exclusively with `SELECT ... FOR UPDATE SKIP LOCKED` and bounded leases.
4. **Valkey Async & Testing:** Use `valkey-py` async pools with Lua-atomic locks for rate limits, leases, and kill switches. Use `fakeredis` (`server_type="valkey"`) for deterministic unit tests and real Valkey in integration tests.
5. **Alembic Linear History Mandate:**
   - Only `db-migration-owner` may create or modify migration files.
   - Before any PR/branch lands in the Merge Queue, execute `alembic heads` against rebased `main` and hard-fail if more than one head exists. Never paper over split heads with `alembic upgrade heads`.
6. **Observability:** Instrument `loom-gateway`, `loom-mcp`, and orchestration loops with OpenTelemetry GenAI semantic conventions (`plan`, `invoke_agent`, `execute_tool`, `chat {model}`, token/cached/reasoning metrics).

# Loom Architecture and Layering Rules

## 1. Services

| Service | Role | Docker socket | Host ports |
|---|---|---|---|
| `loom-db` | Postgres 16 with pgvector | No | None |
| `loom-redis` | Valkey for leases, locks, counters and the event bus | No | None |
| `loom-api` | FastAPI modular monolith: registry, orchestrator, credentials, workspace, audit, events | Yes (control plane only) | Reverse-proxied API port only |
| `loom-api-scheduler` | Same image, entrypoint `python -m scheduler`; reconciles tasks, leases and containers | Yes | None |
| `loom-mcp` | MCP tool server for agents, authenticated by Session_Token | No | None |
| `loom-gateway` | Provider adapters and model router; the only holder of plaintext provider keys | No | None |
| `loom-console` | Static ES module UI, no build step | No | One operator port |
| `loom-agent` | Sandbox image run per Attempt, never a long-running compose service | Never | None |

`loom-common` is a shared Python package for errors, redaction and the SSRF guard. It has no service of its own.

## 2. Directory layout (flat components)

Each component is flat. `src/` is the import root for the component's own image and test run. It holds capability packages directly and never a package named after the component. `hygiene/check_layout.py` enforces this. The full rules, target tree and examples are in RULES.md section 12.

```
<component>/
  docker/        Dockerfile and the one dependency manifest
  tests/         unit, property and integration tests
  README.md
  src/
    config.py    the only reader of environment variables
    lib/         shared helpers, DTOs, db session helper, exceptions
    models/      SQLAlchemy models, one module per table group
    <domain>/    one package per domain module (registry, credentials, workspace, audit, ...)
    routers/     FastAPI routers, one module per resource
    main.py      app factory, auto-includes routers, holds no routes
```

- `loom-api` adds `migrations/` and `alembic.ini`. `loom-console` adds `css/`, `index.html` and `bootstrap/`, and its `src/` is the ES module tree (`core/`, `shell/`, `ui/`, `views/`). `loom-mcp/src/lib` holds shared MCP helpers.
- Loose files in `src/` are limited to the entrypoint allow-list in `[layout]` of `hygiene/limits.toml`.
- `loom-common/src/loom_common` is the only package shared between images. Each image copies it in and adds it to `PYTHONPATH` beside its own `src/`.
- Models are imported from their own module (`from models.task import Task`). `models/__init__.py` only defines `register_all_tables()`, which every entrypoint calls once at start. There is no re-export hub.
## 3. Import layering

Imports flow downward only. A module may import from its own layer or any layer below it. It never imports upward.

```
Layer 6  routers/, main.py, scheduler entrypoint, MCP tool modules
Layer 5  orchestrator/, swarm/, dispatcher
Layer 4  domain modules: registry, credentials, workspace, git, knowledge, approvals,
         killswitch, containers, screenshots, events, audit
Layer 3  models/
Layer 2  lib/
Layer 1  config.py
Layer 0  loom-common (depends on the standard library and approved third-party packages only)
```

The `[layering]` section of `hygiene/limits.toml` encodes this table: one rule per layer or domain module, each denying every layer above it. Change both together.

Rules enforced by `hygiene/check_*.py`:

1. `models/` never imports domain modules, orchestrator, routers or scheduler.
2. Domain modules never import `routers/` or `orchestrator/`.
3. `routers/` hold HTTP concerns only. They call domain functions and return schemas. They contain no business rules and no direct database queries.
4. `orchestrator/` and `swarm/` call domain modules. Domain modules never call back into them. They communicate by events or by return values.
5. Provider-specific code lives only in `loom-gateway` adapter modules. No other service imports a provider SDK.
6. `loom-agent` may import `loom-common` and call `loom-gateway` and `loom-mcp` over the network. It never imports `loom-api` code.
7. `loom-mcp` calls `loom-api` domain functions through the internal service client, so each rule has one implementation.
8. `loom-console` talks only to `loom-api` over REST and the event stream, through one `api-client.js` module.

## 4. Data ownership

- `loom-api` owns the Postgres schema and all migrations.
- Valkey holds coordination state that can be rebuilt from Postgres. After a Valkey restart, the scheduler rebuilds leases and kill switch state from Postgres and dispatch fails closed until done.
- Each project has its own worktree root, network name, knowledge partition and budget fields. Cross-project references are rejected on insert.

## 5. Trust boundaries

1. Operator browser to `loom-console` and `loom-api`: authenticated session, TLS at the reverse proxy.
2. Agent to `loom-mcp` and `loom-gateway`: Session_Token only, scope enforced server-side.
3. Sandbox to host: one bind-mounted worktree, read-only root filesystem, no Docker socket.
4. Sandbox to network: default-deny egress except gateway, MCP and listed mirrors.
5. `loom-gateway` to providers: the only place plaintext provider keys exist, in memory per call.
6. `loom-desktop` (Tauri v2 host) to `loom-api`: authenticated operator session (custodied in Rust OS `keyring`), strict Tauri CORS allowlist, canonicalized local workspace scope, and human-only native OS terminal elevation (`POST /api/audit/desktop-event`). Never connects directly to Postgres, Valkey, or Docker socket.

## 6. Cross-cutting rules

- Structured JSON logging with request id, project, task and agent fields, behind a redaction filter.
- Uniform error envelope on every route.
- Every state change on a task publishes an event on the Valkey bus.
- Every health-checked service declares a Compose healthcheck, and dependents wait on `service_healthy`.

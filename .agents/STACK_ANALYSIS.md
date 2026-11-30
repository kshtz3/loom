# Stack Analysis

Decisions use three labels. Adopt: use as is. Adapt: use the idea and write our own implementation. Avoid: do not use. Detailed reasoning is in `.kiro/specs/loom-platform/design.md` and in the ADRs under `.agents/adr/`. Every dependency decision is also a row in `DEPENDENCY_REGISTER.md`.

## 1. Runtime and framework

| Choice | Decision | Notes |
|---|---|---|
| Python 3.12 | Adopt | Single backend language for api, mcp, gateway and agent |
| FastAPI and Pydantic v2 | Adopt | Typed routes, automatic OpenAPI |
| SQLAlchemy 2.x and Alembic | Adopt | Models plus linear migration chain |
| Vanilla JavaScript ES modules | Adopt | No build step for the console, tested with `node --test` |
| xterm.js | Adopt | Terminal rendering leaf dependency |
| UI frameworks with bundler toolchains | Avoid | Adds a build chain and supply-chain surface |

## 2. Data and coordination

| Choice | Decision | Notes |
|---|---|---|
| Postgres 16 with pgvector | Adopt | One database for relational data and project-scoped embeddings |
| Standalone vector databases | Avoid for v1 | A second place to prove project isolation. Revisit through an ADR if volume outgrows Postgres |
| Valkey | Adopt | BSD-licensed fork used for leases, locks, counters and the event bus |
| Redis 8 | Avoid | License terms add network copyleft obligations |
| Temporal, Hatchet, Restate | Avoid | Custom Postgres checkpointing keeps one data store. Revisit trigger is in ADR-004 |

## 3. Model access

| Choice | Decision | Notes |
|---|---|---|
| Own provider adapter layer in `loom-gateway` | Adopt | One `Provider` protocol, one adapter module per provider |
| Official provider SDKs or plain HTTPS | Adopt | Only inside their adapter module, pinned |
| LiteLLM | Avoid | Its release pipeline was compromised in published incidents, and a gateway holds every provider key |
| Ollama | Adopt | Local fallback model host, works with no external provider |

## 4. Security libraries

| Choice | Decision |
|---|---|
| argon2-cffi for password hashing | Adopt |
| PyJWT for session tokens | Adopt |
| docker-py for the Docker Engine API | Adopt |
| OpenTelemetry for traces and metrics | Adopt |

## 5. Testing

| Choice | Decision | Notes |
|---|---|---|
| pytest | Adopt | Unit and integration tests |
| Hypothesis | Adopt | Property tests, at least 100 iterations, tagged `Feature: loom-platform, Property N: <title>` |
| `node --test` | Adopt | Console unit tests |

## 6. Benchmarks and inspiration

- Other agent orchestration and forge projects are studied for ideas only. No code is copied.
- OneDev is a benchmark for comparison in documentation. Loom has no dependency on it.

## 7. Revisit process

A change to any decision above needs an ADR that states context, decision, alternatives, license notes and a revisit trigger, followed by an update to this file and the register.

# ADR-002: Continue with FastAPI and Python

Status: Accepted

## Context

Loom is an in-place rebuild of the legacy system, whose API already runs on Python with FastAPI, SQLAlchemy and Alembic. The rebuild must minimize risk to existing data and give OpenAPI generation for free. The knowledge store and embedding code benefit from the Python ecosystem.

## Decision

Use Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.x and Alembic, served by Uvicorn workers. The component folder is renamed to `loom-api` and its capability packages sit directly in `src/`.

## Alternatives

- Node.js with Express or NestJS. Rejected: splits the language across API and console with no functional gain, and weaker support for embedding code.
- Go with net/http or chi. Rejected: faster runtime, but slower iteration across this breadth of features and weaker first-party AI SDK support.

## License notes

FastAPI, Pydantic, SQLAlchemy, Alembic and Uvicorn are MIT or BSD licensed. Each has a row in `.agents/DEPENDENCY_REGISTER.md`.

## Revisit trigger

Reopen when profiling shows the API cannot meet the latency targets in the performance requirements after horizontal scaling and query tuning.

# loom-api

Purpose: the FastAPI control plane. It serves the REST API, runs Alembic migrations on start, and hosts the scheduler, orchestrator, RBAC and credential services. The `loom-api-scheduler` compose service runs the same image with `python -m scheduler`.

## Layout

- `docker/` Dockerfile and the single `requirements.txt`.
- `src/` application code: `main.py`, `config.py`, and packages `routers`, `services`, `models`, `scheduler`, `orchestrator`, `rbac`, `credentials`, `maintenance`, `lib`.
- `migrations/` and `alembic.ini` database migrations.
- `tests/` unit tests.

Shared code comes from `loom-common` (copied into `/app/src` at image build).

## Run

```
docker compose up -d --build loom-api loom-api-scheduler
```

The API listens on `127.0.0.1:${LOOM_API_PORT}` (default 7060).

## Test

```
docker exec -w /app loom-api python -m pytest tests
```

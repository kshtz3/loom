# loom-gateway

Purpose: the model routing gateway. It is a skeleton that exposes a health endpoint until the provider adapters land (ADR-007).

## Layout

- `docker/` Dockerfile and `requirements.txt`.
- `src/` `main.py` (FastAPI app) and `routers/`.

## Run

```
docker compose up -d --build loom-gateway
```

## Test
```
docker compose build loom-gateway
docker compose run --rm --no-deps -e COVERAGE_FILE=/tmp/.coverage loom-gateway python -m pytest tests -q
```
Endpoints: `/health`, `/v1/models` (registry, capabilities unknown until verified), `/v1/routes` (Nemotron via NVIDIA first, Ollama fallback).
Model calls: `POST /v1/complete`, `POST /v1/stream` (server-sent events: `route`, `chunk`, `done` or `error`) and `POST /v1/embed` go through `router.py`. Orchestrator and vision try Nemotron first, then Ollama, and record each fallback; `GET /v1/router/health` shows model health and recent fallbacks. Remote credentials are resolved server-side in task 6.10, so until then only the Ollama route is live.

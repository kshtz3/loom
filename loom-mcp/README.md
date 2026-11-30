# loom-mcp

Purpose: the MCP server that exposes Loom operations to MCP clients and agents.

## Layout

- `docker/` Dockerfile and `requirements.txt`.
- `src/` `server.py` (entrypoint), `config.py`, and `lib/` helpers.

## Run

```
docker compose up -d --build loom-mcp
```

It listens on `127.0.0.1:${LOOM_MCP_PORT}` (default 7061).

## Test

This component has no `tests/` folder yet. Its behavior is covered by the acceptance suite:

```
python -m pytest tests/acceptance
```

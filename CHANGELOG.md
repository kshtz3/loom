# Changelog
## Unreleased
### Added
- New `docker-compose.yml` for the Loom stack: `loom-db` (Postgres 16 with pgvector), `loom-redis`, `loom-api`, `loom-api-scheduler`, `loom-console`, `loom-mcp`, `loom-gateway`, an optional `ollama` profile and a `loom-agent` sandbox image target. Every long-running service has a health check, dependencies wait for `service_healthy`, and the database and cache publish no host port.
- New named volumes `loom_pg_data` and `loom_valkey_data` (and `loom_ollama_data` for the optional model server). The legacy system volume is not referenced.
- Scheduler entrypoint `python -m scheduler`.
- `main.py` includes every router module under `routers/` automatically.
- Skeleton folders `loom-common/`, `loom-gateway/` and `loom-agent/`, and a static console image with an nginx proxy to the API.
- `.env.example` uses `LOOM_` variables; `.dockerignore` excludes secrets, local databases and tooling.
- Console: message detail route `#/messages/:id`, project detail route `#/projects/:id`, and a send form on the Messages view.
- Kill switch (`killswitch/`): pause and stop at agent, project and platform scope, persisted in Postgres (migration `0006` adds `mode`) and mirrored to Valkey. Claims, runner spawns, dispatch and model calls refuse while a switch covers them. A stop cancels in-scope runs, and a platform stop also revokes all sessions. Activation and release are audited. Valkey is rebuilt from Postgres after a restart and dispatch fails closed until then. The runner polls `/api/runner/kill-poll` every 0.5 seconds.
- Dispatcher wiring for sandboxes (task 7.8). A new agent runtime `loom_agent` makes the dispatcher create a Worktree, take the Claim, open the Attempt and Run, and start a hardened loom-agent container with only that Worktree mounted and `LOOM_MCP_URL`, `LOOM_GATEWAY_URL`, `LOOM_ALLOWED_TOOLS` and an interim per-Attempt `LOOM_SESSION_TOKEN`. The container watch job ends the Attempt, commits the Worktree, releases the Claim and tears the container down. New settings `max_agents_per_project`, `LOOM_AGENT_IMAGE` and `LOOM_MCP_URL`.
### Changed
- The legacy host runner (Cline with `--auto-approve` on host repositories) is disabled by default. Set `LOOM_LEGACY_HOST_RUNNER_ENABLED=true` to opt in. Without it, runner claims return nothing, the dispatcher starts no headless runs, no review runs are queued, and `loom_runner.py` exits at start. Reviews are therefore skipped (tasks close as "not reviewed") until independent verification lands.
- The scheduler container mounts `loom_workspaces` read-write so the dispatcher can create and commit worktrees.
- The console's Emergency stop button opens a scope dialog and uses `/api/system/kill-switch`. The `emergency_stop` setting and `POST /api/system/emergency-stop` are removed; `/api/system/status` still reports `emergency_stop` (platform switch active) and adds `kill_switch`.
- Product name in user-facing text, API metadata and logs is Loom. This is a breaking rename for clients: the operator header is now `X-Loom-Token`, the console stores its token under `loom.token`, the MCP server is named `loom`, and settings are read with the `LOOM_` prefix.
- Folders are `loom-api/`, `loom-mcp/`, `loom-console/`, `loom-gateway/`, `loom-agent/` and `loom-common/`. Each component keeps its capability packages directly in its own `src/` folder, and only `loom_common` stays a named package. The host runner is `scripts/automation/loom_runner.py`.
- `lib/serialize.py` moved to `services/serialize.py` and the orchestrator router file is `routers/orchestration.py`, to satisfy the import layering check.
- The host scripts and compose file still accept the old `CONDUCTOR_` variable names as fallbacks, because the existing `.env` uses them. Task 4.2 replaces this with a deprecation warning in the config module.
### Fixed
- Console: task, project and message actions no longer call an out-of-scope `load()` and show an error toast after success.
- Console: the Projects view no longer mounts the create form over the list.
- Console: Tasks claim and complete send a real agent id, and the status filter uses task statuses instead of run statuses.
- Console: missions show their goal (missions have no name), and the Settings view renders text settings as text inputs and keeps a minimum of 0.
- Console: `h()` sets a select value after its options exist.

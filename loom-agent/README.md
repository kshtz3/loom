# loom-agent
Purpose: the sandbox image and the native agent harness for per-task containers. The harness is original, tool-agnostic code. It reaches the platform only through loom-mcp and models only through loom-gateway `/v1/complete`, both with the Session_Token in `LOOM_SESSION_TOKEN`. It never holds a provider key.

## Layout
- `docker/` Dockerfile (stages `base`, `test`, `runtime`) and `requirements.txt` (test tools only; the runtime uses the standard library).
- `src/main.py` entrypoint, `config.py` (the only environment reader), `loop.py` agent loop, `mcp_client.py`, `gateway_client.py`.
- `src/runtime/` stop flag and HTTP helper. `src/prompting/` system prompt, action parser, untrusted-data wrapper. `src/tools/` permissions, worktree confinement, file, shell and git actions.
- `tests/` pytest suite using a fake MCP server and a fake gateway on localhost.

## Behaviour
- Acts only inside `LOOM_WORKDIR` (default `/work`). Paths are resolved through symlinks, `.git` is never written, shell arguments naming paths outside the worktree are refused, and child processes get a scrubbed environment without the token.
- Tools: `shell` (argv, no shell, no `git`), `file_read`, `file_list`, `file_write`, `git` (status, diff, log, show, add, commit, branch, switch, restore, rev-parse, ls-files; hooks off, no push, no config). Nothing is auto-approved.
- Allowed tools come from `LOOM_ALLOWED_TOOLS` (entries `name` or `shell(program)`, `git(subcommand)`), narrowed by `allowed_tools` from `identity.whoami` when the server sends it. Anything else is denied and the denial is returned to the model.
- Repository, task, web and tool output reaches the model only inside nonce-delimited `<untrusted_data>` blocks with secret shapes masked.
- Reports through MCP tools `identity.whoami`, `reporting.report_progress` (every step), `reporting.report_evidence`, `reporting.report_completion`, `reporting.report_failure`. Identity is never sent; the server reads it from the token.
- Stop: HTTP 423, an error code `kill_switch_active`, `{"stop": true}` in a progress reply, or SIGTERM ends the run, kills a running command and exits 3.
- Exit codes: 0 done; 1 genuine task failure reported through `reporting.report_failure`; 3 stopped (kill switch or SIGTERM); 75 platform temporarily unavailable (MCP or gateway unreachable, 5xx, no model available); 77 Session_Token refused (HTTP 401 or 403, `unauthorized`, `forbidden`, `token_revoked`, `session_revoked`, `invalid_token`, `token_expired`); 78 bad configuration. Only exit 1 can consume a task attempt. Any other code is a platform condition and the orchestrator returns the task to ready with no attempt counted.

## Run
The image is build-only and sits behind the `sandbox` compose profile. `loom-api` starts it per Attempt with a read-only root, the worktree at `/work`, a tmpfs at `/tmp` and the sandbox network:
```
docker compose --profile sandbox build loom-agent
```

The dispatcher in `loom-api` (`orchestrator/sandbox_dispatch.py`) starts it for each Attempt of an agent whose runtime is `loom_agent`, with `LOOM_SESSION_TOKEN`, `LOOM_MCP_URL`, `LOOM_GATEWAY_URL` and `LOOM_ALLOWED_TOOLS` set. The token is an interim per-Attempt token until task 8.2 adds scoped sessions to loom-mcp. See `docs/workspace-containers.md`.

## Test
Tests run in a throwaway container built from the `test` stage (no network, no capabilities):
```
python scripts/verification/sonar_scan.py --image-tests loom-agent
```

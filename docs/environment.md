# Working environment

Verified on Windows 11 with PowerShell, branch `master`, on the day this file was written. Re-verify after toolchain changes.

## Toolchain

| Tool | Found | Notes |
|---|---|---|
| Host Python | 3.13 (Microsoft Store), no virtualenv, no project dependencies | Project target is 3.12. Backend tests run in the containers, which ship Python 3.12.16 and pytest 8.3.5 (`loom-api`, `loom-gateway`). |
| Node | Default `PATH` resolves to 14.17.3, too old. Node 22.23.5 is installed at `%LOCALAPPDATA%\Programs\node-v22.23.5-win-x64` | Prepend it to `PATH` for the shell session before any npm command. |
| npm | 6.14 with Node 14, bundled with Node 22 otherwise | |
| Docker | 29.9.3, Compose v5.7.0 | Docker Desktop running. |

`loom-console/node_modules` is already installed (and tracked in git, which is why `git status` shows noise there). `npm ci` was not re-run, to avoid rewriting tracked files.

## Services

The full stack is already running and healthy: `loom-db`, `loom-redis` (Valkey), `loom-api`, `loom-api-scheduler`, `loom-mcp`, `loom-gateway`, `loom-console`, `loom-egress-proxy`, `loom-docker-proxy`, `loom-ollama`. Start missing services with `docker compose up -d <service>`. The SonarQube profile starts with `docker compose -f docker-compose.yml -f docker-compose.sonar.yml up -d`.

Rules: never run `docker compose down -v`, never remove or recreate `loom_pg_data`, `loom_valkey_data` or any legacy-system volume. Volumes with the `content-factory_` and `conductor_` prefixes belong to other projects and are left alone.

SonarQube answers on `http://localhost:9100` (status UP, version 26.11). Its container health probe reports unhealthy even though the API is up. This was not investigated.

## Commands

```powershell
# Node 22 for this shell
$env:Path = "$env:LOCALAPPDATA\Programs\node-v22.23.5-win-x64;$env:Path"

# Hygiene (needs throwaway settings so the route check can import loom-api; same values as dod.py)
$env:LOOM_DATABASE_URL = "sqlite+pysqlite:///./hygiene-check.db"
$env:LOOM_API_TOKEN = "hygiene-operator-token-0001"
$env:LOOM_RUNNER_TOKEN = "hygiene-runner-token-0001"
python -m hygiene.run_all
Remove-Item Env:LOOM_*

# loom-mcp (host; needs a fake token and the component paths)
$env:LOOM_API_TOKEN = "test-operator-token-0001"
$env:PYTHONPATH = "$PWD\loom-mcp\src;$PWD\loom-common\src"
python -m pytest loom-mcp/tests -q -p no:cacheprovider

# Backend suites in containers
docker exec loom-api python -m pytest /app/tests -q -p no:cacheprovider
docker exec loom-gateway python -m pytest /app/tests -q -p no:cacheprovider

# Console
cd loom-console; npm run build; npm test

# Hygiene unit tests and runner tests
python -m pytest hygiene/tests -q -p no:cacheprovider
python -m unittest discover -s scripts/automation/tests

# Definition of Done gate
python scripts/verification/dod.py
```

Plain `python -m hygiene.run_all` without the three `LOOM_` variables fails with "Loom refuses to start". That is expected, not a defect.

## Baseline results

| Check | Result |
|---|---|
| `hygiene.run_all` | `hygiene: 0 finding(s)` (with the env above) |
| `hygiene/tests` | 68 passed |
| `scripts/automation/tests` | 10 passed |
| `loom-mcp/tests` (host) | 59 passed, 3 errors (see below) |
| loom-api (container) | 600 passed, 12 failed, 23 errors, 1 skipped |
| loom-gateway (container) | 86 passed, 1 skipped |
| loom-console `npm run build` | passes |
| loom-console `npm test` | 39 passed in 7 files |

## Pre-existing failures (not caused by new work)

- loom-api, 12 failed: `test_loop_engine::test_orchestration_loop_routes`, `test_migration_roundtrip`, `test_starter_skills`, and five `test_sandbox_integration` tests (cross-sandbox isolation, mount path rejection, host path read and write, docker socket).
- loom-api, 23 errors: setup errors in `test_credentials`, `test_gateway_internal` and `test_workspace_clone`. The first cause seen is a fixture that truncates `credential_pools` while `agents` references it (`cannot truncate a table referenced in a foreign key constraint`). The tests run against the live compose database, so they depend on its state. Not yet diagnosed further.
- loom-mcp host run: 3 errors in `test_ide_tools` and `test_skills_tools`. They are `PermissionError` on pytest's temp directory, an environment ACL issue under the sandbox, not a code defect. The same tests may pass in the loom-mcp container or with a writable `--basetemp`.

## Not run, and why

- `python scripts/verification/dod.py`: not run. It would run the loom-api suite again (about 3 minutes), the loom-agent image tests and the Sonar scan, and the loom-api step is known to fail until the failures above are triaged. Run it with `--skip-sonar` for local iteration only.
- `tests/` (repository tests): fail at collection on the host (`No module named 'lib'`, `cannot import name 'settings' from 'config'`). They need per-component import paths and dependencies that the host Python 3.13 does not have. Not yet working outside `dod.py`'s own environment, so this is unresolved.
- Project virtualenv with each component's dev dependencies: not created. Host Python is 3.13 and there is no 3.12 interpreter on the host. Options: install Python 3.12 and create `.venv`, or keep running backend tests in containers.
- Compose start for integration tests: the stack was already up, so no start or stop was attempted.
- Sonar scan: not run. Only the server status was checked.

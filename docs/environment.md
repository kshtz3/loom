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

Rules: never run `docker compose down -v`, never remove or recreate `loom_pg_data`, `loom_valkey_data` or any legacy-system volume. Volumes that do not start with `loom_` belong to other projects and are left alone.

SonarQube answers on `http://localhost:9100` (status UP, version 26.11). Its container health probe reports unhealthy even though the API is up. This was not investigated.

## Commands

The loom-mcp property tests need Hypothesis on the host: `python -m pip install hypothesis==6.131.15` (the version in the dependency register). Delete the root `.hypothesis` folder after a host run, because the root-files hygiene check rejects it.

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

After the FEAT-001 triage (current sources copied into the running `loom-api` container, see below):

| Check | Result |
|---|---|
| `hygiene.run_all` | `hygiene: 0 finding(s)` (with the env above) |
| `hygiene/tests` | 69 passed |
| `loom-mcp/tests` (host, `--basetemp`) | 62 passed |
| loom-api (container) | 731 passed, 1 skipped |
| Repository property tests (in the loom-api container) | 76 passed |
| Repository backup and Sonar tests (host) | 19 passed |

## Triage of the earlier failures

The earlier 12 failures and 23 errors had these causes. None was an assertion that got weaker.

- Stale container image. The running `loom-api` image was built before the last commit, so 12 test modules failed at collection (`skills.outcomes`, `scheduler.throttle` and others missing). Copy current sources in before running tests until the image is rebuilt: `docker cp loom-api/src/. loom-api:/app/src/`, `docker cp loom-common/src/. loom-api:/app/src/`, `docker cp loom-api/tests/. loom-api:/app/tests/`, `docker cp skills loom-api:/app/skills`. Rebuilding is not free: the image runs `alembic upgrade head` at start and the live `loom` database is at `0019` while the code head is `0020`, so take a verified backup first.
- Fixtures truncating credential tables while `agents` references `credential_pools` (`test_credentials`, `test_gateway_internal`, `test_workspace_clone`): the truncates now use `CASCADE`, like the other suites.
- Code defect: worker containers asked for `seccomp=RuntimeDefault`, which Docker rejects (`Decoding seccomp profile failed`). Docker's name for its default filter is `builtin`; `containers/spec.py` now uses `seccomp=builtin`.
- Test defects: `test_sandbox_integration` called an undefined `spec` and `pytest`, and asserted that the image's own `/etc/passwd` is unreadable and that the private `/tmp` tmpfs is read-only; it now checks that host and control-plane paths are absent and that the root filesystem refuses writes. `test_durable_engine` inserted `mission_runs` before flushing `missions`. `test_loop_engine` added middleware to the shared app after start; it now uses the operator header. `test_migration_roundtrip` hard-coded head `0018`, compared table totals with seeded counts and held a read lock that blocked the downgrade. `test_projects` posted to the stream-cookie route that was deliberately removed (see `test_stream_auth`). `test_checkpoint_replay_property` passed arguments in the wrong order.
- Environment: `test_starter_skills` needs `skills/` in the image (the Dockerfile now copies it to `/app/skills`). The CetusGuard compose check moved to `hygiene/tests/test_compose_cetusguard.py`, because `docker-compose.yml` is excluded from every image.
- Deadlocks: two suites running against `loom_test` at the same time deadlock. Run one suite at a time.
- loom-mcp host errors were `PermissionError` on the default pytest temp directory. Use `--basetemp` (below).

## More commands

```powershell
# loom-mcp on the host with a writable temp directory
$env:LOOM_API_TOKEN = "test-operator-token-0001"
$env:PYTHONPATH = "$PWD\loom-mcp\src;$PWD\loom-common\src"
python -m pytest loom-mcp/tests -q -p no:cacheprovider --basetemp "$env:LOCALAPPDATA\Temp\loom-mcp-pytest"

# Repository tests that import loom-api modules: run them in the loom-api container against loom_test
docker exec loom-api sh -c "rm -rf /tmp/repo-tests && mkdir -p /tmp/repo-tests"
docker cp tests/. loom-api:/tmp/repo-tests/
docker cp scripts/verification/run_repo_tests.sh loom-api:/tmp/run_repo_tests.sh
docker exec loom-api sh /tmp/run_repo_tests.sh test_leases_cas_property.py   # or any tests/*.py names

# Repository tests for scripts (backup and Sonar) on the host
$env:PYTHONPATH = "$PWD\scripts;$PWD\scripts\verification"
python -m pytest tests/test_backup_tooling.py tests/test_sonar_bootstrap.py tests/test_sonar_gate.py -q -p no:cacheprovider --basetemp "$env:LOCALAPPDATA\Temp\loom-repo-pytest"
```

`run_repo_tests.sh` rewrites the database name to `loom_test` and refuses to run otherwise, because the repository tests have no conftest guarding the live database.

`dod.py` now runs the repository tests in two steps. `Repository tests (host)` runs `tests/security`, `tests/acceptance/test_wave_contracts.py`, `test_evidence.py`, `test_chaos_live.py` and the script tests; each security module loads one component at a time through `tests/security/component_paths.py`. `Repository tests (loom-api container)` copies `tests/` into `loom-api` and runs everything else against `loom_test` with `run_repo_tests.sh`.

Opt-in live chaos on the Docker host (restarts `loom-redis` and `loom-api`, never touches volumes): `$env:LOOM_LIVE_CHAOS = "1"; python -m pytest tests/acceptance/test_chaos_live.py -q -p no:cacheprovider`.

Sonar: `sonar_scan.py` used `tempfile.TemporaryDirectory`, which on Python 3.13 for Windows creates an owner-only folder that Docker Desktop cannot bind-mount ("Access is denied"). It now uses a plain folder under the temp directory. The full scan runs the loom-api suite against `loom_test`, so do not run another suite while it runs (they deadlock).

## Not run, and why

- `tests/` (repository tests) as one host run: still fails at collection, by design. Use the two `dod.py` steps above.
- Project virtualenv with each component's dev dependencies: not created. Host Python is 3.13 and there is no 3.12 interpreter on the host. Options: install Python 3.12 and create `.venv`, or keep running backend tests in containers.
- Compose start for integration tests: the stack was already up, so no start or stop was attempted.
- Sonar scan: green for all 6 components since the convergence run (`docs/ACCEPTANCE_REPORT.md` section 1.2). loom-mcp tests now run in a throwaway container built from the `test` stage of `loom-mcp/docker/Dockerfile` (`python scripts/verification/sonar_scan.py --image-tests loom-mcp`, also a `dod.py` step); loom-console coverage comes from Vitest in `node:22-alpine`, which runs `npm ci` itself and needs registry access. `dod.py` points Hypothesis at the temp folder for the host repository tests, so no root `.hypothesis` folder is left behind.

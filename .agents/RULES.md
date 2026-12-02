# Loom Rules

Read before modifying any file. Hygiene_CI rejects violations of the rules marked (CI). Every numeric limit lives in `hygiene/limits.toml` and nowhere else. This file names the limit, never the value.

## 1. Formatting and syntax

### 1.1 Plain hyphens only (CI)
- Do not write the Unicode em-dash (U+2014) or en-dash (U+2013) in any tracked file: code, comments, docstrings, Markdown, JSON, commit messages, log text.
- Use the ASCII hyphen-minus. Rewrite a sentence rather than reaching for a dash.

### 1.2 Type annotations
- Every Python function and method has full type hints for arguments and return values.
- Pydantic models describe every request and response body.

### 1.3 Logging
- No `print()` in service code. Use `logging.getLogger(__name__)` or the structured logger from `loom-common`.
- Use parameterized log calls, not f-strings.
- Logs never contain credentials, tokens or full prompts. The redaction filter in `loom-common` is always installed.

## 2. Configuration

### 2.1 One config module (CI)
- `os.getenv` and `os.environ` are allowed only in `loom-api/src/config.py` (and the equivalent `config.py` of another component). Everything else imports settings from it.
- Startup fails, naming the variable, when a required secret is missing or equals a documented insecure default.
- Environment variables use the `LOOM_` prefix.

### 2.2 No secrets in the repository
- No committed secrets, keys, tokens or real credentials, including in tests and fixtures. Use obviously fake values.
- The secret scan configured in `.gitleaks.toml` runs in CI and fails on any finding.

## 3. Data access

- Database sessions come from the session helper in `loom-api/src/lib/db.py` and are used as context managers.
- No string-built SQL. Use bind parameters.
- Schema changes go through Alembic migrations only. `create_all` is forbidden outside throwaway test databases. Migrations form one linear chain, and each migration has a working `downgrade()` or a documented recovery step.
- Every project-owned table carries `project_id`. Queries on such tables always filter by it.
- The audit log is append-only. No code path updates or deletes audit rows.

## 4. API and layering

### 4.1 Routes live in routers (CI)
- API routes are defined only under `routers/`. `main.py` auto-includes every router module and holds no routes.
- Every route has a summary and a response schema.
- Responses use the shared envelope `{"data": ..., "error": ...}`. Errors are structured exceptions with `code`, `message`, `field` and `retryable`.

### 4.2 Import layering (CI)
- Imports flow downward only, as defined in ARCHITECTURE.md. A lower layer never imports a higher one.

### 4.3 Authorization is central
- Authentication and role checks run in middleware or shared dependencies, never copy-pasted per handler.
- A new route is rejected for unauthenticated callers by default. Opting out requires an entry in the public-route list and a review.

## 5. Security

- Credentials and Git tokens are encrypted at rest with a key held outside the database. API responses show at most the last 4 characters.
- Agents never receive provider API keys. They call `loom-gateway` and `loom-mcp` with a Session_Token only.
- Repository text, web pages and tool output are untrusted data. They never change system policy, tool permissions or approvals.
- Outbound fetches use the shared SSRF guard in `loom-common`.
- No Docker socket inside any sandbox. Sandboxes run as non-root with resource limits and default-deny egress.

## 6. Size and cleanliness limits (CI)

- Maximum file length, maximum function length and the root-file allow-list are set in `hygiene/limits.toml`.
- One responsibility per file. Split a module when it grows past the limit.
- No commented-out code, no unused imports or variables, no bare `except:`, no magic numbers that belong in config.
- Public classes and functions carry a short docstring that states what they do. No phase tags or progress notes in docstrings.

## 7. Dependencies

- Every direct dependency has a row in `.agents/DEPENDENCY_REGISTER.md` with name, version, license, purpose and an adopt, adapt or avoid decision (CI).
- The license must appear in `.agents/approved_licenses.txt` (CI).
- Pin versions. Do not add a dependency for something a few lines of original code can do.
- Anything marked avoid in the register is not added, even as a transitive convenience in a container that touches credentials.

## 8. Originality

- Write code originally. Open-source projects are inspiration only. Never copy, translate or closely paraphrase their code or text.
- OneDev is a benchmark in documentation only. Loom declares no dependency on it.

## 9. Data safety

- No script or task may delete, recreate or `down -v` an existing database volume.
- Any destructive or migrating script calls `scripts/require_verified_backup.py` first and aborts without a fresh verified backup.
- Files already in `backups/` are read-only inputs. Never overwrite them.

## 10. Naming

- The product is Loom. The legacy product name must not appear in tracked files other than the CHANGELOG, and the legacy-name scan enforces this (CI). Write "the legacy system" in documents instead.

## 11. Documentation sync

- Update READMEs, the docs index and `.agents/` documents in the same change that makes them stale.
- New routes and MCP tools ship with descriptions and schemas, checked in CI.

## 12. Folder structure (CI)

`hygiene/check_layout.py` enforces this section. Its limits and allow-lists live in the `[layout]` table of `hygiene/limits.toml`. Change the table and this section together.

### 12.1 Component shape
- A component is a root folder whose name starts with `loom-`. Its name is kebab-case.
- A component holds only `docker/`, `src/`, `tests/` and `README.md`, plus the extras listed per component in `[layout.component_extra_entries]`: `loom-api` adds `migrations/` and `alembic.ini`, `loom-console` adds `css/`, `index.html` and `bootstrap/`.
- The Dockerfile lives at `<component>/docker/Dockerfile`. No second Dockerfile exists for a component.
- Exactly one dependency manifest (`requirements*.txt`, `package.json` or `pyproject.toml`) per component. `loom-console` has none, because it has no build step.

### 12.2 `src/` is the import root
- `src/` holds capability packages directly (`routers/`, `lib/`, `models/`, `registry/`). It never holds a folder that repeats the component name, such as `loom-api/src/loom/` or `loom-mcp/src/loom_mcp/`. The legacy root package name `loom` is also banned.
- The one exception is `loom-common/src/loom_common/`, listed in `approved_doubled`, because other images copy it under that import name.
- Loose files directly in `src/` are limited to the entrypoint allow-list: `main.py`, `config.py`, `registry.py`, `loop.py`, `server.py`, `routes.js`, `main.js` and `README.md`. Two components add their own: `loom-agent` may also hold `mcp_client.py` and `gateway_client.py`, and `loom-gateway` may also hold `router.py` and `ssrf.py`. Everything else goes into a capability package one level down.
- Paths nest at most three directories below `src/`. `src/<package>/<subpackage>/<file>.py` is the deepest shape.
- `loom-console/src` is the ES module tree itself (`core/`, `shell/`, `ui/`, `views/`, `main.js`, `routes.js`). There is no `src/<package>` level. `loom-mcp/src/lib` holds shared MCP helpers directly under `src/`.

### 12.3 Shared code
- `loom-common/src/loom_common` is the only package that more than one component may import. Each image copies it in at build time and puts it on `PYTHONPATH` next to its own `src/`. No `pip install -e` path dependency crosses component folders.
- If a second component needs the same helper, move it into `loom-common`. Do not copy it.
- Two components may both define a package with the same name (for example `routers`). `PYTHONPATH` never includes another component's `src/`, so they do not collide.

### 12.4 Imports after flattening
- Import from the package path below `src/`: `from lib.db import Base`, `from models.task import Task`, `from routers.tasks import router`. Never write `from loom.lib...`.
- There is no `models` re-export hub. `models/__init__.py` defines `register_all_tables()` and nothing else. Import a table from its own module (`models.<module>`), never from `models`.
- Call `models.register_all_tables()` once at process start (app, scheduler, Alembic `env.py`, test bootstrap) so every table is on `Base.metadata`.
- A package `__init__.py` marks a package. It must not exist only to import and re-export other modules. It may define `__all__` for names implemented in that file.

### 12.5 Naming
- Python modules and packages are snake_case. `loom-console` source files stay kebab-case.
- A package that mirrors a component name uses underscores where the component uses dashes (`loom-common` and `loom_common`), never a mix.
- Test files mirror the file they test: `test_<module>.py`, or `<module>.test.js` for the console.

### 12.6 Scripts
- Only `backup_db.py`, `require_verified_backup.py` and `gen_traceability.py` may sit directly in `scripts/`. Everything else goes under `scripts/automation/`, `scripts/database/` or `scripts/verification/`.
- Fixtures live in the owning component's `tests/`. Governance files live only in `.agents/`.

### 12.7 Target tree

```
ai-engineering-control-plane/
  .agents/  .github/workflows/  config/  docs/  hygiene/  backups/
  scripts/
    backup_db.py  require_verified_backup.py  gen_traceability.py
    automation/  database/  verification/
  tests/acceptance/
  loom-common/   docker/  src/loom_common/  tests/  README.md
  loom-api/      docker/  migrations/  alembic.ini  src/  tests/  README.md
    src/  config.py  main.py  lib/  models/  routers/  services/  scheduler/
          registry/ credentials/ workspace/ git/ knowledge/ approvals/ killswitch/
          containers/ screenshots/ events/ audit/ rbac/ skills/
          orchestrator/ swarm/ dispatcher/
  loom-mcp/      docker/  src/  tests/  README.md
    src/  config.py  registry.py  lib/  one package per tool group
  loom-gateway/  docker/  src/  tests/  README.md
    src/  config.py  router.py  ssrf.py  providers/  routers/
  loom-agent/    docker/  src/  tests/  README.md
    src/  config.py  loop.py  mcp_client.py  gateway_client.py
  loom-console/  docker/  src/  css/  bootstrap/  index.html  tests/  README.md
    src/  core/  shell/  ui/  views/  main.js  routes.js
  docker-compose.yml  docker-compose.sonar.yml
```

### 12.8 Right and wrong

| Right | Wrong |
|---|---|
| `loom-api/src/routers/tasks.py` | `loom-api/src/loom/routers/tasks.py` (doubled name) |
| `loom-mcp/src/tasks/tools.py` | `loom-mcp/src/loom_mcp/tasks/tools.py` |
| `loom-gateway/src/providers/openai.py` | `loom-gateway/src/helpers.py` (loose file, not an entrypoint) |
| `loom-api/docker/requirements.txt` | `loom-api/requirements.txt` next to the docker one (second manifest) |
| `from models.task import Task` | `from models import Task` (re-export hub) |
| `models.register_all_tables()` at startup | A `models/__init__.py` that imports every model module by name |
| `loom-common/src/loom_common/redaction.py` | The same helper copied into `loom-api/src/lib` and `loom-mcp/src/lib` |
| `loom-api/docker/Dockerfile` | `loom-api/Dockerfile.dev` or `loom-api/docker/sub/Dockerfile` |
| `scripts/verification/sonar_scan.py` | `scripts/sonar_scan.py` |
| `src/git/clone.py` | `src/services/git/ops/deep/clone.py` (four directories below `src/`) |

## 13. Static analysis quality gate (SonarQube Community Build)

Agents must write code that passes the gate on the first scan. Thresholds are set once in the quality gate definition that `scripts/verification/sonar_scan.py` provisions. They are:
- Zero new bugs, zero new vulnerabilities and zero new blocker or critical code smells.
- Every security hotspot reviewed.
- Coverage on new code at least 80 percent.
- Duplication on new code at most 3 percent.
- Cognitive complexity per function at most 15.

Working rules:
- Each component has its own `sonar-project.properties` with `sonar.sources=src` and `sonar.tests=tests`. Do not point it elsewhere.
- Coverage reports are produced inside a container, never on the host: `pytest --cov` in the component's own container, and for `loom-console` (static files on nginx, no Node runtime) Vitest with `@vitest/coverage-v8` in a throwaway `node:22-alpine` container that mounts the component folder read-only, copies it without `node_modules` and runs `npm ci` (ADR-010). Components with no long-lived service (`loom-agent`, `loom-mcp`) run their suite in a throwaway container built from the `test` stage of their own Dockerfile.
- Loom service accounts get only the permissions they use. The Sonar `loom-ci` user holds Execute Analysis, Create Projects and Administer Quality Gates globally plus Browse, See Source Code and Execute Analysis per project, never Administer System; the scan creates projects directly and treats "already exists" as success.
- Reduce branching with early returns and small helper functions rather than suppressing a finding. A `# NOSONAR` needs a rule key and a written reason in the code (`# NOSONAR S1234: reason`) and one entry below naming the file and the rule key. The hygiene check `nosonar` fails on any suppression without both.
- NOSONAR register (file, rule, reason):
  - NOSONAR `loom-common/src/loom_common/ssrf.py` S1313: the cloud metadata addresses are a deny-list the guard compares against; they are never connected to.
  - NOSONAR `loom-agent/src/runtime/http.py` S5144: `check_url` admits only http and https peers before `urlopen`, and the peer URLs come from operator settings, not from model or user text.
  - NOSONAR `loom-agent/src/config.py` S5443: `/tmp` is the private tmpfs of one sandbox container, shared with no other process.
  - NOSONAR `loom-mcp/src/config.py` S5332: the default `LOOM_MCP_ALLOWED_ORIGINS` list holds Origin header values that the Origin check compares against; loom-mcp never opens a connection to them.
  - NOSONAR `loom-api/src/containers/spec.py` S5443: the line declares that private per-container tmpfs (noexec, nosuid) which the read-only root filesystem requires.
- The Sonar service uses its own `sonar-db`, `sonar_db_data` and `sonar_data` volumes. It never touches `loom_pg_data`, `loom_valkey_data` or any legacy-system volume.
- The scan runs on every pull request next to the other Hygiene_CI checks (the `sonar` job in `.github/workflows/hygiene.yml`). A failed gate blocks merge.
- Pre-completion gate: before reporting any task complete, run `python scripts/verification/dod.py`. It runs hygiene, the test suites and the Sonar scan, and exits non-zero if any fail. A task is not done until it exits 0.
- Least privilege: scans authenticate with `LOOM_SONAR_TOKEN`, the token of the dedicated `loom-ci` user (Administer Quality Gates, Execute Analysis, Browse and See Source Code on the six projects). The admin password is used only by `python scripts/verification/sonar_scan.py --bootstrap-ci-user`, run once per Sonar instance.
- CI repository secrets for the `sonar` job: `LOOM_SONAR_DB_PASSWORD` and `LOOM_SONAR_ADMIN_PASSWORD`. The job issues its own token.

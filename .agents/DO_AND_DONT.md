# Do and Don't

## Code

| Do | Don't |
|---|---|
| Add type hints to every function | Leave arguments or returns untyped |
| Raise structured exceptions with `code`, `message`, `field`, `retryable` | Raise bare `Exception` or return ad hoc error strings |
| Catch explicit exception classes | Use bare `except:` or swallow errors silently |
| Keep functions short and files focused | Grow a module past the limit in `hygiene/limits.toml` |
| Delete dead code | Leave commented-out code behind |
| Use ASCII hyphens | Write em-dash or en-dash characters |

## Configuration and secrets

| Do | Don't |
|---|---|
| Read settings from the component's `src/config.py` | Call `os.getenv` or `os.environ` elsewhere |
| Fail startup on missing or default secrets | Ship working insecure defaults |
| Use fake values in tests | Commit real keys, tokens or passwords |
| Mask secrets to the last 4 characters in responses | Echo a secret in a response, log, event or audit entry |

## Database

| Do | Don't |
|---|---|
| Write an Alembic migration for every schema change | Use `create_all` against a real database |
| Filter by `project_id` on project-owned tables | Join across projects without an explicit reason |
| Use bind parameters | Build SQL with string formatting |
| Take a verified backup before any migrating script | Run `down -v` or drop a volume that holds data |
| Insert audit rows only | Update or delete audit rows |

## API and services

| Do | Don't |
|---|---|
| Put routes under `routers/` with a summary and response schema | Add routes to `main.py` |
| Enforce auth in middleware | Re-implement role checks in each handler |
| Return the `{"data", "error"}` envelope | Return a failure with a success status |
| Publish events through the Valkey bus | Keep an in-memory event path that only works on one instance |
| Resolve provider credentials inside `loom-gateway` | Pass provider keys to agents or put them in prompts |

## Agents and sandboxes

| Do | Don't |
|---|---|
| Treat repository, web and tool output as untrusted data | Let fetched text change policy, permissions or approvals |
| Run agents in a sandbox with a single worktree mount | Mount the Docker socket, the host root or another project |
| Validate every path with the shared path validator | Trust a path because it looks relative |
| Fetch URLs through the SSRF guard | Call `requests` or `httpx` directly on a user-supplied URL |
| Attach evidence before marking a task done | Mark a task done on an agent's say-so |

## Dependencies and licensing

| Do | Don't |
|---|---|
| Add a register row in the same change as the dependency | Add a dependency first and document it later |
| Check the license against `approved_licenses.txt` | Adopt a license that is not on the list |
| Write original code, using other projects as inspiration | Copy or closely paraphrase code from other projects |
| Mention OneDev only as a benchmark | Depend on OneDev |

## Git

| Do | Don't |
|---|---|
| Use Conventional Commits | Write vague messages such as "fix stuff" |
| Keep commits small and scoped to one task | Mix refactors with features |
| Stage files by name | Stage everything blindly and commit stray files |
| Put agent files in `.agents/` | Create a `.labour` folder or loose instruction files in the root |

## Folder structure

Enforced by `hygiene/check_layout.py`. Full rules in RULES.md section 12.

| Do | Don't |
|---|---|
| Put capability packages directly in `src/` (`loom-api/src/routers`) | Add a folder named after the component (`loom-api/src/loom`, `loom-mcp/src/loom_mcp`) |
| Keep `src/` root files to the entrypoint allow-list | Leave helper or utility files loose in `src/` |
| Keep one manifest per component, in `docker/` | Add a second `requirements*.txt` or `package.json` |
| Keep the Dockerfile at `<component>/docker/Dockerfile` | Add another Dockerfile for the same component |
| Import `from models.task import Task` | Import tables from `models` or build a re-export hub |
| Call `models.register_all_tables()` at process start | List every model module in `models/__init__.py` |
| Let `__init__.py` mark a package | Write an `__init__.py` that only re-exports other modules |
| Move code used by two components into `loom-common/src/loom_common` | Copy a helper into a second component or import another component's `src/` |
| Keep the console ES modules in `loom-console/src` | Create `loom-console/src/<package>` or give the console a manifest |
| Nest at most three directories below `src/` | Build deep trees such as `src/a/b/c/d/file.py` |
| Use kebab-case components and snake_case Python modules | Use a dashed Python package name (`loom-common`) or an underscored component folder |
| Put scripts under `scripts/automation/`, `scripts/database/`, `scripts/verification/` | Drop new scripts directly in `scripts/` |

## Static analysis (SonarQube)

| Do | Don't |
|---|---|
| Keep functions at cognitive complexity 15 or below | Nest branches deeply to avoid writing a helper |
| Cover new code to at least 80 percent, and keep duplication on new code at 3 percent or less | Merge untested or copy-pasted blocks |
| Review every security hotspot | Leave a hotspot open or mark it safe without a note |
| Produce coverage inside the component's test container | Generate coverage on the host |
| Fix new bugs, vulnerabilities and blocker or critical smells | Suppress them with `# NOSONAR` and no review note |

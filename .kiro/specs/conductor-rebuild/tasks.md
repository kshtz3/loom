# Implementation Plan: Conductor Rebuild

## Overview

Most of Conductor is built and running (tasks 1 to 12, marked done). The remaining tasks fix two defects (MCP server crash, duplicated runner result text), add verification scripts and Backend tests with two small testability changes, build the console JavaScript application, and write bootstrap prompts, documentation and agent rules.

Language: Python 3.12 (Backend, MCP, tests), Python 3.13 standard library (host runner and verification scripts), vanilla JavaScript ES modules, HTML and CSS (console, no build step).

Ground rules for every task:

- Never run `python -m conductor.maintenance.seed` (it wipes the live Mission).
- Never edit files under `C:\MyProjects\Zion\content-factory`.
- Never `pip install` on the host. Backend tests run with `docker exec conductor-api python -m pytest /app/tests -p no:cacheprovider -q`.
- Do not restart `conductor-api`, `conductor-db` or the host runner while runs are active; tell the user when a restart is needed.
- No em-dash (U+2014) or en-dash (U+2013) characters in any file. Files under 300 lines, functions under 50 lines.
- Read the field names in design.md "HTTP API (the console contract)" or in `conductor-api/src/conductor/lib/serialize.py` before writing a console view.

## Tasks

- [x] 1. Backend foundation: configuration, database, auth and errors
  - `conductor-api/src/conductor/config.py`, `main.py`, `lib/auth.py`, `lib/db.py`, `lib/exceptions.py`, `lib/schemas.py`, `lib/serialize.py`, `lib/timeutil.py`
  - _Requirements: 1.1, 1.2, 2.2, 4.3, 4.5, 4.6, 4.9, 5.1, 5.3, 5.6, 44.5_

- [x] 2. Domain models and Alembic migration 0001
  - `models/agent.py`, `project.py`, `work.py`, `run.py`, `comms.py`, `system.py`; `migrations/versions/0001_initial_schema.py`; `alembic upgrade head` runs before uvicorn
  - _Requirements: 6.1, 6.2, 6.3, 6.6, 13.2_

- [x] 3. Domain services
  - `services/projects.py`, `agents.py`, `tasks.py`, `runs.py`, `messages.py`, `events.py`, `settings_store.py`, `system.py`, `scope.py`
  - _Requirements: 8.1, 8.3, 9.1, 9.3, 13.1, 13.3, 16.1, 16.2, 17.2, 17.3, 17.4, 17.5, 29.4, 29.5, 29.7, 42.1, 42.2_

- [x] 4. HTTP routers and WebSocket event stream
  - `routers/system.py`, `projects.py`, `agents.py`, `tasks.py`, `runs.py`, `missions.py`, `orchestrator.py`, `operations.py`, `stream.py` (`/ws/events` with token handshake and replay after the last event id)
  - _Requirements: 2.2, 41.1, 41.5, 43.1, 43.4, 43.5_

- [x] 5. Persistent Scheduler engine and jobs
  - `scheduler/engine.py` (`next_run_at`, `FOR UPDATE SKIP LOCKED`, pause, run now, stale marker recovery) and `scheduler/jobs.py` (dispatcher, watchdog, mission_planner, mission_monitor, log_retention)
  - _Requirements: 32.1, 32.2, 32.3, 32.4, 32.7, 32.8_

- [x] 6. Orchestrator modules
  - `orchestrator/policy.py`, `llm.py`, `context.py`, `planner.py`, `dispatcher.py`, `lifecycle.py`, `watchdog.py`, `missions.py`, `chat.py`, `capacity.py`, `prompts.py`
  - _Requirements: 21.1, 21.2, 21.3, 23.1, 23.12, 26.1, 26.2, 26.4, 27.1, 27.2, 33.1, 47.1, 47.2, 47.9, 47.12, 48.1_

- [x] 7. Seed maintenance and seed configuration
  - `maintenance/seed.py` with `--confirm-wipe`; `config/seed.example.json` and `config/seed.json`
  - _Requirements: 7.3, 7.4, 7.6, 7.7_

- [x] 8. MCP server toolset
  - `conductor-mcp/src/conductor_mcp/server.py` and `client.py`: register, heartbeat, get_inbox, ack_message, send_message, my_tasks, ready_tasks, get_task, claim_task, report_progress, complete_task, create_subtask, list_projects, project_context, mission_status, wait_for_work
  - _Requirements: 34.1, 34.2, 34.5_

- [x] 9. Host runner and start and stop scripts
  - `scripts/automation/conductor_runner.py` (Cline CLI 3.0.74, 6 slots, `X-Runner-Token`), `start-runner.ps1`, `stop-runner.ps1`
  - _Requirements: 20.1, 20.2, 20.4, 20.5, 48.7_

- [x] 10. Docker compose deployment
  - Compose project `conductor` with `conductor-db`, `conductor-api` on 127.0.0.1:7050 and `conductor-mcp` on 127.0.0.1:7051/mcp; `.env.example`
  - _Requirements: 1.2, 5.2, 44.7_

- [x] 11. Console shell and base styles
  - `conductor-console/index.html`, `css/tokens.css`, `css/base.css`, `css/components.css`
  - _Requirements: 35.1, 36.1, 36.3, 36.7_

- [x] 12. Live end-to-end verification of the headless flow
  - Content_Factory Mission planned by qwen2.5:7b; 6 parallel workers; implement, independent review, approve and done verified
  - _Requirements: 47.1, 47.9, 49.6_

- [x] 13. Fix the MCP server crash
  - [x] 13.1 Pin pydantic for the MCP image and rebuild only conductor-mcp
    - Add `pydantic==2.11.4` to `conductor-mcp/docker/requirements.txt` (cause: `mcp==1.9.4` imports `eval_type_backport`, which newer pydantic removed; see design D12)
    - Rebuild and restart only this container: `docker compose up -d --build --no-deps conductor-mcp`
    - Confirm `docker logs --tail 20 conductor-mcp` shows the server listening and that `http://127.0.0.1:7051/mcp` answers (any HTTP status other than a connection error)
    - _Requirements: 34.1, 34.2_

- [x] 14. Fix duplicated final text in the host runner result
  - [x] 14.1 Add `result_parts` and `compose_result` to `scripts/automation/conductor_runner.py` and use them in `Execution.finish()`
    - Rules from design "Host runner": strip texts, drop empty texts, drop texts equal to or contained in `final`, drop repeats, keep the last 3 in order, `final` first when non-empty
    - Replace `"\n\n".join([final] + self.texts[-3:])` with `compose_result(final, self.texts)`
    - Do not restart the runner; the fix takes effect at the next runner start
    - _Requirements: 20.2_

  - [x] 14.2 Write unit tests for the runner result composition
    - Create `scripts/automation/tests/__init__.py` and `scripts/automation/tests/test_conductor_runner.py` using `unittest` only; import the runner module by adding `scripts/automation` to `sys.path`
    - Cases: last streamed text equals final (final appears once); a streamed text contained in final is dropped; final empty keeps the last 3 distinct texts; more than 3 extras keeps the last 3; whitespace-only texts dropped
    - Run with `python -m unittest discover -s scripts/automation/tests -v`
    - _Requirements: 20.2_

  - [x] 14.3 Write randomized property test for runner result composition
    - **Property 8: Runner result text has no duplicates of the final report**
    - File `scripts/automation/tests/test_runner_result_property.py`; seeded `random.Random` loop of at least 100 cases, generating texts that sometimes equal, contain or are contained in final; tag comment `# Feature: conductor-rebuild, Property 8: Runner result text has no duplicates of the final report`
    - **Validates: Requirements 20.2, 30.2**

- [x] 15. Verification scripts
  - [x] 15.1 Write `scripts/verification/check_dashes.py`
    - Standard library only; walk the repository, skip `backups/`, `runner-logs/`, `__pycache__/`, `.hypothesis/` and binary files (`.zip`, `.dump`, images); report `path:line` for U+2013 and U+2014; exit 1 on any hit
    - _Requirements: 4.8, 4.10_

  - [x] 15.2 Write `scripts/verification/check_standards.py`
    - File length under 300 lines for `.py`, `.js`, `.css`, `.html`; Python functions under 50 lines via `ast` (`end_lineno - lineno + 1`); JavaScript functions under 50 lines with a brace-matching scan of `function` declarations and arrow functions with block bodies; no `print(` in `conductor-api/src` and `conductor-mcp/src`; no `os.environ` or `os.getenv` in `conductor-api/src` outside `config.py`
    - Report `path:line: rule` for each violation and exit 1 when any exist
    - _Requirements: 4.1, 4.2, 4.4, 4.5, 4.10_

  - [x] 15.3 Write `scripts/verification/smoke_test.py`
    - Standard library only; read `CONDUCTOR_API_TOKEN` and `CONDUCTOR_URL` from `.env` (default `http://127.0.0.1:7050`), never print the token
    - Read-only checks: `/health` ok; `/api/meta` version equals `VERSION`; `/api/system/status` has `database` true and scheduler not stale; 200 from `/api/projects`, `/api/agents`, `/api/tasks?limit=5`, `/api/missions`, `/api/scheduler/jobs`, `/api/settings`, `/api/orchestrator/status`, `/api/events?limit=5`; 401 from `/api/agents` without a token; 404 with `{"error": "not_found"}` for `/api/tasks/does-not-exist`; `/` and every file under `conductor-console/js/` and `conductor-console/css/` return 200; port 7051 `/mcp` answers
    - Print one PASS or FAIL line per check, list failures at the end, exit 1 on any failure
    - _Requirements: 4.9, 44.5, 45.5, 45.7_

  - [x] 15.4 Write `scripts/verification/verify.ps1`
    - Run `check_dashes.py`, `check_standards.py`, the runner unit tests, `docker exec conductor-api python -m pytest /app/tests -p no:cacheprovider -q` and `smoke_test.py`; print a summary and exit non-zero when any step fails
    - _Requirements: 45.4, 45.7_

- [x] 16. Backend testability changes and tests
  - [x] 16.1 Create `conductor-api/tests/conftest.py` with an isolated test database
    - Before importing `conductor`, derive the test URL from `CONDUCTOR_DATABASE_URL` by replacing the database name with `conductor_test`; abort with `pytest.exit` if the resulting name is `conductor`
    - Create `conductor_test` if missing (psycopg autocommit connection to the `postgres` database), set `os.environ["CONDUCTOR_DATABASE_URL"]`, then import `conductor.models` and run `Base.metadata.create_all`
    - Provide fixture `db_clean_jobs` that deletes all rows from `jobs` before and after a test
    - _Requirements: 45.2, 45.4_

  - [x] 16.2 Harden `planner._validate_item` and `validate_plan` against wrong-typed model fields
    - Non-list `touches`, `acceptance` or `depends_on` is treated as an empty list; non-integer or bool `priority` becomes 3; non-list `tasks` is treated as an empty list
    - Keep behavior for well-formed input unchanged and keep the file under 300 lines
    - _Requirements: 23.2, 23.3_

  - [x] 16.3 Extract `parse_verdict(text: str) -> tuple[str, str]` in `orchestrator/lifecycle.py`
    - Returns the upper-cased verdict and stripped notes of the last `VERDICT` regex match, else `("", "")`; `apply_review` calls it with no behavior change
    - _Requirements: 29.9, 30.4_

  - [x] 16.4 Write property test for touches normalization
    - **Property 1: Touches normalization is canonical and idempotent**
    - File `conductor-api/tests/test_scope_normalize.py`; Hypothesis, `max_examples=100`, tag comment `# Feature: conductor-rebuild, Property 1: Touches normalization is canonical and idempotent`
    - **Validates: Requirements 9.3**

  - [x] 16.5 Write property test for unsafe touches rejection
    - **Property 2: Unsafe touches are always rejected**
    - File `conductor-api/tests/test_scope_safety.py`; generators for leading `/`, drive letters such as `C:`, `..` segments with either separator, and plain relative paths
    - **Validates: Requirements 9.3, 23.12**

  - [x] 16.6 Write property test for touches overlap
    - **Property 3: Overlap matches the segment-prefix model**
    - File `conductor-api/tests/test_scope_overlap.py`; compare `scope.overlap` with an independent segment-prefix model; include `""` and sibling names with shared prefixes (`cf-api`, `cf-api2`); add examples for `effective_touches` fallback to component and then to `""`
    - **Validates: Requirements 23.7, 28.6, 29.8, 47.5**

  - [x] 16.7 Write property test for plan validation invariants
    - **Property 4: Validated plans satisfy every task invariant**
    - File `conductor-api/tests/test_planner_invariants.py`; generate plan dicts mixing valid items, non-dict items, short titles, unknown components, unsafe touches, forward and self dependencies, wrong-typed fields; `max_tasks` 1 to 20
    - **Validates: Requirements 22.5, 23.2, 23.4, 23.8, 47.4**

  - [x] 16.8 Write property test for plan validation accounting
    - **Property 5: Every examined plan item is accepted or rejected with a reason**
    - File `conductor-api/tests/test_planner_accounting.py`
    - **Validates: Requirements 24.1, 23.3**

  - [x] 16.9 Write property test for Runtime_Setting coercion
    - **Property 6: Runtime_Setting coercion enforces types and ranges**
    - File `conductor-api/tests/test_settings_coercion.py`; integers around each range bound, bools for int keys, non-bools for `review_enabled` and `emergency_stop`; examples for `orchestrator_model` (blank rejected, value stripped)
    - **Validates: Requirements 5.4, 5.5**

  - [x] 16.10 Write property test for review verdict parsing
    - **Property 7: The last review verdict decides**
    - File `conductor-api/tests/test_review_verdict.py`; noise without the word VERDICT, multiple verdict lines, mixed case; example for text with no verdict returning `("", "")`
    - **Validates: Requirements 29.9, 30.4**

  - [x] 16.11 Write Scheduler integration tests against PostgreSQL
    - File `conductor-api/tests/test_scheduler.py` using `db_clean_jobs`; the seven examples in design "Scheduler integration examples" (claim once with `next_run_at = now + interval`, no second claim, paused and disabled skipped, stale marker reclaimable, `_record` counters, `ensure_jobs` restart recovery, `run_now`)
    - _Requirements: 32.2, 32.3, 32.4, 32.5, 32.8, 45.2_

- [x] 17. Checkpoint - Backend tests and verification scripts
  - Run the runner unit tests, the container pytest suite, `check_dashes.py`, `check_standards.py` and `smoke_test.py`. Ensure all tests pass, ask the user if questions arise.

- [x] 18. Console core modules
  - [x] 18.1 Write `conductor-console/css/views.css`
    - Layouts for kanban columns (horizontal scroll inside the board only), chat panel, mission panels, agent and project cards, feed, pills, drawer content
    - Opaque panel fallback under `@supports not (backdrop-filter: blur(1px))` and `@media (prefers-reduced-transparency: reduce)`; keep text contrast at 4.5:1 or more; no page-level horizontal scroll from 768 px
    - _Requirements: 36.1, 36.2, 36.5, 36.6_

  - [x] 18.2 Write `conductor-console/js/core/api.js`
    - Token functions on localStorage key `conductor.token`; `api(method, path, body)` with header `X-Conductor-Token`; `ApiError {status, code, message}` that reads `detail` as a string or as the FastAPI validation list; dispatch `conductor:unauthorized` on 401; helpers `get`, `post`, `patch`, `put`, `del`, `download(path, filename)` through a Blob URL
    - _Requirements: 35.3, 35.6, 44.1, 44.2, 44.3_

  - [x] 18.3 Write `conductor-console/js/core/format.js` and `conductor-console/js/ui/dom.js`
    - `format.js`: relative and absolute time, duration, bytes, percent, and status maps that return `{label, cls}` for task, run, mission, agent state, message, job outcome and health
    - `dom.js`: `h(tag, attrs, ...children)` that sets text through `textContent`, plus `clear(node)`; no `innerHTML` with data
    - _Requirements: 36.4_

  - [x] 18.4 Write `conductor-console/js/core/store.js`
    - State `{status, projects, agents, project, connection, lastEventId}`; `subscribe(key, fn)`; `set`; bus `on(type, fn)` and `emit`; `loadSnapshot()` fetching `/api/system/status`, `/api/projects`, `/api/agents` in parallel; project context persisted under `conductor.project` and reset to `""` when the project no longer exists
    - _Requirements: 10.2, 10.3, 10.4, 10.5, 41.3_

  - [x] 18.5 Write UI helpers `js/ui/toast.js`, `js/ui/modal.js`, `js/ui/drawer.js`, `js/ui/states.js`
    - `toast(message, kind)`; `modal(renderFn)` with focus trap and Escape to close; `confirmAction({title, target, verb})` returning a Promise of boolean and naming the target; `promptText({title, label, secret})`; `openDrawer(renderFn)` and `closeDrawer()`; `emptyState(what, how)`, `errorState(message, retry)`, `loading()`
    - _Requirements: 35.5, 35.6, 35.7, 36.3_

  - [x] 18.6 Write `conductor-console/js/core/ws.js`
    - Connect to `ws(s)://<host>/ws/events`, send `{token, after}`, handle `hello` (connection `live`, reset attempts, `store.loadSnapshot()`), `event` (advance `lastEventId`, emit), `signal` (emit), `ping` (ignore); reconnect with exported `backoffDelay(attempt) = min(30000, 1000 * 2 ** attempt)`; on close code 4401 stop and dispatch `conductor:unauthorized`
    - _Requirements: 41.2, 41.3, 41.4, 41.5_

  - [x] 18.7 Write `conductor-console/js/core/router.js` and `conductor-console/js/routes.js`
    - Hash routes from design (`#/command` default, `#/missions/<id>` with params); lazy `import()` per view; call the previous view's cleanup; mark the active nav link; move focus to `#main`; `errorState` with retry when a module fails to load or render
    - _Requirements: 35.2, 36.3_

  - [x] 18.8 Write `conductor-console/js/main.js`
    - Token gate (prompt when missing and on `conductor:unauthorized`), nav from `routes.js` with the attention count, project selector with "All projects", health pills (API, Database, Ollama, Model, Scheduler, Runner, Live connection), version label, Emergency_Stop button with confirm and `#estop-banner` while active, start `ws.js` and the router
    - _Requirements: 10.1, 12.7, 37.1, 41.4, 44.2_

- [x] 19. IDE bootstrap prompts
  - [x] 19.1 Write `conductor-console/bootstrap/kiro.md`, `vscode-cline.md` and `antigravity-cline.md`
    - One prompt per agent id (`kiro`, `vscode-cline`, `antigravity-cline`) with display name and IDE; no token, no role; the loop from design: `register`, then `wait_for_work`, `ack_message`, `get_task`, `claim_task`, work inside touches after reading `.agents/RULES.md`, `report_progress`, `complete_task`, repeat; never commit, push or rewrite other agents' changes
    - _Requirements: 13.2, 44.1, 46.4_

- [ ] 20. Console views
  - [x] 20.1 Write shared live log panel `js/views/run-log.js`
    - `mountRunLog(container, runId)` polls `/api/runs/{id}/logs?after=<last id>` on `run.log` signals for that run and every 5 s; appends lines styled by kind (`l-text`, `l-tool`, `l-error`); keeps auto-scroll unless the user scrolled up; returns a cleanup function
    - _Requirements: 20.6, 47.11_

  - [x] 20.2 Write Command Center view `js/views/command.js`
    - KPIs from `/api/system/status` (tasks by status, active runs, capacity with limiting factor, IDE capacity), project autonomy, pause and Emergency_Stop state, agents grouped by state, attention list with links, live feed from `/api/events?limit=50` plus bus events excluding noise kinds
    - _Requirements: 37.1, 37.2, 37.3, 37.4, 37.5, 37.6_

  - [x] 20.3 Write Orchestrator view `js/views/orchestrator.js`
    - Model select from `/api/orchestrator/models` saved with PATCH `/api/settings {orchestrator_model}` (show the Ollama error on 503); health from `/api/orchestrator/status`; policy text and version; decisions list filtered by project with accepted, rejected and error; "Run cycle now"; mounts the chat panel from `orchestrator-chat.js`
    - _Requirements: 21.5, 22.8, 24.4, 26.1, 26.3, 26.6_

  - [x] 20.4 Write chat and mission submit panel `js/views/orchestrator-chat.js`
    - Chat history from GET `/api/orchestrator/chat?project_id=`, send with POST and a thinking state, failure reason on error; mission form (project, goal 10 to 4000 chars, autostart with a note that it turns Autonomous_Mode ON) posting `/api/missions` and navigating to `#/missions/<id>`
    - _Requirements: 27.1, 27.2, 27.10, 47.1_

  - [ ] 20.5 Write Mission monitor view `js/views/mission.js`
    - List from `/api/missions?project_id=`; detail from `/api/missions/{id}` with summary, plan rounds and rejected items, progress bar, `by_status`, `by_component` and `by_agent` tables, blockers with retry, active runs with `run-log.js` panels; cancel after confirm; refresh on `mission.`, `task.` and `run.` events
    - _Requirements: 47.11_

  - [x] 20.6 Write Agents view `js/views/agents.js`
    - Capacity card (factors, limiting factor, IDE and total capacity); agent cards with runtime label, IDE, model, state and reason, active over `max_concurrency`, heartbeat and activity times; accepting-work switch and concurrency input (PATCH), send prompt (POST `/api/messages`), copy bootstrap prompt from `bootstrap/<id>.md`, remove after confirm; drop a card on `agent.removed`
    - _Requirements: 16.4, 16.5, 17.1, 17.7, 17.8, 20.7, 38.1, 38.2, 38.3, 48.2, 48.8_

  - [ ] 20.7 Write Task board view `js/views/tasks.js`
    - Kanban columns ready, assigned, running, review, blocked, done, failed, cancelled with counts and empty states; filters project (global), agent, mission, status, text; cards with component, priority, assignee, attempts, dependencies, verdict and mission; create and edit form (POST and PATCH `/api/tasks`); retry and cancel with confirm; click opens `task-detail.js`
    - _Requirements: 29.7, 39.1, 39.2, 39.3, 39.5_

  - [ ] 20.8 Write Task drawer `js/views/task-detail.js`
    - `openTask(id)` loads `/api/tasks/{id}`; shows fields, acceptance, touches, dependencies, result, review verdict and notes, runs table, a `run-log.js` panel per selected run, mission link; retry and cancel actions
    - _Requirements: 30.6, 39.5_

  - [ ] 20.9 Write Projects view `js/views/projects.js`
    - Cards with paths, status and quality rules; autonomous switch and pause or resume (PATCH); authorized agents checklist (PUT `/api/projects/{id}/agents`); create form with the id pattern; edit form; delete after confirm naming the project; context preview
    - _Requirements: 8.1, 8.6, 11.1, 11.8_

  - [ ] 20.10 Write Scheduler view `js/views/scheduler.js`
    - Jobs table from `/api/scheduler/jobs`; stale banner when `last_tick_age_seconds` is null or above 12; pause and resume, enable and disable (confirm on disable), run now, interval edit 5 to 86400; refresh on `job.` events and `job.ran` signals
    - _Requirements: 32.9, 32.10_

  - [ ] 20.11 Write Messages view `js/views/messages.js`
    - Filters recipient, project and status; table with expandable body; compose form; acknowledge action; refresh on `message.new` signals
    - _Requirements: 16.4, 18.9_

  - [ ] 20.12 Write Activity view `js/views/activity.js`
    - Search `q`, project, kind prefix, client-side actor and time range filters, "Load older" paging; export JSON through `download('/api/events/export...')` and CSV built from loaded rows
    - _Requirements: 40.1, 40.2_

  - [ ] 20.13 Write Settings view `js/views/settings.js`
    - Token replace and clear; runtime settings form generated from `/api/settings` `values` and `ranges` (number inputs with min and max, switches for booleans, text for `orchestrator_model`) showing the saved value or the validation error; Emergency_Stop panel with confirm
    - _Requirements: 12.1, 12.6, 40.3, 40.4, 44.3_

- [ ] 21. Checkpoint - Console
  - Run `check_standards.py`, `check_dashes.py` and `smoke_test.py` (every console module is served). Open `http://127.0.0.1:7050`, check the token prompt, every view, project context persistence and reset, and reconnect by toggling the browser offline. Ensure all tests pass, ask the user if questions arise.

- [ ] 22. Documentation and agent rules
  - [ ] 22.1 Write `docs/ide-connection.md`
    - Per IDE (Kiro, VS Code Cline, Antigravity Cline): Wake_Up_Mode loop_prompt, supported and unsupported operations, known limits; the `conductor` streamableHttp entry for `C:\Users\Kshitiz Singh\.cline\data\settings\cline_mcp_settings.json` (url `http://127.0.0.1:7051/mcp`, timeout 1800); where to find the bootstrap prompts; do not edit the settings file from this task
    - _Requirements: 46.3_

  - [ ] 22.2 Write `docs/mcp-tools.md`
    - Every tool in `server.py` with parameters, result, error shape and the API operation it calls
    - _Requirements: 34.6_

  - [ ] 22.3 Write `docs/architecture.md` and `docs/operator-guide.md`
    - Architecture: components, ports, auth, control loop, task status model, data stores. Operator guide: missions, Autonomous_Mode, project pause, Emergency_Stop, retry of failed and blocked tasks, Scheduler controls, starting and stopping the runner, the seed wipe warning
    - _Requirements: 46.5_

  - [ ] 22.4 Write `README.md`, `conductor-api/README.md` and `conductor-mcp/README.md`
    - Purpose, architecture summary, ports, setup, configuration, run, test and verification commands; component purpose and layout
    - _Requirements: 2.1, 46.1_

  - [ ] 22.5 Write `DIRECTORY_MAP.md` and `CHANGELOG.md`
    - One line per top-level directory and service component; CHANGELOG in Keep a Changelog format with `1.0.0` listing the rebuild and audited defects fixed (the former product name appears only here)
    - _Requirements: 1.3, 2.4, 2.5, 46.2_

  - [ ] 22.6 Write `.kiro/steering/conductor-rules.md` and `.clinerules`
    - Rules: Requirement 4 code standards, Conventional Commits, directory layout, no seed runs on live data, no edits in content-factory from this repository's agents; `.clinerules` points to the steering file
    - _Requirements: 2.6_

- [ ] 23. Final checkpoint - All tests and smoke test
  - Run `powershell -File scripts/verification/verify.ps1` (dash scan, standards check, runner unit tests, container pytest suite, smoke test). Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for a faster MVP. Tests the user asked for (runner, scope overlap, planner validation, settings coercion, review verdict, Scheduler) are not optional.
- Each task references requirement clauses for traceability; deferred criteria are listed in design.md "Requirements coverage".
- Property tests use Hypothesis inside the `conductor-api` container with at least 100 examples; the runner property uses a seeded standard library loop on the host.
- The runner fix (14.1) and the planner and lifecycle changes (16.2, 16.3) take effect in the live system only after a restart; the API source is bind-mounted but uvicorn does not reload, so ask the user before restarting.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["13.1", "14.1", "15.1", "15.2", "16.1", "16.2", "16.3"] },
    { "id": 1, "tasks": ["14.2", "14.3", "15.3", "16.4", "16.5", "16.6", "16.7", "16.8", "16.9", "16.10", "16.11"] },
    { "id": 2, "tasks": ["15.4"] },
    { "id": 3, "tasks": ["17"] },
    { "id": 4, "tasks": ["18.1", "18.2", "18.3", "19.1"] },
    { "id": 5, "tasks": ["18.4", "18.5"] },
    { "id": 6, "tasks": ["18.6", "18.7"] },
    { "id": 7, "tasks": ["18.8"] },
    { "id": 8, "tasks": ["20.1", "20.2", "20.3", "20.4", "20.6", "20.7", "20.9", "20.10", "20.11", "20.12", "20.13"] },
    { "id": 9, "tasks": ["20.5", "20.8"] },
    { "id": 10, "tasks": ["21"] },
    { "id": 11, "tasks": ["22.1", "22.2", "22.3", "22.4", "22.5", "22.6"] },
    { "id": 12, "tasks": ["23"] }
  ]
}
```

# Design Document: Conductor Rebuild

## Overview

Conductor is a local AI engineering command center. A FastAPI Backend (container `conductor-api`) stores state in PostgreSQL 16 (`conductor-db`), runs a durable Scheduler with the Orchestrator jobs, publishes an Event_Stream over WebSocket and serves the Dashboard (the "console") from `conductor-console/`. An MCP server (`conductor-mcp`) exposes Conductor tools to IDE Team_Leads. A host runner (`scripts/automation/conductor_runner.py`) runs on Windows, claims headless runs and executes them with the Cline CLI in the project directory.

This document describes the system as it exists today and the remaining work. Most of the Backend, MCP server, host runner, seed configuration and console shell are already built and were verified end to end: a Content_Factory Mission planned by Ollama `qwen2.5:7b` runs 6 parallel headless Cline workers, and the implement, independent review, approve and done flow completes.

Remaining work:

1. Fix the duplicated final text in the host runner result.
2. Fix the `conductor-mcp` container crash found while reading the live system (see Decision D12).
3. Build the console JavaScript application and `css/views.css`.
4. Write IDE bootstrap prompts and the MCP connection guide.
5. Write repository documentation and agent working rules.
6. Add Backend tests and verification scripts, with two small Backend changes the tests need (planner input hardening and a `parse_verdict` helper).

### Design principles

- The model proposes, Conductor validates and executes. Model output is parsed against a JSON schema and validated by `planner.validate_plan`; no model text is executed.
- Deterministic rules do routine work. Dispatch, watchdog recovery, review routing and mission completion are rule based. The model is used only for Mission planning, replanning and Operator chat.
- One source of truth per concern: `config.py` for static configuration, `settings_store` for Runtime_Settings, the `events` table for the Audit_Log, the `jobs` table for the Scheduler.
- The console is a thin client: every control calls one documented API operation, and live updates arrive through `/ws/events`.

## Architecture

```mermaid
flowchart LR
    subgraph Host["Windows host"]
        Browser["Browser: console"]
        Ollama["Ollama :11434<br/>qwen2.5:7b / 3b"]
        Runner["Host runner<br/>conductor_runner.py<br/>6 slots"]
        ClineCLI["Cline CLI 3.0.74<br/>nemotron worker model"]
        IDEs["Kiro / VS Code / Antigravity<br/>Cline panels"]
        CF["content-factory repo"]
    end
    subgraph Docker["Docker compose project: conductor"]
        API["conductor-api :7050<br/>FastAPI + Scheduler + Orchestrator<br/>+ /ws/events + console"]
        MCP["conductor-mcp :7051/mcp<br/>FastMCP streamable HTTP"]
        DB[("conductor-db<br/>PostgreSQL 16")]
    end
    Browser -- "HTTP X-Conductor-Token, WS" --> API
    IDEs -- "MCP tools" --> MCP
    MCP -- "HTTP X-Conductor-Token" --> API
    Runner -- "HTTP X-Runner-Token<br/>hello / claim / logs / finish" --> API
    Runner -- "spawn per run, cwd = project root" --> ClineCLI
    ClineCLI -- "edits" --> CF
    API -- "plan / chat" --> Ollama
    API -- "read-only mount /projects" --> CF
    API --> DB
```

### Process and network layout (as built)

| Component | Where | Address | Auth |
|---|---|---|---|
| conductor-api | container | 127.0.0.1:7050 -> 8000 | `X-Conductor-Token` on `/api/*`; `X-Runner-Token` on `/api/runner/*`; token in first WS message |
| conductor-mcp | container | 127.0.0.1:7051 -> 8001, path `/mcp` | none on the loopback port; calls the API with the operator token from its environment |
| conductor-db | container | not published | password from `.env` |
| Ollama | host | host.docker.internal:11434 | none |
| Host runner | host | outbound to 127.0.0.1:7050 | runner token from `.env` |

### Control loop

```mermaid
sequenceDiagram
    participant Op as Operator (console)
    participant API as conductor-api
    participant Sch as Scheduler jobs
    participant LLM as Ollama
    participant Run as Host runner
    participant Cli as Cline CLI
    Op->>API: POST /api/missions {project_id, goal}
    API->>API: mission status=planning, project autonomous ON
    Sch->>API: mission_planner (every 10 s)
    API->>LLM: chat_json(PLAN_SCHEMA)
    LLM-->>API: plan JSON
    API->>API: validate_plan, create tasks, Decision record
    Sch->>API: dispatcher (every 15 s)
    API->>API: ready + deps done + no touches overlap -> Run(kind=implement)
    Run->>API: POST /api/runner/claim
    API-->>Run: runs with prompt, cwd, timeout
    Run->>Cli: cline --json --auto-approve -c cwd -t timeout prompt
    Run->>API: logs (every 2 s), finish {result_text}
    API->>API: lifecycle: queue review Run on another worker
    Run->>Cli: review prompt (read only)
    Run->>API: finish {result_text with VERDICT}
    API->>API: APPROVE -> done; CHANGES -> retry or failed
    Sch->>API: mission_monitor: completed or replanning
    API-->>Op: /ws/events events and signals
```

## Components and Interfaces

### Backend (`conductor-api/src/conductor/`), built

| Module | Responsibility |
|---|---|
| `config.py` | `Settings` (pydantic-settings, prefix `CONDUCTOR_`): database_url, api_token, runner_token, ollama_url, ollama_model, projects_mount, host_projects_dir, console_dir, version_file, seed_file, scheduler_tick_seconds; `version` read from VERSION |
| `main.py` | App assembly only: TokenAuth middleware, ConductorError handler, routers, Scheduler task in lifespan, static console mount |
| `lib/auth.py` | `TokenAuth` middleware and constant-time `token_ok` |
| `lib/db.py` | Engine, `SessionLocal`, `session_scope()` for background work, `get_db()` dependency |
| `lib/exceptions.py` | `ConductorError` base with `NotFoundError` 404, `ConflictError` 409, `ValidationFailed` 422, `ScopeViolation` 403, `EmergencyStopActive` 423, `OrchestratorUnavailable` 503 |
| `lib/schemas.py` | Request bodies (ProjectIn/Patch, AgentIn/Patch, TaskIn/Patch, AgentAction, MissionIn, MessageIn, ChatIn, JobPatch, Runner*) |
| `lib/serialize.py` | JSON views of rows; these field names are the console contract |
| `models/` | agent, project (+ ProjectAgent), work (Mission, Task), run (Run, RunLog, Runner), comms (Message, Event, Decision, ChatMessage), system (Job, Setting) |
| `services/` | projects, agents, tasks, runs, messages, events (record, signal, EventHub), settings_store, system (status, attention, emergency stop), scope (touches rules) |
| `orchestrator/` | policy (POLICY, PLAN_RULES, version 1.0.0), llm (Ollama chat, chat_json, list_models, health), context (repo context from read-only mount), planner (PLAN_SCHEMA, validate_plan, apply_plan), dispatcher, lifecycle (review routing and verdicts), watchdog, missions, chat, capacity, prompts |
| `scheduler/engine.py` | Tick loop; `claim_due()` selects due jobs `FOR UPDATE SKIP LOCKED`, sets `running_since` and `next_run_at = now + interval`; `_record()` stores outcome; `run_now()`; `ensure_jobs()` clears stale markers on start |
| `scheduler/jobs.py` | Jobs: dispatcher 15 s, watchdog 20 s, mission_planner 10 s, mission_monitor 30 s, log_retention 3600 s |
| `maintenance/seed.py` | Wipe and reseed with `--confirm-wipe` from `config/seed.json`. Must not be run while the live Mission runs |

### Planned Backend changes

Two small changes make existing logic testable and safe against untrusted model output. Behavior for well-formed input does not change.

1. **Planner hardening.** `planner._validate_item` currently calls `int(item.get("priority") or 3)` and iterates `touches`, `acceptance` and `depends_on` without type checks, so a model value such as `"priority": "high"` or `"touches": 5` raises `ValueError` or `TypeError` and fails the whole plan instead of rejecting one item. The fix: a non-list `touches`, `acceptance` or `depends_on` is treated as an empty list, a non-integer priority (including bools) becomes 3, and `validate_plan` treats a non-list `tasks` value as an empty list.
2. **Verdict parsing.** Extract `parse_verdict(text: str) -> tuple[str, str]` in `orchestrator/lifecycle.py` from `apply_review`. It returns the upper-cased verdict and stripped notes of the last `VERDICT:` match, or `("", "")`. `apply_review` calls it.

### HTTP API (the console contract)

All `/api/*` routes need header `X-Conductor-Token`, except `/api/runner/*` which needs `X-Runner-Token`. Domain errors return `{"error": <code>, "detail": <message>}` with the mapped status. Request validation errors return FastAPI's default `{"detail": [ ... ]}` with status 422. Missing or wrong token returns 401 `{"error": "unauthorized", "detail": "missing or invalid token"}`.

| Area | Method and path | Body or query | Returns |
|---|---|---|---|
| System | GET `/health` (public) | | `{status, version, time}` |
| System | GET `/api/meta` | | `{name, version}` |
| System | GET `/api/system/status` | | `{version, database, ollama{reachable, model, model_available, models, error}, scheduler{last_tick_age_seconds, stale}, runners[{id, hostname, slots, busy, cline_version}], capacity, emergency_stop, tasks{status: n}, runs{status: n}, ws_clients, attention[]}` |
| System | POST `/api/system/emergency-stop` | `{active: bool}` | `{emergency_stop}` |
| Projects | GET, POST `/api/projects` | ProjectIn `{id, name, root_path, mount_path, description, quality_rules[], context_files[], agent_ids[]}` | project_json |
| Projects | GET, PATCH, DELETE `/api/projects/{id}` | ProjectPatch `{name, description, root_path, mount_path, status: active or paused, autonomous, quality_rules, context_files}` | project_json, `{deleted}` |
| Projects | PUT `/api/projects/{id}/agents` | `{agent_ids: []}` | project_json |
| Projects | GET `/api/projects/{id}/context` | | `{available, components[], files{}, git, reason}` |
| Agents | GET, POST `/api/agents` | AgentIn `{id, display_name, runtime: ide_panel or cline_cli, ide, model, capabilities, home_project_id, max_concurrency}` | agent_json list or item |
| Agents | GET, PATCH, DELETE `/api/agents/{id}` | AgentPatch `{display_name, accepting_work, max_concurrency 1..16, home_project_id}` | agent_json (+ tasks on GET), `{removed}` |
| Agents | POST `/api/agents/{id}/heartbeat`, GET `/api/agents/{id}/inbox` | | agent_json, message list (marks delivered) |
| Tasks | GET `/api/tasks` | `project_id, status (comma list), agent_id, mission_id, limit` | task_json list |
| Tasks | POST `/api/tasks` | TaskIn `{project_id, title 3..240, description, acceptance[], component, touches[], depends_on[], priority 1..5, parent_id, mission_id}` | task_json |
| Tasks | GET, PATCH `/api/tasks/{id}` | TaskPatch `{title, description, acceptance, touches, priority}` | task_json (+ `runs` on GET) |
| Tasks | POST `/api/tasks/{id}/claim`, `/progress`, `/complete` | `{agent_id, note}`; complete `{agent_id, result, success}` | task_json |
| Tasks | POST `/api/tasks/{id}/cancel`, `/retry` | | task_json; retry only from failed, blocked or cancelled (409 otherwise) |
| Runs | GET `/api/runs` | `status (comma list), project_id, task_id, limit` | run_json list |
| Runs | GET `/api/runs/{id}`, GET `/api/runs/{id}/logs?after=&limit=` | | run_json with prompt; `[{id, ts, kind: text or tool or error, text}]` |
| Runs | POST `/api/runs/{id}/cancel` | | run_json |
| Runner | POST `/api/runner/hello`, `/claim`, `/runs/{id}/logs`, `/runs/{id}/finish` | Runner bodies | `{cancel[], emergency_stop}`, claimed runs, `{status}`, run_json |
| Missions | GET `/api/missions?project_id=`, POST `/api/missions` | MissionIn `{project_id, goal 10..4000, autostart}` | mission_json |
| Missions | GET `/api/missions/{id}` | | mission_json + `tasks[], progress{total, done, percent, by_status}, by_component{c: {status: n}}, by_agent{name: {status: n}}, blockers[], active_runs[]` |
| Missions | POST `/api/missions/{id}/cancel` | | mission_json |
| Orchestrator | GET `/api/orchestrator/status` | | `{model, health, policy_version, policy, plan_rules, capacity}` |
| Orchestrator | GET `/api/orchestrator/models` | | `[{name, size, family, parameters}]` (503 if Ollama unreachable) |
| Orchestrator | GET, POST `/api/orchestrator/chat` | `project_id`; ChatIn `{message, project_id}` | history `[{id, role, content, created_at}]`; `{reply, model, latency_ms}` |
| Orchestrator | GET `/api/orchestrator/decisions?project_id=&limit=` | | `[{id, project_id, kind, model, latency_ms, summary, output, accepted[], rejected[], error, created_at}]` |
| Orchestrator | POST `/api/orchestrator/cycle` | | `{queued: true}` (runs watchdog, mission_planner, dispatcher, mission_monitor now) |
| Scheduler | GET `/api/scheduler/jobs` | | `{jobs[job_json], last_tick_age_seconds}` |
| Scheduler | PATCH `/api/scheduler/jobs/{name}`, POST `/api/scheduler/jobs/{name}/run` | JobPatch `{paused, enabled, interval_seconds 5..86400}` | job_json, `{queued}` |
| Messages | GET, POST `/api/messages`, POST `/api/messages/{id}/ack` | `recipient, project_id, status, limit`; MessageIn `{recipient, body, kind, sender, project_id, task_id}` | message_json |
| Events | GET `/api/events` | `after, project_id, kind (prefix), q (summary substring), limit` | `[{id, ts, kind, actor, project_id, summary, data}]` newest first |
| Events | GET `/api/events/export` | `project_id, kind, q` | JSON attachment, up to 2000 rows |
| Settings | GET, PATCH `/api/settings` | partial `{key: value}` | `{values{}, ranges{key: [low, high]}}` |

### Event_Stream protocol (`/ws/events`), built

1. Client opens the socket and, within 10 s, sends `{"token": <api token>, "after": <last event id or 0>}`.
2. Bad token: server sends `{"type": "error", "detail": "unauthorized"}` and closes with code 4401. Missing or malformed first message closes with 4400.
3. Server sends `{"type": "hello", "replayed": n}` and then replays up to 500 events with id greater than `after`, each as `{"type": "event", "event": event_json}`.
4. Live messages: `{"type": "event", "event": {...}}` for audited changes, `{"type": "signal", "kind": <agent.state | message.new | run.log | job.ran>, "data": {...}}` for transient refresh hints, and `{"type": "ping"}` after 25 s of silence.

Events are published only after the database transaction commits (`after_commit` listener), so a client that refetches on an event sees the committed state.

### MCP server (`conductor-mcp/src/conductor_mcp/server.py`), built

FastMCP server named `conductor`, streamable HTTP on `http://127.0.0.1:7051/mcp`. Each tool calls exactly one API operation (except `create_subtask`, which reads the parent first, and `wait_for_work`, which polls). Errors return as JSON objects with an `error` key, never as success.

| Tool | API operation |
|---|---|
| `register(agent_id, display_name, ide, model, capabilities, max_concurrency)` | POST `/api/agents` with runtime `ide_panel` |
| `heartbeat(agent_id)` | POST `/api/agents/{id}/heartbeat` |
| `get_inbox(agent_id)` | GET `/api/agents/{id}/inbox` |
| `ack_message(message_id)` | POST `/api/messages/{id}/ack` |
| `send_message(agent_id, recipient, body, task_id)` | POST `/api/messages` |
| `my_tasks(agent_id)` | GET `/api/tasks?agent_id=&status=assigned,running` |
| `ready_tasks(project_id)` | GET `/api/tasks?project_id=&status=ready` |
| `get_task(task_id)` | GET `/api/tasks/{id}` |
| `claim_task(agent_id, task_id)` | POST `/api/tasks/{id}/claim` |
| `report_progress(agent_id, task_id, note)` | POST `/api/tasks/{id}/progress` |
| `complete_task(agent_id, task_id, result, success)` | POST `/api/tasks/{id}/complete` |
| `create_subtask(agent_id, parent_task_id, title, description, acceptance, touches, priority)` | GET parent, then POST `/api/tasks` with `parent_id` |
| `list_projects()` | GET `/api/projects` |
| `project_context(project_id)` | GET `/api/projects/{id}/context` |
| `mission_status(mission_id)` | GET `/api/missions/{id}` |
| `wait_for_work(agent_id, timeout_seconds)` | loop: heartbeat, inbox, my tasks every 10 s until work or timeout (30 to 1800 s) |

### Host runner (`scripts/automation/conductor_runner.py`), built

Standard library only. Every 3 s `tick()` posts `hello` (renews leases of its active runs, receives `cancel` ids and the Emergency_Stop flag) and claims up to `slots - busy` runs. Each claimed run starts an `Execution` thread that spawns `node cline --json --auto-approve true -c <cwd> -t <timeout> <prompt>`, keeps finished text and tool events (`summarize`), uploads them every 2 s and finally posts `finish`.

**Defect to fix (runner result duplication).** `finish()` builds `body = "\n\n".join([final] + self.texts[-3:])`. Cline's `run_result.text` is usually the same as the last streamed text, so the final report appears twice in `result_text`, the task result and the review prompt. The fix extracts a pure function:

```python
def result_parts(final: str, texts: list[str], keep: int = 3) -> list[str]:
    """Final text first, then up to `keep` most recent distinct texts not already in it."""

def compose_result(final: str, texts: list[str], keep: int = 3) -> str:
    return "\n\n".join(result_parts(final, texts, keep)).strip()
```

Rules: strip every text; drop empty texts; drop a text that equals `final` or is a substring of `final`; drop repeated texts (keep the latest occurrence order); keep the last `keep` remaining texts in original order; put `final` first when it is not empty. `finish()` calls `compose_result(final, self.texts)`.

### Console (`conductor-console/`)

Built: `index.html` (sidebar `#nav`, `#project-select`, `#health-pills`, `#estop` button, `#estop-banner`, `#main`, `#toasts`, `#modal-root`, loads `js/main.js` as a module and `css/views.css`), `css/tokens.css`, `css/base.css`, `css/components.css` (glass cards, buttons, badges, pills, switch, list items, tables, log panel, toasts, modal, drawer, tabs, kv lists, reduced-motion rule).

To build: vanilla ES modules, no build step, no third-party libraries, each file under 300 lines and each function under 50 lines.

```
conductor-console/
  css/views.css               view layouts: kanban columns, chat, mission panels, agent cards, feed
  js/main.js                  bootstrap: token gate, nav, project selector, pills, estop, ws status, router start
  js/routes.js                route table with lazy imports: () => import("./views/x.js")
  js/core/api.js              fetch wrapper, token storage, ApiError
  js/core/store.js            shared state and pub/sub, snapshot loading
  js/core/ws.js               Event_Stream client with backoff and resync
  js/core/router.js           hash router, view mount and cleanup, load errors
  js/core/format.js           time formatting, status label and badge maps, bytes, percent
  js/ui/dom.js                h(tag, attrs, ...children) element builder, text-only rendering
  js/ui/toast.js              toast(message, kind)
  js/ui/modal.js              modal(contentFn), confirmAction({title, target, verb}), promptText
  js/ui/drawer.js             openDrawer(renderFn), closeDrawer
  js/ui/states.js             emptyState(what, how), errorState(err, retry), loading()
  js/views/command.js         Command Center
  js/views/orchestrator.js    model select, policy, decisions, run cycle
  js/views/orchestrator-chat.js  chat panel and mission submit form
  js/views/mission.js         Mission monitor
  js/views/agents.js          Agents and capacity
  js/views/tasks.js           Task board (kanban, filters, create form)
  js/views/task-detail.js     Task drawer with runs and live logs
  js/views/projects.js        Projects
  js/views/scheduler.js       Scheduler
  js/views/messages.js        Messages
  js/views/activity.js        Activity (Audit_Log search and export)
  js/views/settings.js        Settings and Emergency_Stop
  js/views/run-log.js         shared live log panel (poll /api/runs/{id}/logs?after)
  bootstrap/kiro.md, bootstrap/vscode-cline.md, bootstrap/antigravity-cline.md
```

**`core/api.js`.** `getToken()`, `setToken(t)`, `clearToken()` use localStorage key `conductor.token`. `api(method, path, body?)` sends JSON with header `X-Conductor-Token`, parses JSON, and throws `ApiError {status, code, message}` for status 400 and above. `message` is `detail` when it is a string, or the joined `msg` fields when `detail` is the FastAPI validation list. On 401 it dispatches a `conductor:unauthorized` window event so `main.js` shows the token prompt. Helpers: `get`, `post`, `patch`, `put`, `del`, and `download(path, filename)` (fetch with the token header, then save as a Blob URL, because a plain link cannot send the header). The token is never hardcoded or logged.

**`core/store.js`.** Holds `{status, projects, agents, project, connection, lastEventId}`. `project` is the selected project id or `""` for "All projects", persisted under localStorage key `conductor.project`. On load, if the stored id is not in `projects`, it becomes `""`. `subscribe(key, fn)` returns an unsubscribe function. `loadSnapshot()` fetches `/api/system/status`, `/api/projects` and `/api/agents` in parallel and replaces those keys. `on(type, fn)` is a small bus for `event` and `signal` messages from the socket. Changing the project context changes no Backend state.

**`core/ws.js`.** URL `ws(s)://<location.host>/ws/events`. On open it sends `{token, after: store.lastEventId}`. On `hello` it sets connection `live` and calls `store.loadSnapshot()` (resync). On `event` it advances `lastEventId` to the max seen id and emits `event`. On `signal` it emits `signal`. It ignores `ping`. On close it sets connection `reconnecting` and retries after `delay = min(30000, 1000 * 2^attempt)`, resetting `attempt` after a `hello`. On close code 4401 it stops retrying, sets connection `unauthorized` and dispatches `conductor:unauthorized`. The pure function `backoffDelay(attempt)` is exported.

**`core/router.js`.** Routes are `#/command` (default), `#/orchestrator`, `#/missions`, `#/missions/<id>`, `#/agents`, `#/tasks`, `#/projects`, `#/scheduler`, `#/messages`, `#/activity`, `#/settings`. Each view module exports `render(root, params)` and may return a cleanup function, which the router calls before mounting the next view. If the import or render fails, the router shows `errorState` with a retry control. The router marks the active nav link and moves focus to `#main`.

**Rendering safety.** Views build DOM through `ui/dom.js`, which sets text with `textContent`. Model output, task results, logs and messages are never inserted as HTML.

**State labels.** `format.js` maps every status (task, run, mission, agent state, message, job outcome, health) to a text label and a badge class (`b-good`, `b-warn`, `b-bad`, `b-info`, `b-violet`, `b-muted`), so color is never the only signal.

**Live refresh rule.** Views subscribe to the bus, filter events by `kind` prefix and project, and refetch their data through a 500 ms debounce. Views unsubscribe in their cleanup function.

#### View specifications

| View | Data | Controls and behavior |
|---|---|---|
| Shell (`main.js`) | store.status, store.projects | Token prompt modal when no token or after 401. Nav with an attention count badge. Project selector with "All projects". Health pills: API (from status fetch), Database (`database`), Ollama (`ollama.reachable`), Model (`ollama.model_available` with name), Scheduler (`scheduler.stale`), Runner (`runners.length` and slots), Live (ws connection). Emergency stop button toggles via POST `/api/system/emergency-stop` after a confirm that names the action; `#estop-banner` shown while `emergency_stop` is true. Version from `status.version` |
| Command Center | `/api/system/status`, `/api/events?limit=50` | KPI cards: tasks by status, active runs, capacity `headless_in_use / headless_capacity` with `limiting_factor`, IDE capacity. Project cards with autonomous, paused and Emergency_Stop state. Agents grouped by state. Attention list from `status.attention` (each item links to its task, mission or the Scheduler). Live feed of `event` messages, excluding kinds `agent.heartbeat`, `job.ran` and signals. Refresh on `task.`, `run.`, `mission.`, `agent.`, `system.` events |
| Orchestrator | `/api/orchestrator/status`, `/api/orchestrator/models`, `/api/orchestrator/decisions`, `/api/orchestrator/chat`, `/api/missions` | Model select of installed models; save with PATCH `/api/settings {orchestrator_model}`; Ollama error shown when models returns 503. Policy text and version (read only). Decisions list with kind, model, latency, accepted and rejected items, error; filter by selected project. "Run cycle now" (POST `/api/orchestrator/cycle`). Chat panel for the selected project: history, send with a pending indicator (inference can take minutes), failure reason shown on error. Mission submit form (project, goal 10 to 4000 chars, autostart checkbox with a note that autostart turns Autonomous_Mode ON); success navigates to `#/missions/<id>` |
| Mission monitor | `/api/missions?project_id=`, `/api/missions/{id}` | List of missions with status and progress. Detail: summary, plan rounds with rejected items, progress bar and `by_status`, tables `by_component` and `by_agent`, blockers with retry links, active runs each with a live log panel (`run-log.js`: GET `/api/runs/{id}/logs?after=<last id>` on `run.log` signals for that run and every 5 s as a fallback; append only, auto-scroll unless the Operator scrolled up). Cancel mission after confirm |
| Agents | `/api/agents`, `status.capacity` | Capacity card: `headless_capacity`, each factor value, the limiting factor name, `ide_capacity`, `total_capacity`. Agent cards: display name, runtime label ("Headless CLI" for `cline_cli`, "Loop prompt (no automatic wake-up)" for `ide_panel` with the note that it runs one task at a time), IDE, model, state with reason, active count over `max_concurrency`, last heartbeat and last activity. Controls: accepting-work switch and concurrency input (PATCH), send prompt (POST `/api/messages` with sender `operator`), copy bootstrap prompt (fetch `bootstrap/<agent id>.md`, copy to clipboard), remove (DELETE after confirm naming the agent). On `agent.removed` the card is removed at once; the list is always the server list, so removed agents never reappear |
| Tasks | `/api/tasks` with filters, `/api/agents`, `/api/missions` | Kanban columns: ready, assigned, running, review, blocked, done, failed, cancelled, each with a count and an empty state. Filters: project (global context), agent, mission, status, text. Card: title, component, priority, assignee name, attempts over max, dependency count, review verdict, mission. Create and edit form (title, description, acceptance one per line, component, touches one per line, depends_on from same-project tasks, priority). Retry (failed, blocked, cancelled) and cancel (after confirm). Click opens the drawer |
| Task drawer | `/api/tasks/{id}` | Fields, acceptance, touches, dependencies, result, review verdict and notes, runs table (kind, status, agent, started, finished, exit code, error) with a live log panel per run, links to its mission |
| Projects | `/api/projects`, `/api/agents` | Cards with name, id, root path, mount path, status, quality rules. Autonomous switch (PATCH `autonomous`), pause and resume (PATCH `status`), authorized agents checklist saved with PUT `/api/projects/{id}/agents`, edit form, create form (id pattern `^[a-z0-9][a-z0-9._-]{1,63}$`), delete after confirm naming the project, context preview (GET context) |
| Scheduler | `/api/scheduler/jobs` | Table: name, description, enabled, paused, interval, next run, last run, last outcome and detail, duration, failure count, run count, running. Stale banner when `last_tick_age_seconds` is null or above 12 s. Controls: pause and resume (PATCH `paused`), enable and disable (PATCH `enabled`), run now (POST run), interval edit (5 to 86400) |
| Messages | `/api/messages` | Filters: recipient, project, status (queued, delivered, acknowledged, dead). Table with sender, recipient, kind, status, created, delivered, acked, body preview; expand for the full body. Compose form (recipient from agents or `all`). Acknowledge action on delivered messages. Refresh on `message.new` signals |
| Activity | `/api/events` | Search text (`q`), project, kind prefix, actor filter (client side), time range (client side over loaded rows), "Load older" paging with a client cursor. Export JSON (GET `/api/events/export` through `download`) and CSV (built client side from the same rows) |
| Settings | `/api/settings`, `/api/system/status` | API token replace and clear. Runtime settings form generated from `values` and `ranges`: number inputs with min and max for ranged keys, switches for booleans, text for `orchestrator_model`; save shows the returned value or the validation error. Emergency_Stop panel with state and toggle after confirm |

### IDE bootstrap prompts and MCP connection

Files `conductor-console/bootstrap/kiro.md`, `vscode-cline.md` and `antigravity-cline.md` hold one prompt each. They are served as static files so the Agents view can copy them, and the docs link to them. Each prompt contains: the agent id and display name to use, no token and no role, and this loop:

1. Call `register(agent_id, display_name, ide, model)` once.
2. Call `wait_for_work(agent_id)`. If it returns messages, read them and `ack_message` each. If it returns no work, call it again.
3. For each assigned task: `get_task`, then `claim_task`. If claim fails, report the reason with `send_message` to `operator` and return to step 2.
4. Read `.agents/RULES.md` in the project root when it exists, do the work only inside the task touches, call `report_progress` at least every 10 minutes, and verify the change.
5. Call `complete_task` with files changed, what was done and how it was verified (`success=false` with the reason when blocked).
6. Return to step 2. Never commit, push or rewrite other agents' changes.

`docs/ide-connection.md` explains how to add the server to Cline, by adding this entry under `mcpServers` in `C:\Users\Kshitiz Singh\.cline\data\settings\cline_mcp_settings.json`:

```json
{
  "mcpServers": {
    "conductor": {
      "type": "streamableHttp",
      "url": "http://127.0.0.1:7051/mcp",
      "disabled": false,
      "timeout": 1800
    }
  }
}
```

`timeout` is 1800 s so `wait_for_work` can block for its maximum. The guide covers each IDE's Wake_Up_Mode (all three IDE panels are loop_prompt), the operations supported and unsupported, and known limits (an IDE panel must be started by hand with the bootstrap prompt; the watchdog returns unclaimed assignments to ready after `ide_claim_timeout_seconds`).

### Documentation and rules

- `README.md`: purpose, architecture, ports, setup (`.env` from `.env.example`, `docker compose up -d --build`), runner start and stop, test command, verification command, and a warning that the seed script wipes data.
- `DIRECTORY_MAP.md`: one line per top-level directory and service component.
- `CHANGELOG.md`: Keep a Changelog format, entry `1.0.0` listing the rebuild and the audited defects fixed; the former product name appears only in this history.
- `docs/architecture.md`, `docs/operator-guide.md` (Autonomous_Mode, pause, Emergency_Stop, missions, retry of failed tasks, Scheduler controls, runner), `docs/mcp-tools.md` (every tool with parameters, result, errors and API operation), `docs/ide-connection.md`.
- Component READMEs: `conductor-api/README.md`, `conductor-mcp/README.md`.
- Agent rules: `.kiro/steering/conductor-rules.md` is the single rules location (code standards of Requirement 4, Conventional Commits, layout, the no-seed and no-content-factory-edit rules). `.clinerules` is a short pointer to that file.

### Verification scripts (`scripts/verification/`)

All use only the Python standard library and run on the host.

- `check_dashes.py`: scans tracked text files (skips `backups/`, `runner-logs/`, `__pycache__`, binary files) for U+2013 and U+2014 and prints `path:line` per hit.
- `check_standards.py`: files under 300 lines for `.py`, `.js`, `.css`, `.html`; Python functions under 50 lines (via `ast`); JavaScript functions under 50 lines (brace-matching heuristic on `function` and arrow blocks); no `print(` in `conductor-api/src` and `conductor-mcp/src`; no `os.environ` or `os.getenv` outside `config.py` in `conductor-api/src`.
- `smoke_test.py`: read-only checks against the running stack, with the token read from `.env`: `/health`, `/api/meta` version equals VERSION, `/api/system/status` (database true, scheduler not stale), list endpoints return 200, 401 without a token, the console `index.html` and every module under `conductor-console/js/` return 200, and the MCP port answers on `/mcp`. Never sends a state-changing request.
- `verify.ps1`: runs the three checks, the runner unit tests and the container pytest suite, and exits non-zero when any fails.

## Data Models

Schema is created by Alembic revision `0001` (`Base.metadata.create_all`), applied by the container command `alembic upgrade head` before uvicorn starts.

| Table | Key fields |
|---|---|
| `projects` | id, name, description, root_path (host path, used as run cwd), mount_path (read-only path in the API container), status (active, paused), autonomous, quality_rules[], context_files[], timestamps |
| `project_agents` | (project_id, agent_id): authorized agents |
| `agents` | id, display_name, runtime (ide_panel, cline_cli), ide, model, capabilities[], home_project_id, max_concurrency, accepting_work, state, state_reason, last_heartbeat, last_activity, created_at. No role field |
| `missions` | id, project_id, goal, status (planning, running, replanning, completed, completed_with_failures, failed, cancelled), plan{rounds[{kind, summary, task_ids, rejected}]}, summary, error, replans |
| `tasks` | id, project_id, mission_id, parent_id, title, description, acceptance[], component, touches[], depends_on[], priority 1..5, status, assigned_agent_id, assigned_agent_name (text snapshot), attempts, max_attempts, result, review_verdict, review_notes, created_by |
| `runs` | id, task_id, project_id, kind (implement, review), agent_id, status (queued, claimed, running, succeeded, failed, expired, cancelled), prompt, cwd, runner_id, lease_until, started_at, finished_at, exit_code, finish_reason, result_text, usage, error |
| `run_logs` | id, run_id, ts, kind (text, tool, error), text. Pruned after 3 days |
| `runners` | id, hostname, slots, busy, cline_version, last_seen (online when seen within 60 s) |
| `messages` | id, project_id, task_id, sender, recipient (agent id, `operator` or `all`), kind, body, status (queued, delivered, acknowledged, dead), created_at, delivered_at, acked_at |
| `events` | id (incremental, used for WS resync), ts, kind, actor, project_id, summary, data. Append only |
| `decisions` | id, project_id, kind (plan, replan), model, latency_ms, summary, output, accepted[], rejected[], error |
| `chat_messages` | id, project_id (null for all projects), role, content |
| `jobs` | name, description, interval_seconds, enabled, paused, next_run_at, last_run_at, last_duration_ms, last_outcome, last_detail, failure_count, run_count, running_since |
| `settings` | key, value `{"v": ...}` |

### Task status model (as built)

```mermaid
stateDiagram-v2
    [*] --> ready : created
    ready --> assigned : dispatcher (deps done, no overlap, free agent)
    assigned --> running : runner claims run / IDE claim_task
    assigned --> ready : watchdog, IDE did not claim in time
    running --> review : implementation succeeded, reviewer available
    running --> done : succeeded, no reviewer (verdict "not reviewed")
    running --> ready : failed attempt, attempts < max
    running --> failed : failed attempt, attempts >= max
    review --> done : VERDICT APPROVE
    review --> ready : VERDICT CHANGES, attempts < max
    review --> failed : VERDICT CHANGES, attempts >= max
    review --> blocked : review runs failed twice
    failed --> ready : operator retry
    blocked --> ready : operator retry
    cancelled --> ready : operator retry
    ready --> cancelled : operator cancel
    done --> [*]
```

Readiness: a `ready` task is dispatched only when every `depends_on` task is `done`. Touches_Overlap: `scope.effective_touches` uses declared touches, else the component directory, else the whole repository (`""`); two path sets overlap when a path equals, or is an ancestor of, the other, or either is the whole repository.

### Runtime_Settings (as built)

| Key | Default | Range |
|---|---|---|
| orchestrator_model | `CONDUCTOR_OLLAMA_MODEL` (qwen2.5:7b) | installed model name |
| max_parallel_runs | 6 | 1 to 16 |
| run_timeout_seconds | 1800 | 120 to 7200 |
| run_lease_seconds | 180 | 60 to 1800 |
| max_task_attempts | 2 | 1 to 5 |
| review_enabled | true | boolean |
| ide_claim_timeout_seconds | 900 | 60 to 7200 |
| heartbeat_timeout_seconds | 180 | 30 to 3600 |
| inference_timeout_seconds | 900 | 30 to 3600 |
| max_plan_tasks | 10 | 1 to 20 |
| max_replans | 2 | 0 to 5 |
| emergency_stop | false | boolean |

### Decisions and assumptions

The user approved the requirements and asked for autonomous progress. Where the built system differs from a requirement, or a requirement left an open question, the decision below applies. Deviations are listed again in the coverage table.

| ID | Decision |
|---|---|
| D1 | Version is 1.0.0 (VERSION file, API metadata, CHANGELOG). Resolves Open Question 7 |
| D2 | Agent rules live in `.kiro/steering/conductor-rules.md`; `.clinerules` points to it. Resolves Open Question 8 |
| D3 | Authentication uses one operator token (`X-Conductor-Token`) for the console and the MCP server's API calls, and a separate runner token (`X-Runner-Token`). MCP agents declare their `agent_id` per call; there is no per-agent Agent_Credential. Resolves Open Question 5 with the shared-token option |
| D4 | Two runtimes exist: `cline_cli` (headless_cli through the host runner, which is the Host_Launcher) and `ide_panel` (loop_prompt through `wait_for_work`). All three IDE panels are loop_prompt. Resolves Open Questions 1 to 3 for this release |
| D5 | Seed data has a fourth agent `cline-fleet` (runtime `cline_cli`, concurrency 6) authorized for Content_Factory. This deviates from Requirement 7.5 (three agents) and is how the parallel worker fleet is modelled |
| D6 | The worker model in use is `nvidia/nemotron-3.5-super-vl-120b-a12b` (seed and runner), not the `nvidia/nemotron-3-super-120b-a12b` string in the requirements. Conductor treats it as informational |
| D7 | Task statuses are the built set (ready, assigned, running, review, blocked, done, failed, cancelled). `pending` is not stored; dependency readiness is evaluated at dispatch. The console has no drag-and-drop status change; transitions happen through retry, cancel and the lifecycle rules |
| D8 | Autonomous_Mode OFF means the dispatcher does not dispatch the project; there is no Proposal queue. Submitting a Mission with `autostart` turns Autonomous_Mode ON for the project. Proposals and approval (Requirements 11.3, 27.3 to 27.7) are deferred |
| D9 | Runtime_Settings use the built keys and ranges above instead of the Default Operating Parameters table. Inference timeout default is 900 s because warm `qwen2.5:7b` planning on the 780M iGPU takes minutes |
| D10 | Policy is read only in the console. Resolves Open Question 10 |
| D11 | Retention: run logs are pruned after 3 days; events and decisions are kept. Projects are hard deleted with their tasks (cascade). Resolves Open Questions 11 and 12 for this release |
| D12 | The `conductor-mcp` container is in a restart loop: `mcp==1.9.4` imports `eval_type_backport` from `pydantic._internal._typing_extra`, which the unpinned newer pydantic installed in the image no longer provides. Fix: pin `pydantic==2.11.4` (the version the API image uses) in `conductor-mcp/docker/requirements.txt` and rebuild only `conductor-mcp` |
| D13 | Backend tests run in the API container (`docker exec conductor-api python -m pytest /app/tests -p no:cacheprovider -q`); nothing is installed on the host. DB-backed tests use a separate database `conductor_test` on `conductor-db`, created by `conftest.py`, which refuses to run against the live `conductor` database |
| D14 | Runner tests use the host Python standard library (`unittest`), because the runner runs on the host and is not mounted into the container: `python -m unittest discover -s scripts/automation/tests` |
| D15 | Activity export: the API returns JSON; the console builds CSV from the same rows. MCP_Server health is shown from the runner and agent heartbeats, not probed by the API (the console cannot reach port 7051 cross origin) |
| D16 | No live data is wiped. The seed script is not run during this plan, and no file under `C:\MyProjects\Zion\content-factory` is edited by these tasks |

### Requirements coverage

Status: Built (exists and verified), Plan (covered by tasks.md), Partial (core behavior built, listed criteria deferred), Deferred (not in this release).

| Req | Status | Notes |
|---|---|---|
| 1 Rebrand | Built, Plan | Names and identifiers are `conductor`; docs and CHANGELOG in plan |
| 2 Structure | Plan | Docs, DIRECTORY_MAP, component READMEs, rules; `conductor-mcp/tests` deferred |
| 3 Clutter | Built | Obsolete files, `supervisor/`, build logs and root scripts are absent |
| 4 Standards | Built, Plan | Verification scripts check 4.1, 4.2, 4.4, 4.5, 4.8 |
| 5 Configuration | Built | 5.4 uses built keys (D9) |
| 6 Migrations | Partial | 0001 with upgrade and downgrade; schema drift check (6.7) deferred |
| 7 Wipe and reseed | Partial | `--confirm-wipe`, seed file; four agents (D5); automated backup step deferred |
| 8 Projects | Built, Plan | Console view in plan; 8.4 delete guard deferred (D11) |
| 9 Scope | Partial | Authorization on claim, safe touches, cwd = root path; 9.2 read scoping and 9.5 reported-path check deferred |
| 10 Context switch | Plan | Console store and selector |
| 11 Autonomy and pause | Partial | Dispatch gated by autonomous and active status; Proposals deferred (D8) |
| 12 Emergency_Stop | Built, Plan | Dispatch and runner claim blocked; banner in plan |
| 13 Registration | Built | No role field; Agent_Credential replaced by D3 |
| 14 Lifecycle | Partial | States offline, connected, idle, working; full state set deferred |
| 15 Listening_Proof | Deferred | Heartbeat freshness and `wait_for_work` polling stand in |
| 16 Agent controls | Built, Plan | accepting_work acts as pause; console controls in plan |
| 17 Removal | Built, Plan | Hard delete, name snapshot, messages dead, runs cancelled |
| 18 Inbox | Partial | queued, delivered, acknowledged, dead; retry and TTL deferred |
| 19 Runtime adapters | Partial | Two runtimes (D4) |
| 20 Wake-up | Built | Headless through the runner; loop_prompt labelled in console |
| 21 Policy | Built, Plan | Version 1.0.0, shown in console |
| 22 Decision cycle | Partial | Deterministic jobs; model only for planning |
| 23 Validation | Partial | `validate_plan`, claim checks; per-action validator deferred |
| 24 Decision records | Partial | Decision rows for plan and replan |
| 25 Fallback | Partial | Rules handle dispatch; no model decisions to fall back from |
| 26 Model selection | Built, Plan | Model list and selection; warm-up deferred |
| 27 Chat and planning | Partial, Plan | Chat and missions built; Proposals deferred |
| 28 Subagents | Partial | `create_subtask` with parent; depth and team limits deferred |
| 29 Task model | Partial | Built statuses (D7); history via events |
| 30 Quality gates | Partial | Independent review run with VERDICT; per-gate results deferred |
| 31 Leases | Partial | Run leases renewed by runner hello; fencing tokens deferred |
| 32 Scheduler | Built, Plan | next_run_at, skip locked, pause, run now, interval; backoff deferred; tests in plan |
| 33 Watchdog | Partial | Expired runs, offline IDEs, unclaimed assignments |
| 34 MCP | Built, Plan | 16 tools; crash fix (D12) and tool docs in plan |
| 35 to 41 Console | Plan | All views, theme, live updates |
| 42 Audit | Built | Append-only events, no edit API |
| 43 API defects | Built | One router module per area |
| 44 Security | Partial | Tokens, loopback ports, same-origin only; redaction deferred |
| 45 Testing | Plan | Subset listed in Testing Strategy |
| 46 Docs | Plan | README, CHANGELOG, docs, bootstrap prompts |
| 47 Content Factory | Built, Plan | Missions, context, rules, parallel dispatch, replan; monitor view in plan |
| 48 Capacity | Partial, Plan | min of three factors with limiting factor; rate-limit adaptation deferred |
| 49 Live acceptance | Partial | Headless fleet verified end to end; IDE panels pending bootstrap; Acceptance_Runner deferred |

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

PBT applies to the pure logic that guards Conductor against untrusted input: touches paths, model plan output, Runtime_Setting values, reviewer text and runner output. Scheduler, API, Event_Stream and console behavior are covered by example, integration and smoke tests instead (see Testing Strategy).

Reflection on redundancy: the ancestor rule, symmetry, whole-repository rule and sibling-prefix rule of overlap are combined into one model-based property. Plan validation keeps two properties because shape invariants and the accepted-or-rejected accounting fail in different ways. Normalization and safety classification stay separate because they test different functions.

### Property 1: Touches normalization is canonical and idempotent

*For any* path string built from plain segments, `./` prefixes, forward or back slashes, leading or trailing slashes and surrounding whitespace, `scope.normalize(p)` contains no backslash, does not start with `./`, has no leading or trailing `/`, and `scope.normalize(scope.normalize(p)) == scope.normalize(p)`.

**Validates: Requirements 9.3**

### Property 2: Unsafe touches are always rejected

*For any* path string, `scope.is_safe(p)` is false when `p` (after trimming and slash conversion) starts with `/`, starts with a drive letter followed by `:`, or contains a `..` segment; and *for any* path built only from plain relative segments, `scope.is_safe(p)` is true.

**Validates: Requirements 9.3, 23.12**

### Property 3: Overlap matches the segment-prefix model

*For any* two lists of normalized paths `a` and `b` (including the whole-repository path `""`), `scope.overlap(a, b)` equals the sorted set of paths `x` in `a` for which some `y` in `b` has segments of `x` as a prefix of segments of `y`, or segments of `y` as a prefix of segments of `x`, where `""` has zero segments. Consequently `overlap(a, b)` is empty exactly when `overlap(b, a)` is empty, and sibling names that share a string prefix (for example `cf-api` and `cf-api2`) never overlap.

**Validates: Requirements 23.7, 28.6, 29.8, 47.5**

### Property 4: Validated plans satisfy every task invariant

*For any* plan data (arbitrary JSON-like values for `tasks` and its items), component list `comps` and `max_tasks` from 1 to 20, every task returned as accepted by `planner.validate_plan` has a title of at least 3 characters, a component in `comps` or `root`, touches that pass `scope.is_safe` and lie inside the component directory when the component is not `root`, `depends_on` indexes that are all lower than the task's own index in the accepted list, a priority from 1 to 5 and a non-empty acceptance list; and the accepted list has at most `max_tasks` items.

**Validates: Requirements 22.5, 23.2, 23.4, 23.8, 47.4**

### Property 5: Every examined plan item is accepted or rejected with a reason

*For any* plan data whose `tasks` value is a list, and any `max_tasks`, `len(accepted) + len(rejected) == min(len(tasks), 2 * max_tasks)`, and every rejection is a non-empty string that names the item index.

**Validates: Requirements 24.1, 23.3**

### Property 6: Runtime_Setting coercion enforces types and ranges

*For any* ranged integer key with range `(low, high)` and any integer `v`, `_coerce(key, v)` returns `v` when `low <= v <= high` and raises `ValidationFailed` whose message contains both `low` and `high` otherwise; *for any* boolean value given to an integer key, and *for any* non-boolean value given to a boolean key, `_coerce` raises `ValidationFailed`.

**Validates: Requirements 5.4, 5.5**

### Property 7: The last review verdict decides

*For any* noise text that does not contain the word `VERDICT` (any case), and any non-empty sequence of verdict lines, each either `VERDICT: APPROVE` or `VERDICT: CHANGES: <notes>` with single-line notes, `lifecycle.parse_verdict(noise + lines)` returns the verdict and stripped notes of the last line in the sequence; and *for any* text without the word `VERDICT`, `parse_verdict` returns `("", "")`, which the lifecycle treats as changes requested.

**Validates: Requirements 29.9, 30.4**

### Property 8: Runner result text has no duplicates of the final report

*For any* final text and list of streamed texts, `result_parts(final, texts, keep)` starts with `final.strip()` when it is non-empty, every later part is non-empty and neither equals nor is contained in the final text, later parts contain no duplicates, there are at most `keep` later parts, and the later parts appear in the same relative order as in `texts`.

**Validates: Requirements 20.2, 30.2**

## Error Handling

### Backend (built)

| Situation | Behavior |
|---|---|
| Domain error in a service | `ConductorError` subclass raised; handler returns `{"error": code, "detail": message}` with 404, 409, 422, 403, 423 or 503 |
| Body fails pydantic validation | FastAPI 422 with `{"detail": [{loc, msg, type}]}` |
| Missing or wrong token | Middleware 401 before the route runs |
| Ollama unreachable or HTTP error | `OrchestratorUnavailable` (503). In the planner job the Mission becomes `failed` (plan) or `completed_with_failures` (replan), a Decision with the error is stored and an `attention.plan_failed` event is recorded. No fallback plan is produced |
| Model returns invalid JSON or an empty valid plan | `ValidationFailed`; same handling as above, with the rejection reasons in the Decision |
| Job handler raises | Scheduler records `last_outcome=error`, increments `failure_count`, records `job.failed`; the loop keeps running. A transient DB error in a tick is logged and the next tick retries |
| Runner stops reporting | Watchdog expires runs whose `lease_until` passed; lifecycle retries or fails the task by attempt count |
| IDE agent never claims an assignment | Watchdog returns the task to `ready` after `ide_claim_timeout_seconds` and restores the attempt |
| Review runs fail twice | Task moves to `blocked` with an `attention.review_blocked` event |
| Emergency_Stop active | Dispatcher returns without dispatch; runner claim returns an empty list; running work continues |

### Host runner

- API unreachable: the tick logs a warning and retries after 3 s. `finish` retries 5 times with a growing delay. Log upload failures are logged and the buffer is dropped (the local `runner-logs/<run>.jsonl` file keeps the full stream).
- Cline cannot start: the error is recorded and `finish` reports `finish_reason=error`, so the task follows the failed-attempt rule.
- Cancel from the API: `hello` returns the run id in `cancel`; the runner terminates the process and reports `cancelled`.

### MCP server

- API errors come back as JSON `{"error": <status or "unreachable">, ...}`; tools never report success for a failed call.
- D12 fix: pinning pydantic prevents the import crash; the container then serves `/mcp`.

### Console

- Every fetch goes through `api.js`; failures throw `ApiError`. Views catch it and render `errorState(message, retry)` in the affected panel, and actions show a toast with the message.
- 401 from any request or close code 4401 on the socket opens the token prompt; after saving, the console reloads the snapshot and reconnects.
- Socket drop: status pill shows "Reconnecting", backoff 1 s doubling to 30 s, snapshot reload and event replay after the new `hello`.
- A view module that fails to load shows an error state with retry; other views keep working.
- Long inference (chat and model calls) keeps the send button disabled with a visible "Orchestrator is thinking" state until the response or error.
- Destructive actions (remove agent, delete project, cancel task, cancel mission, disable job, Emergency_Stop on or off) require a confirm dialog that names the target.

## Testing Strategy

### Dual approach

- Property tests (Hypothesis, already in the API image as `hypothesis==6.131.15`) cover Properties 1 to 7 in `conductor-api/tests`. Property 8 uses the host standard library, so it runs as a seeded randomized `unittest` loop of at least 100 generated cases (Hypothesis is not installed on the host and nothing is installed there, per D14).
- Example and integration tests cover the Scheduler against PostgreSQL and the specific runner defect.
- Smoke and static checks cover the running stack, code standards and documents.

### Property test configuration

- At least 100 examples per property: `@settings(max_examples=100)` (or more) on every Hypothesis test.
- One test function per property, each tagged with a comment in the form `# Feature: conductor-rebuild, Property <n>: <property title>`.
- Generators include the edge cases from the prework: Windows separators, drive letters, `..` segments, whitespace, the whole-repository path `""`, sibling names with shared prefixes, bools passed to int keys, non-dict plan items, forward and self dependencies, verdict words inside notes, final text equal to or contained in streamed texts.

### Test layout and commands

| File | Content |
|---|---|
| `conductor-api/tests/conftest.py` | Builds `conductor_test` URL from the configured database URL, refuses the live `conductor` database, creates the database if missing, sets `CONDUCTOR_DATABASE_URL` before importing `conductor`, creates the schema, provides a `db_clean_jobs` fixture |
| `conductor-api/tests/test_scope_normalize.py` | Property 1 |
| `conductor-api/tests/test_scope_safety.py` | Property 2 |
| `conductor-api/tests/test_scope_overlap.py` | Property 3 plus examples for `effective_touches` fallback |
| `conductor-api/tests/test_planner_invariants.py` | Property 4 plus examples (unknown component, unsafe touches, forward dependency, wrong-typed fields) |
| `conductor-api/tests/test_planner_accounting.py` | Property 5 |
| `conductor-api/tests/test_settings_coercion.py` | Property 6 plus examples for the string key `orchestrator_model` |
| `conductor-api/tests/test_review_verdict.py` | Property 7 plus examples (lowercase verdict, missing verdict) |
| `conductor-api/tests/test_scheduler.py` | Integration examples for `claim_due`, `_record`, `ensure_jobs`, `run_now` against `conductor_test` |
| `scripts/automation/tests/test_conductor_runner.py` | Example tests for the duplication defect |
| `scripts/automation/tests/test_runner_result_property.py` | Property 8 randomized loop (seeded, at least 100 cases) |

Commands:

- Backend: `docker exec conductor-api python -m pytest /app/tests -p no:cacheprovider -q`
- Runner: `python -m unittest discover -s scripts/automation/tests -v`
- All checks: `powershell -File scripts/verification/verify.ps1`

### Scheduler integration examples

1. A due, enabled, unpaused job is claimed once; `running_since` is set and `next_run_at` is `now + interval_seconds` within 5 s.
2. An immediate second `claim_due()` returns nothing for that job.
3. Paused or disabled jobs are never claimed.
4. A job whose `running_since` is older than `STALE_RUN_SECONDS` is claimable again.
5. `_record(name, "error", ...)` clears `running_since`, increments `run_count` and `failure_count`; a later `"ok"` resets `failure_count` to 0.
6. `ensure_jobs()` creates missing rows for every `JobSpec` and clears `running_since` on existing rows (restart recovery).
7. `run_now(name)` makes a job due on the next claim.

These tests only touch `conductor_test`. The live database, the live Mission and the seed script are never used by tests.

### Smoke and static checks

- `check_dashes.py` and `check_standards.py` run over the repository.
- `smoke_test.py` runs read-only requests against the live stack, including every console module URL, so a broken import path in the console is caught.
- Console behavior is reviewed by hand at the console checkpoint: token prompt, project context persistence and reset, and reconnect. The socket drop is simulated by switching the browser to offline mode in developer tools, not by restarting `conductor-api`, so the live Mission is not disturbed.

### Why some areas have no property tests

- Console views are UI rendering and interaction, and the console has no build step or JS test runner; smoke checks and manual review apply.
- Scheduler, Event_Stream, migrations and authentication are infrastructure behavior with few meaningful input variations; integration and smoke tests apply.

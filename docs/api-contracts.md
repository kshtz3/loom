# API Contracts

Owning milestone: M3

This document records the REST, multiplexed SSE, and Tauri v2 Desktop IPC contracts (including the Wave 1.5 M22 Desktop IDE Contract & Security Freeze per `ADR-013`).

## 1. Standard Response Envelope & Auth

- Every `/api/*` JSON response uses the standard envelope or typed Pydantic `response_model`.
- Operator sessions authenticate via `Authorization: Bearer <session_token>` (`POST /api/auth/login`).
- In `loom-desktop` (Tauri v2), long-lived operator tokens stay inside Rust OS `keyring` (`dev.aide.desktop`) and are injected by Rust-proxied `api_fetch` / `api_sse_subscribe` commands (never exposed to WebView `localStorage`).

## 2. Frozen Wave 1.5 M22 Contracts

### 2.1 Canonical Routes, Flags & CORS Origins
- **Desktop Audit Endpoint:** `POST /api/audit/desktop-event` (operator session required; rejects `SERVICE_PRINCIPAL` and agent `Session_Token`). Allowed actions: `desktop.terminal.elevated_requested`, `desktop.terminal.elevated`, `desktop.terminal.elevated_denied`, `desktop.workspace.trusted`, `desktop.file.saved`.
- **Quarantined CaMeL Flag:** `LOOM_QUARANTINED_EXPLORER=true` (canonical environment variable across `sandbox_dispatch.py` and `loom-agent/src/config.py`).
- **Tauri Production CORS Origins:** `tauri://localhost`, `http://tauri.localhost`, `https://tauri.localhost` (dev Vite origins gated behind explicit dev mode).
- **IDE Sessions & Tabs:**
  - `GET /api/ide/sessions`, `POST /api/ide/sessions`, `PATCH /api/ide/sessions/{session_id}`
  - `GET /api/ide/sessions/{session_id}/tabs`, `PUT /api/ide/sessions/{session_id}/tabs`
- **Multi-Agent Group Threads:**
  - `GET /api/projects/{project_id}/threads`, `POST /api/projects/{project_id}/threads`
  - `GET /api/threads/{thread_id}/messages`, `POST /api/threads/{thread_id}/messages`
- **Project Git Clone / Workspace Init:**
  - `POST /api/projects/{project_id}/git/clone`
- **AIDE Intelligence, Wiki Cache, Ledger & Topology (BRD_AIDE):**
  - `GET /api/projects/{project_id}/files/map` (Atlas parallel workspace index + symbol RepoMap cached in Valkey)
  - `GET /api/projects/{project_id}/wiki`, `POST /api/projects/{project_id}/wiki/query`, `POST /api/projects/{project_id}/wiki/audit` (Karpathy 3-layer wiki + Postgres/Valkey hot cache)
  - `GET /api/projects/{project_id}/ledger`, `POST /api/projects/{project_id}/ledger/verify` (`verify/ledger.tsv` proof state + staleness invalidation + 4-gate summary)
  - `GET /api/projects/{project_id}/topology` (Live agent topology snapshot for animated `@xyflow/react` dashboard)
  - `POST /api/orchestrator/dispatch` (Immediate task dispatch + status ping across sandbox & MCP agents)

### 2.2 Multiplexed SSE Contract (`/api/v1/events`)
- Single persistent SSE stream per desktop/browser session (`HTTP/1.1` safe under Uvicorn 6-connection cap), backed by Valkey (`loom-redis`).
- Response headers: `Cache-Control: no-cache, no-transform`, `X-Accel-Buffering: no`.
- Heartbeat comments (`: heartbeat\n\n`), typed topic payloads (`mission`, `trajectory`, `logs`, `chat`, `thread`, `approval`, `agent_message`, `file_changed`), and terminal `done` event when a scoped run ends.

### 2.3 Tauri v2 IPC Signatures (`#[tauri::command(rename_all = "snake_case")]`)
- `desktop_info() -> DesktopInfo`
- `pty_spawn(cwd?, cols?, rows?, on_data: Channel<PtyChunk>) -> String`
- `pty_write(session_id: String, data: String) -> ()`
- `pty_resize(session_id: String, cols: u16, rows: u16) -> ()`
- `pty_close(session_id: String) -> ()`
- `launch_admin_terminal(cwd?: String, confirmed: bool) -> ElevationResult` (native Rust confirmation check + detached/helper OS elevation + fail-closed `POST /api/audit/desktop-event`)
- `atlas_scan_workspace(root: String, max_entries?: usize) -> AtlasScanResult` (parallel gitignore-aware Rust indexer)
- `api_fetch(method: String, path: String, body?: String) -> ApiProxyResponse`
- `api_sse_subscribe(path: String, last_event_id?: String, on_event: Channel<SseFrame>) -> String`
- `api_sse_close(subscription_id: String) -> ()`
- `workspace_trust(path: String) -> WorkspaceTrustStatus`

### 2.4 Window Capabilities & Monaco CSP
- `"main"` window (`capabilities/main.json`): granted `core:default`, `core:event:default`, and scoped desktop IPC.
- `"preview"` window (`capabilities/preview.json`): zero PTY, keychain, elevation, or workspace mutation IPC.
- `tauri.conf.json` CSP: `script-src 'self'` strictly locked (local `loader.config({ monaco })` + `worker-src 'self' blob:`), `style-src 'self' 'unsafe-inline'` explicitly permitted for Monaco/xterm DOM injection while keeping zero inline CSS in React code.

## 3. M23 Antigravity & Kiro IDE Contracts

### 3.1 Multi-Provider Orchestrator Chat & Workflows
- `GET /api/orchestrator/providers?project_id=...`: returns configured vs unconfigured providers (`nvidia`, `google`, `github_copilot`, `kiro`, `anthropic`, `openrouter`, `openai`, `ollama`) with model catalogs, credential counts, and active default.
- `GET /api/orchestrator/workflows?project_id=...`: aggregates built-in (`/brd`, `/swarm`, `/verify`, `/fix`, `/audit-sec`), repo `.agents/workflows/*.md` / `.kiro/workflows/*.md` / `.loom/workflows/*.md`, and project custom DB workflows.
- `POST /api/orchestrator/workflows`: creates or updates a custom workflow playbook in `Setting` (`workflows:{project_id}`).
- `DELETE /api/orchestrator/workflows/{workflow_id}?project_id=...`: removes a custom workflow.
- `POST /api/orchestrator/workflows/{workflow_id}/run`: expands workflow template/steps and executes through orchestrator chat.
- `POST /api/orchestrator/chat`: extends `ChatIn` with optional `provider`, `model`, `mode` (`ask|plan|agent|swarm|spec`), `reasoning_effort` (`low|medium|high|xhigh`), `temperature`, `max_tokens`, `workflow_id`, `thread_id`, `mentions`, `attachments`, and `ai_settings`; persists `metadata_json` on `ChatMessage` (Migration `0026`).
- `POST /api/projects/open-local`: binds or creates a project by normalized local workspace directory path `{ path, name? }`.

### 3.2 Desktop Workspace FS & Custom Titlebar Window IPC (`#[tauri::command(rename_all = "snake_case")]`)
- `workspace_pick_folder() -> Option<String>` (native OS dialog returning a validated non-system directory).
- `workspace_list_dir(root: String, rel_path?: String) -> Vec<WorkspaceFsEntry>` (dirs-first sorted directory listing excluding `.git` and escaping symlinks/junctions).
- `workspace_read_file(root: String, rel_path: String) -> WorkspaceFileContent` (`<= 4 MiB`, UTF-8 & NUL-guarded).
- `workspace_write_file(root: String, rel_path: String, content: String) -> WorkspaceWriteResult` (atomic write inside canonical root + `desktop.file.saved` best-effort audit).
- `workspace_create_entry(root: String, rel_path: String, is_dir: bool) -> ()`
- `workspace_rename_entry(root: String, old_rel_path: String, new_rel_path: String) -> ()`
- `workspace_delete_entry(root: String, rel_path: String) -> ()`
- `"main"` window capabilities (`capabilities/main.json`) include minimal `core:window:allow-{minimize,toggle-maximize,is-maximized,close,start-dragging}` with `"decorations": false` in `tauri.conf.json`. `"preview"` remains zero-privilege.

Back to the [index](INDEX.md).

# ADR-013: Standalone Cross-Platform Desktop IDE (Tauri v2)

Status: Accepted (amends ADR-011 for the human-operated desktop application)

## Context

`ADR-011` restricted Loom Console to a browser-based Artifact & Verification Inspector with zero external IDE bridges, LSP/DAP servers, or interactive editors. The operator now requires a standalone cross-platform desktop application (Windows, macOS, Linux) with a full interactive IDE experience (workspace explorer, multi-tab code editor, integrated local PTY terminal with explicit OS-native admin elevation, and local language tooling) while preserving Loom's zero-credential agent sandboxes (`ADR-012`), CetusGuard socket isolation, and Streamable HTTP `loom-mcp` boundaries.

## Decision

Package `loom-console` inside a **Tauri v2 (Rust)** standalone desktop shell (`loom-desktop/`) alongside the existing browser build (`loom-console`), creating a **human-supervised, AI-first multi-agent Desktop IDE** where autonomous agents work in loop together on the selected workspace while the operator supervises with full source control and IDE capabilities:

Consequences:
1. **Reused Open-Source IDE Core (MIT / Apache-2.0):** Reuse **Monaco Editor** (`monaco-editor` / `@monaco-editor/react`, MIT -- VS Code's editor & diff engine), **`@xterm/xterm` + `@xterm/addon-fit`** (MIT), and **Tauri v2 + `portable-pty` + `keyring`** (MIT/Apache-2.0) to deliver VS Code-grade editing, diffing, and multi-tab PTY terminals with minimal custom boilerplate.
2. **Human-Supervised Multi-Agent Loop & Host Privilege Boundary:** Autonomous agents (`loom-agent` sandboxes + external MCP agents) work in loop together on the selected project/workspace (`loom-api` 10-phase loop, Git worktrees, 4-gate verification, `LOOM_QUARANTINED_EXPLORER=true` CaMeL guards). The Tauri Rust host exposes local filesystem, Git (`core.hooksPath=/dev/null`), binary `tauri::ipc::Channel` PTY streams (`portable-pty`), and OS keychain (`keyring`) exclusively to the `"main"` desktop window (while isolating untrusted previews in a zero-IPC `"preview"` window).
3. **Cross-OS Detached Admin Terminal Elevation & Fail-Closed Audit:** Embedded `portable-pty` runs strictly unprivileged. Admin/elevated sessions use a detached native elevated console on Windows (`ShellExecuteExW("runas")`), safe `argv`/`quoted form of` `osascript` on macOS, and a `.deb` helper binary (`/usr/lib/loom-desktop/loom-elevate`) + Polkit policy (with generic `pkexec` fallback on `.AppImage`) on Linux, gated behind native Rust confirmation and fail-closed `POST /api/audit/desktop-event` logging.
4. **CSP, Local Bundling & Multiplexed SSE:** `monaco-editor` is bundled locally via `loader.config({ monaco })` + `worker-src 'self' blob:` (zero CDN fetches), `script-src 'self'` remains strictly locked, and `style-src 'self' 'unsafe-inline'` is explicitly permitted in `tauri.conf.json` for Monaco/xterm DOM injection while keeping zero-inline-CSS lint (`hygiene/check_no_inline_css.py`) on all first-party React code. All 18 keep-alive IDE views share a single multiplexed Valkey-backed SSE stream (`/api/events/stream`).
5. **External IDE Ban Retained for Agents & External Tool Pinning:** `loom-agent` containers remain hardened (`--cap-drop=ALL`, `--user 10001:10001`, `--read-only`), external tools connect exclusively via `loom-mcp` over Streamable HTTP with externally mounted read-only `LOOM_MCP_TOOL_PINS`, and `loom-desktop` communicates exclusively with `loom-api` over strict CORS-allowlisted HTTPS/SSE (never direct DB/Valkey/Docker socket access).

## Alternatives

1. **Electron + Node.js:** Rejected due to ~150+ MB binary size, bundled Chromium/Node memory overhead, and larger attack surface compared to Tauri v2's Rust core and OS WebView.
2. **Browser-Only IDE (`code-server` / WebContainer):** Rejected because browsers cannot provide native cross-OS admin terminal elevation, OS keychain storage, or native Docker Compose process lifecycle control.

## License notes

- `tauri` (v2): Apache-2.0 / MIT (approved)
- `portable-pty`: MIT (approved)
- `keyring`: MIT / Apache-2.0 (approved)
- `@xterm/xterm` + `@xterm/addon-fit`: MIT (approved)
- `@codemirror/view` / `@codemirror/state` / `@codemirror/commands`: MIT (approved)

## Revisit trigger

Revisit if Tauri v2 WebView inconsistencies across Linux distributions require bundling a uniform Chromium runtime or if desktop packaging CI exceeds maintainability thresholds.

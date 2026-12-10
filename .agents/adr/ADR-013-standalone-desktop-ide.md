# ADR-013: Standalone Cross-Platform Desktop IDE (Tauri v2)

Status: Accepted (amends ADR-011 for the human-operated desktop application)

## Context

`ADR-011` restricted Loom Console to a browser-based Artifact & Verification Inspector with zero external IDE bridges, LSP/DAP servers, or interactive editors. The operator now requires a standalone cross-platform desktop application (Windows, macOS, Linux) with a full interactive IDE experience—workspace explorer, multi-tab code editor, integrated local PTY terminal with explicit OS-native admin elevation, and local language tooling—while preserving Loom's zero-credential agent sandboxes (`ADR-012`), CetusGuard socket isolation, and Streamable HTTP `loom-mcp` boundaries.

## Decision

Package `loom-console` inside a **Tauri v2 (Rust)** standalone desktop shell (`loom-desktop/`) alongside the existing browser build (`loom-console`), creating a **human-supervised, AI-first multi-agent Desktop IDE** where autonomous agents work in loop together on the selected workspace while the operator supervises with full source control and IDE capabilities:

Consequences:
1. **Reused Open-Source IDE Core (MIT / Apache-2.0):** Reuse **Monaco Editor** (`monaco-editor` / `@monaco-editor/react`, MIT — VS Code's editor & diff engine), **`@xterm/xterm` + `@xterm/addon-fit`** (MIT), and **Tauri v2 + `portable-pty` + `keyring`** (MIT/Apache-2.0) to deliver VS Code-grade editing, diffing, and multi-tab PTY terminals with minimal custom boilerplate.
2. **Human-Supervised Multi-Agent Loop & Host Privilege Boundary:** Autonomous agents (`loom-agent` sandboxes + Antigravity via `loom-mcp`) work in loop together on the selected project/workspace (`loom-api` 10-phase loop, Git worktrees, 4-gate verification). The Tauri Rust host exposes local filesystem, Git, `portable-pty` terminal, and OS keychain (`keyring`) to the supervised IDE UI; **admin/elevated terminal sessions** require explicit per-tab operator confirmation (`ShellExecuteW("runas")` UAC / `osascript` / `pkexec`) and log `desktop.terminal.elevated` to `/api/audit`—never callable autonomously by `loom-agent` containers.
3. **Dual-Target Frontend:** `loom-console` remains buildable as a static web app for Docker (`nginx`) and as the embedded UI for `loom-desktop`, gated behind a runtime capability adapter (`src/core/desktop-bridge.ts`).
4. **External IDE Ban Retained for Agents:** `loom-agent` containers remain hardened (`--cap-drop=ALL`, `--user 10001:10001`, `--read-only`), and external tools continue connecting exclusively via `loom-mcp` over Streamable HTTP.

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

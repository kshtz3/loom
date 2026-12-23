# AIDE Desktop IDE

Standalone cross-platform Tauri v2 desktop shell for AIDE (`dev.aide.desktop`, `ADR-013`). Packages `loom-console` with a hardened Rust host providing:

- **Streaming PTY (`pty.rs`)**: `tauri::ipc::Channel<PtyChunk>` output, strict env-var scrubbing (`cmd.env_clear()` with minimal allowlist), canonicalized `cwd`, bounded session/size limits, and explicit child reaping (`kill` + `wait`) on tab close, `Drop`, window destroy, and app exit.
- **Injection-Resistant Elevation (`elevation.rs`)**: Operator-confirmed UAC (`-EncodedCommand` with UTF-8 Base64 path literals on Windows), `osascript` `on run argv` + `quoted form` on macOS, and discrete-argv `pkexec` on Linux, gated by fail-closed `POST /api/audit/desktop-event` calls when connected.
- **Keychain & Token Custody (`keychain.rs`, `proxy.rs`)**: OS `keyring` storage under `dev.aide.desktop` with fallback migration from `dev.loom.desktop`, isolated session namespace (`dev.aide.desktop.session`), reserved-key rejection on public `keychain_*` commands, HTTPS-remote / loopback-HTTP enforcement, redirect-disabled `reqwest` (`rustls-tls`) proxy, SSRF path allowlisting, and UTF-8-safe incremental SSE streaming.
- **Atlas Fast Explorer (`atlas.rs`)**: Parallel `ignore::WalkBuilder` workspace index respecting `.gitignore`, excluding `.git`, skipping escaping symlinks, and clamping results to 100,000 entries.
- **Capability Isolation**: `capabilities/main.json` binds core permissions to `"main"`; `capabilities/preview.json` grants zero IPC permissions; every Rust command enforces `window.label() == "main"`.

## Build & Check

```bash
cd loom-console && npm ci && npm run build
cd ../loom-desktop/src-tauri && cargo check && cargo test
```

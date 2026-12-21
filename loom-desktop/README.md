# Loom Desktop IDE

Standalone cross-platform Tauri v2 desktop shell for Loom (`ADR-013`). Packages `loom-console` with a Rust core providing workspace-scoped filesystem/Git guards, `portable-pty` terminal sessions, OS keychain custody (`keyring`), and explicit operator-confirmed OS-native elevation (`ShellExecuteExW`, `osascript`, `pkexec`).

## Build & Check

```bash
cd loom-console && npm install && npm run build
cd ../loom-desktop/src-tauri && cargo check
```

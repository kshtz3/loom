---
trigger: always_on
description: Permanent architectural ban on external IDE integrations, LSP/DAP servers, and M12 IDE roadmap scope; mandates API-keyed loom-mcp as sole external bridge.
---

# Zero External IDE Integrations Policy

1. **Hard Architectural Ban:** Loom MUST NOT include, build, or integrate external IDE plugins or bridges (VS Code, Cursor, JetBrains, Eclipse, Windsurf, ACP), Language Server Protocol (LSP) servers, Debug Adapter Protocol (DAP) adapters, or inline AI ghost-diff code editors.
2. **Retirement of Legacy M12:** Permanently mark legacy milestone M12 ("Deep IDE Intelligence") as **RETIRED / REMOVED** in `tasks.md` and `docs/roadmap.md`. Do not carry forward any LSP/DAP tasks.
3. **Loom IDE & Console Boundary:** Within Loom Desktop IDE (`ADR-013`) and browser Console, local workspace editing (Monaco), source control, and native PTY/admin terminal elevation belong strictly to the human-supervised desktop host (`loom-desktop`). Agent sandboxes (`loom-agent`) never access host PTY, OS keychain, or external IDE LSP/DAP bridges.
4. **Sole External Integration Mechanism:** Any external tool, script, or agent wishing to interact with Loom MUST connect exclusively via `loom-mcp` over **Streamable HTTP** using a project- and tool-scoped Layer 1 API key.

---
trigger: always_on
description: Permanent architectural ban on external IDE integrations, LSP/DAP servers, and M12 IDE roadmap scope; mandates API-keyed loom-mcp as sole external bridge.
---

# Zero External IDE Integrations Policy

1. **Hard Architectural Ban:** Loom MUST NOT include, build, or integrate external IDE plugins or bridges (VS Code, Cursor, JetBrains, Eclipse, Windsurf, ACP), Language Server Protocol (LSP) servers, Debug Adapter Protocol (DAP) adapters, or inline AI ghost-diff code editors.
2. **Retirement of Legacy M12:** Permanently mark legacy milestone M12 ("Deep IDE Intelligence") as **RETIRED / REMOVED** in `tasks.md` and `docs/roadmap.md`. Do not carry forward any LSP/DAP tasks.
3. **Loom Console Inspection Boundary:** Within Loom Console, code viewing, Git diffs, logs, and previews exist strictly as an **Artifact & Verification Inspector** to supervise autonomous agents--not as a full manual browser IDE.
4. **Sole External Integration Mechanism:** Any external tool, script, or agent wishing to interact with Loom MUST connect exclusively via `loom-mcp` over **Streamable HTTP** using a project- and tool-scoped Layer 1 API key.

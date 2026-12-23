---
name: Bugfix & Regression Guard
slash: /fix
description: Reproduce root cause, apply clean modular fix, and add deterministic regression test.
mode: agent
---
Diagnose and resolve the reported issue end-to-end:
- Inspect exact failing component logs, tracebacks, or screenshots.
- Identify root cause in backend API, desktop Rust host, gateway, or React workbench.
- Apply minimal surgical fix and add regression coverage that fails without the fix.

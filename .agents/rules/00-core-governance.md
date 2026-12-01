---
trigger: always_on
description: Core repository governance, ADR conflict resolution, task board ownership, and durable progress hygiene for Loom.
---

# Core Governance & Source-of-Truth Protocol

1. **Authoritative Documents:** Read and honor `.agents/INDEX.md`, `.agents/RULES.md`, `.agents/DO_AND_DONT.md`, `.agents/ARCHITECTURE.md`, `.agents/adr/`, `.kiro/specs/loom-platform/requirements.md`, `design.md`, `tasks.md`, and `docs/TRACEABILITY.md` whenever present in the repository.
2. **Resolving Contradictions (e.g., ADR-005 vs Task 9.1):**
   - Never silently ignore or overwrite an accepted ADR.
   - Inspect actual implemented code first.
   - Document conflicting clauses, migration cost, and recommendation in a new superseding ADR (e.g., `ADR-009`), update affected specs, and only then implement.
3. **Single Task Board:** Use `.kiro/specs/loom-platform/tasks.md` as the sole task tracker. Do not invent parallel markdown TODO lists. Verify every existing `[x]` checkbox against live code before trusting it.
4. **Sequential Execution Order:** Complete Phases 0 through 7 (Audit -> Credential Cells -> Zero-IDE MCP -> Fleet & Rulebook Compiler -> Durable Engine & Merge Queue -> Backend Parity -> 4-Surface Console -> Hardening & Two-Project Acceptance) before touching M11, M13, or M14. M12 (Deep IDE Intelligence) is permanently retired.
5. **Human Approval Boundaries:** Pause and request explicit operator confirmation before destructive DB operations, production deployments, credential/permission elevation, external spending changes, or irreversible Git history rewrites. Never delete existing database volumes.
6. **File Ownership & Handoffs:** Never edit files outside your assigned delegation scope without an explicit orchestrator handoff.

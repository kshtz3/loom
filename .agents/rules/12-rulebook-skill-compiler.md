---
trigger: model_decision
description: Architecture and algorithms for Loom's 5-tier Rulebook & Open Agent Skill Assignment Compiler, branding exclusion, and downward subagent inheritance.
---

# Five-Tier Rulebook & Skill Assignment Compiler Specification

Apply this specification whenever designing, modifying, or testing Loom's Orchestrator assignment engine, Rulebook storage, or Skill Registry.

1. **Strict Separation of Concepts:**
   - **Rulebooks:** Concise, versioned engineering invariants and quality standards (e.g., API Design, DB Safety, TDD, Security). They NEVER contain Loom Console's visual styling, colors, or branding.
   - **Agent Roles:** Static responsibility, allowed MCP tool groups, model preset tier, write scope, and mandatory Rulebook bindings across the 13 runtime SDLC roles.
   - **Skills:** Reusable multi-step procedures packaged in Open Agent Skills format (`SKILL.md` with YAML frontmatter `name`, `description` + negative boundaries, `scripts/`, `references/`, `assets/`).
2. **Five-Tier Compilation Order (Immutable Precedence):**
   1. Non-overridable Platform Invariants
   2. Target-Project Engineering Conventions (derived from target repo, never Loom UI)
   3. Assigned Role Rulebooks
   4. Task-Specific Delegation Brief (Objective, Output Schema, Tool/Source Guidance, File Boundaries & Stop Conditions)
   5. Dynamically routed Skills (progressive disclosure: ~100-token metadata index first; body <5,000 tokens on activation)
3. **Auditable Bundle Persistence:** Every compiled assignment persists `rulebook_ids`, `rulebook_versions`, `skill_ids`, `skill_sha256_hashes`, `role`, `credential_cell_id`, `allowed_tools`, `writable_globs`, `max_turns`, `max_usd`, and deterministic `policy_hash` linked to the `attempt_id`.
4. **Monotonic Subagent Attenuation:** On subagent spawn, compute strict set intersections for tools, writable file globs, and credential pools, and cap `child.max_usd <= remaining(parent.max_usd)` and `child.max_turns <= remaining(parent.max_turns)`. Reject any spawn request attempting privilege broadening with HTTP 403 / PolicyViolationError.

---
name: git-safety
description: Safe Git workflow for isolated task worktrees, clean commits, conflict handling, and avoiding destructive history rewrites.
license: in-house
---

# Git Safety Procedure

1. Operate only inside the assigned task worktree branch; never modify main directly.
2. Inspect `git status` and `git diff` before staging to avoid committing unintended files.
3. Never run force-push, hard reset on shared branches, or destructive clean commands without Approval.
4. Abort merges cleanly on conflict, mark the task blocked, and report conflicting files.
5. Attribute commits to the agent, task, and attempt identifier.

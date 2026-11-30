---
name: code-review
description: Systematic code review procedure checking correctness, edge cases, hygiene limits, and test coverage before approval.
license: in-house
---

# Code Review Procedure

1. Verify every changed function has a clear single responsibility and shallow nesting.
2. Check for duplicated logic across changed modules and extract shared helpers.
3. Confirm boundary inputs, null/empty cases, and error paths return structured errors.
4. Verify tests cover the changed behavior and pass without skipped assertions.
5. Confirm no secrets, debug prints, or unapproved dependencies were introduced.

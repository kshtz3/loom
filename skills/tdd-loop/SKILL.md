---
name: tdd-loop
description: Test-driven development loop for writing failing tests first, implementing minimal passing code, and refactoring cleanly.
license: in-house
---

# TDD Loop Procedure

1. **Fresh-Context Bounded Iteration**: Start each iteration from durable disk/DB state (`tasks.md`, failing test output, and `agent_learning` role brief) rather than letting conversation context degrade; enforce explicit turn/iteration and budget caps.
2. **Write Failing Spec First**: Write a focused failing test that specifies the required behavior, boundary inputs, and deterministic invariant check.
3. **Confirm Expected Failure**: Run the test suite to verify the new test fails for the expected reason.
4. **Minimal Implementation & Machine Invariant Check**: Implement the cleanest minimal change to pass, and verify compact post-condition assertions (exit codes, schema parity, `python -m hygiene.run_all`).
5. **Refactor & Record Learning**: Extract duplicated helpers while keeping tests green, then record a concise distilled `lesson_learned` (and `tokens_saved` or `failure_category`) via `/api/skills/learnings` when closing an attempt.

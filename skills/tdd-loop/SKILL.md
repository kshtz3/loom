---
name: tdd-loop
description: Test-driven development loop for writing failing tests first, implementing minimal passing code, and refactoring cleanly.
license: in-house
---

# TDD Loop Procedure

1. Write a focused failing test that specifies the required behavior and edge cases.
2. Run the test suite to confirm the new test fails for the expected reason.
3. Implement the minimal, clean change needed to make the test pass.
4. Re-run the full relevant test suite and hygiene checks.
5. Refactor duplicated or overly long functions while keeping all tests green.

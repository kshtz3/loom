# Finish remaining Loom tasks: FEAT-001 to FEAT-011 and convergence fix

Eleven coder steps and one fixer ticked about 150 tasks and added code, tests and docs. They did not finish the board: 45 checkbox lines in tasks.md are still `[ ]`, and several are open because of a self-imposed pacing rule ("one migration per session", "no migration this session"), not a technical blocker. The request was to execute every remaining task. The Sonar gate is also recorded as RED and the dod.py final checkpoint is open.

**Watch for:** open tasks that are deferred by choice (9.x console views, 11.1b, 11.4b, 11.6b, 11.7b, 14.1b, 14.2b, 15.1b, 15.3b), a RED Sonar gate with 0.0 coverage on 5 components, and `loom-console/node_modules` tracked in git.

**Verdict**: NEEDS_CHANGES

## High-level view

Backend work is largely done and well evidenced. This covers the execution cell quota ledger, fail-closed Gatehouse, loom-mcp OAuth helpers, worktree and schema guards, the M8 routes, the loop engine, gateway inbound auth, the plugin registry and the audit export. Each FEAT file records test counts (loom-api 806 passed, gateway 123, agent 131, mcp 77, console 56) and "hygiene 0 findings". These come from the agents' own records and were not re-run here.

The console side of M8 stopped at 9.3, 9.5 and 9.7. Tasks 9.1e, 9.4, 9.6, 9.10, 9.13, 9.16 to 9.20 and the tests and checkpoints 9.11, 9.12, 9.14, 9.15, 9.21 and 9.22 are open. FEAT-007 is marked "completed" in its JSON, but its own findings list these as "NOT done". The step status therefore does not match the acceptance state.

The final gates were not reached. 11.6b, 11.7b, 11.9 and 15.5 are open, and Sonar is RED for all 6 components.

<details>
<summary>Issues (9)</summary>

1. **Open tasks not executed (confirmed)** - 45 `[ ]` lines remain in tasks.md (8.30, 8.30a, 8.30d, 8.31a, 9, 9.1e, 9.4, 9.6, 9.10 to 9.22, 10, 10.6a, 11.x, 12, 14.x, 15.3b and others). The request was to execute all of them. Implement them or record a precise technical blocker for each.
2. **Blockers that are pacing rules (confirmed)** - FEAT-009, FEAT-010 and tasks.md 15.3b defer migrations ("one migration per session", "no migration this session"). Delivering 14.1b (0021_code_graph), 14.2b and 15.3b requires migrations. Do them in sequence with a verified backup each and a single alembic head. Migration 0021_plugins already took the 0021 slot, so renumber the code graph and runners migrations in tasks.md.
3. **Parent tasks looking done or inconsistent (confirmed)** - 8.30 and 8.30a stay unticked although FEAT-003 is "completed" and its findings describe the cell ledger, ACL and the Gatehouse. Reconcile: tick them with evidence or state what is missing.
4. **Step status vs findings (confirmed)** - FEAT-007, FEAT-009, FEAT-010 and FEAT-011 have `status: completed` and `blocked_reason: null` while their findings list unfinished work. Set status and blocked_reason truthfully.
5. **Sonar gate RED (confirmed)** - dod.py with Sonar fails: coverage 0.0 for loom-mcp, gateway, agent, common and console, plus 24 issues. 11.9 cannot be ticked. Fix coverage reporting or the issues, or record why not.
6. **Live-stack evidence missing (confirmed)** - 11.4b (restart the real container), 11.6b (isolated acceptance compose run) and 11.7b (kill an agent container) are not run. The live DB is at 0019 and only the test DB exercised 0020 and 0021. State this plainly in the acceptance report.
7. **Unwired code (confirmed)** - 8.34a: MergeQueue has no production caller and attempt_db is not wired into sandbox_dispatch or claims.end_attempt. 10.6a: the default loop handlers are generic. Tasks ticked on tests of the pieces do not prove runtime behavior.
8. **node_modules tracked in git (confirmed)** - 8712 files under `loom-console/node_modules` are tracked (since 849d293), so every `npm install` dirties the tree (modified `.package-lock.json` and hundreds of untracked packages are uncommitted now). `loom-console/dist` is also tracked and rebuilt. Add a `.gitignore` entry and `git rm --cached`, or state the reason for tracking them.
9. **Uncommitted state (confirmed)** - `.agents/tasks/finish-loom-tasks/` files (context, task, plan, FEAT-001, 002, 006) are untracked and node_modules is modified. Commit or ignore them.

</details>

<details>
<summary>Details</summary>

### Board reconciliation versus hard constraints

Checked on the diff 9b7a3b4..HEAD (excluding node_modules, dist and JSON): no em-dashes added, no `style={` inline CSS added, one new migration (0021_plugins) so the Alembic chain stays linear, and the dependency register gained rows for `node:22-alpine` and `@vitest/coverage-v8`. No OpenTelemetry packages were added because 11.1b is open, so no register rows are missing for them. The only `os.environ` reads in added lines are in test and acceptance helpers (`tests/acceptance/acceptance_settings.py` is declared the single reader, plus chaos, perf and the Valkey test DB override). Hygiene is recorded as passing with these, but a few reads sit outside that file (chaos, perf, loom-api test fixtures). This is a possible gap against the config-module rule, and I did not trace whether hygiene exempts tests. Zero plaintext provider keys: FEAT-003 added a provider-key refusal in `containers/spec.py` and tests/security covers `/proc/self/environ`. This rests on the recorded results only.

### Verification evidence quality

Evidence is specific (counts per suite, commands, the backup name `loom-db-20261201-203637`). The FEAT-008 note about orphan pytest processes deadlocking `loom_test` shows real environment problems were handled. FEAT-004 and FEAT-005 record a dev-only gap: the loom-docker-proxy container was still running at the time. Nothing was re-run for this review.

### Honesty of unrun items

Commit messages and FEAT-011 state which Sonar, live and chaos steps did not pass or were not run. That is honest. The problem is the amount left open and the "completed" step statuses, not hidden results.

</details>

## Files

<details>
<summary>File map</summary>

201 files changed since 9b7a3b4. Main areas: loom-api (routers, containers, loop, plugins, scheduler, migration 0021), loom-gateway (inbound auth, routing, Gatehouse), loom-mcp (OAuth helpers), loom-console (command center, Kanban, git workbench, loop stepper, marketplace), tests (property, security, perf, acceptance, chaos), scripts/verification (dod, sonar_scan), docs (environment, acceptance report, traceability), tasks.md. Full diff: `git diff 9b7a3b4 HEAD`.

</details>

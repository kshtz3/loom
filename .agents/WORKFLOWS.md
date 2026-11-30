# Loom Workflows

## 1. Task lifecycle

```
backlog -> ready -> claimed -> running -> in_review -> verifying -> done
                        |          |          |            |
                        v          v          v            v
                     ready     blocked     failed       failed
Any state may move to cancelled.
```

- Transitions go through one function, `registry.transition()`, used by the API, MCP and the scheduler.
- `verifying` to `done` requires evidence for every required acceptance criterion. Evidence records checksum, creator and timestamp.
- Platform, IDE or external-tool failures do not count as an agent's retry. They are recorded with `retry_counted=false`.
- Cancelling a task releases its lease and sandbox promptly, and late writes from a cancelled workflow are discarded.

## 2. Dispatch of an agent attempt

1. The scheduler or an operator selects a ready task.
2. The claim service takes a row lock in Postgres and a lease in Valkey. Exactly one claimant wins.
3. The workspace module creates a worktree on `task/<task_id>`.
4. The container manager starts a hardened sandbox with only that worktree mounted.
5. `loom-agent` runs, calling `loom-gateway` and `loom-mcp` with a Session_Token.
6. On completion the sandbox is destroyed or reset, the claim is released, and evidence references are written.
7. Dispatch refuses while the kill switch is active or while the registry is rebuilding.

## 3. Change workflow for contributors

1. Read INDEX.md, RULES.md and the requirement and design sections the task cites.
2. Write the failing test or property first.
3. Implement the smallest change that passes.
4. Wire it into the running service so nothing is orphaned.
5. Run hygiene checks and the relevant tests.
6. Update documentation made stale by the change.
7. Commit with a Conventional Commit message and open a pull request.

## 4. Migration workflow

1. Confirm a verified backup exists (`scripts/require_verified_backup.py`).
2. Write the model change and an Alembic revision that extends the single chain.
3. Run the model and migration diff check.
4. Test upgrade and downgrade against seeded data with zero row loss.
5. Apply to a copy first. Apply to the real database only after the copy passes.

## 5. Approval workflow

1. A High-risk operation creates a pending Approval and pauses its workflow.
2. A notification event reaches the operator console.
3. An approver decides with a recorded reason. Separation of duties may require a different person from the requester.
4. Approval resumes the workflow. Rejection or the default 24 hour expiry aborts the operation.
5. Every step writes an audit entry.

## 6. Incident workflow

1. Use the kill switch at the narrowest scope that stops the harm: agent, project or platform.
2. Preserve logs, evidence and the audit trail. Do not delete anything.
3. Rotate any credential that may have been exposed. Rotation re-encrypts stored rows without downtime.
4. Restore from a verified backup only when data is damaged, and record the restore in the audit log.
5. Write a short post-incident note and add a regression test.

## 7. Dependency workflow

1. Check the register for an existing decision.
2. Check the license against `approved_licenses.txt`.
3. Add a register row and pin the version in the same change.
4. If the decision is avoid, do not add it. Open an ADR to propose reversing the decision.

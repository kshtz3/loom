# Deployment and Operations

Owning milestone: M10

Stub. This page will describe deployment with Docker Compose, backup and restore, disaster recovery, observability and runbooks.

Back to the [index](INDEX.md).

## Kill switch

The console's Emergency stop button opens the kill switch dialog. It pauses or stops the whole platform, one project or one agent, and releases any active switch. The routes are `GET /api/system/kill-switch`, `POST /api/system/kill-switch/activate` and `POST /api/system/kill-switch/release`, and they need the admin role.

- Pause refuses new claims, runner spawns, dispatch and model calls. Work that is already running continues.
- Stop does the same and also cancels the in-scope runs, which returns their tasks to ready and frees their leases. A platform stop also revokes every login session, so operators sign in again before they release it.
- The state lives in the `kill_switch_state` table (Postgres, authoritative) and in the Valkey hash `loom:kill:state`. The hot-path check on claim, spawn and model call is one pipelined Valkey read. If Valkey is unreachable the check reads Postgres.
- Every activation and release writes an Audit_Log entry (`killswitch.activate`, `killswitch.release`) and a `killswitch.*` event.
- The legacy `emergency_stop` setting is gone. Migration `0006` turns an active legacy stop into an active platform stop.

### Valkey restart

The key `loom:coord:ready` marks a Valkey that was rebuilt from Postgres. When it is missing, dispatch and runner claims refuse until `killswitch.state.rebuild` has restored the kill state and every live lease. The scheduler job `coordination_rebuild` runs every 10 seconds and rebuilds as soon as it sees the marker missing, so the rebuild finishes well inside 60 seconds. The same job repairs any drift between the Valkey hash and Postgres.

### How the 2 second bound is measured

Measured_Latency runs from the moment the API receives the activation request to the moment the last effect is observed from outside. `loom-api/tests/test_killswitch.py::test_platform_stop_propagates_within_two_seconds_p95` does this 20 times against live Postgres and Valkey. Each run starts three running runs and one live session, sends `POST /api/system/kill-switch/activate` (platform, stop) over HTTP, then reads these effects:

1. `POST /api/runner/kill-poll` lists all three runs as runs to stop.
2. The Valkey hash holds `platform=stop` and the hot-path check refuses.
3. The session is revoked.

The test takes the 95th percentile of the 20 elapsed times and adds the runner's kill poll interval (`KILL_POLL_SECONDS`, 0.5 seconds in `scripts/automation/loom_runner.py`), because the runner stops its Cline process on the poll after the switch. The sum must stay under 2 seconds. Each activation response also carries `propagation_ms`, the server-side time from receipt to the last side effect, so operators can read the latency of any single activation. The test does not cover the time Windows needs to end the Cline process after the runner calls terminate.

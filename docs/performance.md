# Performance and reliability

The load suite lives in `tests/perf/`. It runs inside the `loom-api` container against the `loom_test` database and Valkey database 15, never against the live `loom` database.

## Thresholds

| Check | Threshold | Requirement |
|---|---|---|
| 10 concurrent agents across 5 projects, non-model endpoints | p95 latency under 500 ms | 42.1 |
| 50 concurrent SSE clients, 20 events each | p95 delivery delay under 2 seconds | 42.2 |
| Application restart | Projects and Missions written before the restart are all readable after it | 42.3 |
| Provider outage | Every provider down gives a retryable 503 (`no_route_available`) and the next call recovers | 42.4 |

The thresholds are constants in `tests/perf/load.py`.

## Run

```powershell
docker exec loom-api sh -c "rm -rf /tmp/repo-tests && mkdir -p /tmp/repo-tests"
docker cp tests/. loom-api:/tmp/repo-tests/
docker cp scripts/verification/run_repo_tests.sh loom-api:/tmp/run_repo_tests.sh
docker exec loom-api sh /tmp/run_repo_tests.sh perf
```

The provider-outage and fallback timing checks run in the gateway suite: `loom-gateway/tests/test_fallback_timing.py`.

## Limits of this suite

The API checks drive the ASGI app in process, so network and TLS time are not included. The restart check disposes the database engine and builds a new app. It does not restart the live container, because the image start runs `alembic upgrade head` and needs a verified backup first (see `docs/environment.md`).

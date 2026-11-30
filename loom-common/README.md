# loom-common

Purpose: the single home for code shared between components. Other components copy `src/` into their image at build time and import it as `loom_common`. It has no Dockerfile and runs no process.

## Layout

- `src/loom_common/` shared modules.
- `tests/` the loom-common suite.

## Run

Nothing to run. It is consumed by `loom-api` and other images (`COPY loom-common/src /app/src`).

## SSRF guard

`loom_common.ssrf.safe_fetch` is the only way gateway, API and agent code fetches a URL it did not hardcode. It resolves the host once, denies non-public, link-local and metadata addresses (in every IP encoding), connects to the validated address itself (no second DNS lookup, so no DNS rebinding), re-validates every redirect, and caps redirects, response size and total time.

Configured endpoints such as Ollama at `host.docker.internal:11434` are allowed with `policy_for_endpoints(...)`. A listed host may resolve to private or loopback addresses but never to link-local or metadata ones, and the exemption holds on a redirect hop only when the first host in the chain was listed too.

Policy denials raise `SsrfBlocked` (code `ssrf_blocked`), limit hits raise `FetchLimitExceeded`, and unreachable hosts raise `FetchFailed`, so operators can tell denial from a transient failure.

## Test

loom-common has no container. The suite runs inside the running `loom-api` container, whose image already holds `loom-common/src`. `scripts/verification/sonar_scan.py` copies `tests/` into that container and runs it with coverage. By hand:

```
docker cp loom-common/tests loom-api:/tmp/loom-common-tests
docker exec -w /app loom-api python -m pytest /tmp/loom-common-tests -q --rootdir /tmp/loom-common-tests
```

Rebuild the image first (`docker compose build loom-api`) so it holds the current `loom-common/src`.

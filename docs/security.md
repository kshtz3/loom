# Security

Owning milestone: M10

Stub. This page will describe the threat model, authentication, RBAC, secrets handling, SSRF defenses, sandbox isolation and the kill switch.

Back to the [index](INDEX.md).

## Gateway inbound authentication

Every `loom-gateway` route except `/health` requires `Authorization: Bearer <token>`. The token is either `LOOM_GATEWAY_TOKEN` (the service token loom-api uses) or an agent Session_Token signed with the same derived key as loom-api (`LOOM_SIGNING_KEY`, else the API token). The gateway checks signature, `purpose`, required claims and expiry. It does not check the revocation list, so a revoked token works at the gateway until it expires. With neither secret configured the gateway refuses every call. `tests/test_route_sweep.py` in `loom-gateway` and `test_security_hardening.py` in `loom-api` sweep every route.

## Trace context and metrics

`loom-api` and `loom-gateway` continue an incoming W3C `traceparent` (new span id, same trace id) or start one, echo it in the response, and count requests and latency. Scrape `GET /api/metrics` (admin) and `GET /metrics` (gateway service token) in Prometheus text format.

# ADR-009: loom-api reaches Docker through a least-privilege socket proxy

Status: Accepted

## Context

The container manager (task 7.5) must create, start, stop, inspect and remove containers through the Docker SDK. Mounting `/var/run/docker.sock` into `loom-api` would hand a compromised API process full control of the host engine, including every unrelated container (the legacy `cf-*` stack among them). Requirements 7.2 and 7.3 and decision D-09 forbid the socket inside any sandbox. The reference deployment is Docker Desktop on one host.

## Decision

Add one Compose service, `loom-docker-proxy`, built from the pinned image `tecnativa/docker-socket-proxy:v0.4.2` (digest recorded in `docker-compose.yml`). It is the only service that mounts the Docker socket. It enables the container, image, network, volume and exec endpoints plus start, stop, restart, pause and unpause, and denies auth, secrets, swarm, services, tasks, nodes, plugins, system, info, build, commit, configs, distribution and sessions. It sits on an internal network `loom_docker_api` that holds only the proxy, `loom-api` and `loom-api-scheduler`, publishes no host port, and has no route out. `loom-api` and the scheduler set `LOOM_DOCKER_HOST=tcp://loom-docker-proxy:2375`, and `containers.engine` refuses any `unix://` or `npipe://` endpoint so a misconfiguration cannot fall back to the raw socket.

The proxy filters by endpoint and method, not by object, so it cannot tell a Loom container from another one. The container manager therefore carries the object-level rule: it labels every container it creates with `loom.project` and `loom.task`, and refuses to inspect, change or remove any container that lacks both labels or belongs to another project. It never lists or touches `cf-*` or legacy containers. The manager also builds every create call itself (no privileged mode, no host path binds, no Docker socket mount, only the task worktree subdirectory of the `loom_workspaces` volume), so a caller cannot ask for more than the project policy allows.

Residual risk: an attacker who controls the `loom-api` process can still ask the proxy to create containers. The proxy narrows the blast radius from full Docker administration to the allowed endpoints and keeps the socket out of the largest, internet-facing service. Hardened deployments should add engine-side authorization, rootless Docker or a dedicated host for sandboxes.

## Alternatives

- Mount `/var/run/docker.sock` into `loom-api`. Rejected: full host control from the biggest attack surface.
- Write an original minimal proxy. Rejected for v1: more code to secure and maintain than a small, widely used HAProxy configuration. Revisit if object-level filtering is needed in the proxy itself.
- Docker TCP with TLS on the host. Rejected: needs host configuration outside Compose and still has no endpoint filtering.
- Rootless Docker or Sysbox. Rejected for v1: not available in the reference Docker Desktop deployment.

## License notes

`tecnativa/docker-socket-proxy` is Apache-2.0 and runs as a separate container, never imported. It is recorded in the dependency register. `docker-py` 7.1.0 is Apache-2.0 and is imported only inside `containers.engine`.

## Revisit trigger

Reopen when the deployment moves to an orchestrator or host with native engine authorization, when the proxy project is unmaintained for 12 months, or when Loom needs per-object filtering that the endpoint-level proxy cannot give.

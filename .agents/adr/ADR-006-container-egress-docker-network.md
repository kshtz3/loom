# ADR-006: Container egress enforced at the Docker network layer

Status: Accepted

## Context

Agent sandboxes run untrusted generated code and must reach only the gateway, the MCP server and listed package mirrors. Requirements call for default-deny egress and no Docker socket inside any sandbox. The reference deployment is a single Docker host.

## Decision

Attach sandboxes to an internal Docker network with no route to the outside. Only the gateway, MCP server and an allow-listed mirror proxy are attached to both that network and the outside. The mirror proxy is loom-egress-proxy, original stdlib code in loom-api/src/containers/egress_proxy.py run from the existing loom-api:local image (no third-party proxy image, no new dependency, project licence). It accepts only CONNECT and absolute http requests on ports 80 and 443, requires an HMAC-signed token (in the proxy credentials) that the container manager derives from the profile mirrors, and refuses hosts outside that list and any non-public resolved address. Containers with no mirrors get no proxy settings. Policy lives in Compose and in the container manager, which validates networks, ports and volumes against project policy before creating a container.

Docker network isolation is not kernel-level enforcement. Hardened deployments that need it should add a network policy layer suited to their orchestration platform, such as host firewall rules or an equivalent policy engine.

## Alternatives

- Host firewall rules managed by Loom. Rejected for v1: needs host privileges that Loom should not hold.
- A service mesh or per-pod policy. Rejected for v1: no orchestrator exists in the reference deployment.
- Open egress with logging only. Rejected: fails the default-deny requirement.

## License notes

Uses Docker Engine features and the `docker-py` client (Apache-2.0). No other dependency is added.

## Revisit trigger

Reopen when Loom is deployed on an orchestrator with native network policy, or when a sandbox escape or egress bypass is demonstrated against the internal network design.

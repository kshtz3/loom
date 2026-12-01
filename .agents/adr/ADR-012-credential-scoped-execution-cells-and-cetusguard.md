# ADR-012: Credential-Scoped Execution Cells and CetusGuard Socket Hardening

Status: Accepted (Supersedes ADR-009)

## Context

`ADR-009` selected `Tecnativa/docker-socket-proxy` to mediate Docker daemon access. In August 2026, `CVE-2026-78122` (`GHSA-gxmj-gjp2-h2mv`, CVSS 8.3 High) demonstrated that `Tecnativa/docker-socket-proxy <= 0.5.0` with `CONTAINERS=1` failed to block `GET /containers/{id}/archive`, `/export`, `/logs`, and `/top`, enabling arbitrary container filesystem downloads. Additionally, Loom requires strict per-API-key virtual environment segregation without exposing plaintext provider secrets inside untrusted agent containers.

## Decision

Standardize on **Credential-Scoped Execution Cells** paired with **CetusGuard** for Docker daemon proxying:
1. Each provider API key (or explicitly authorized pool) provisions an isolated `--internal` Docker bridge network, an independent Valkey RPM/TPM/cost quota ledger, and strict Project + Role ACLs.
2. Ephemeral hardened worker containers (`--cap-drop=ALL`, `--security-opt=no-new-privileges:true`, `--user 10001:10001`, `--read-only`, `--tmpfs /tmp:rw,noexec,nosuid,size=64m`, `seccomp=RuntimeDefault`, bounded PIDs/CPU/memory, and `gVisor (runsc)` where supported) execute with zero plaintext provider secrets inside.
3. Workers send short-lived placeholder tokens over their `--internal` bridge to `loom-gateway`, which executes a 7-step fail-closed Gatehouse proxy pipeline (out-of-band identity verification, request validation, host/path/method catalog check, vault secret swap, immutable pre-log audit failing closed on unreachable audit store, redirect-safe forwarding with response secret-echo screening, and post-call usage accounting).
4. Replace `Tecnativa/docker-socket-proxy <= 0.5.0` with **CetusGuard** (default-deny ABNF allowlists + mutual TLS) permitting only container lifecycle and internal-network operations while permanently blocking `/archive`, `/export`, privileged mounts, and host-network binds.

## Alternatives

- Mount `/var/run/docker.sock` directly into `loom-api`: rejected (immediate host root compromise).
- Keep unpatched `Tecnativa/docker-socket-proxy <= 0.5.0`: rejected due to `CVE-2026-78122`.
- Run one persistent container per API key with raw keys in `ENV`: rejected because prompt injection inside the container could read `/proc/self/environ` and exfiltrate keys.

## License notes

CetusGuard (Apache-2.0 / MIT compatible) and gVisor (`runsc`, Apache-2.0) are compatible with `.agents/approved_licenses.txt`.

## Revisit trigger

Revisit if Loom migrates container scheduling to a Kubernetes/Firecracker control plane that eliminates Docker socket proxying altogether.

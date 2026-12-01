---
name: loom-credential-cell-verify
description: Verifies Credential-Scoped Execution Cell isolation, zero-plaintext-key sandboxes, CetusGuard socket proxying, Gatehouse response echo screening, and two-project separation. Use during Phase 1 security validation and Phase 7 release acceptance. Do NOT use for general frontend unit testing.
license: MIT
metadata:
  owner: loom-security
  version: "1.0.0"
---

# Credential-Scoped Execution Cell Verification Protocol

## Objective
Prove empirically--via automated adversarial tests rather than code inspection--that every configured API key operates in an isolated virtual environment with zero cross-project or host escape paths.

## Step-by-Step Verification Suite
1. **Zero Plaintext Secret Inspection:** Spawn a test Task Attempt in Cell A (`cred_key_a`). Inside the container, dump `env`, `/proc/self/environ`, mounted volumes, and `/tmp`. Assert zero occurrences of real provider keys or vault master keys.
2. **Default-Deny Egress & Cross-Cell Isolation:** Attempt direct outbound TCP/HTTP connections from Cell A to public IPs (`1.1.1.1`, `8.8.8.8`), cloud metadata (`169.254.169.254`), and Cell B's internal container IP. Assert 100% connection failure on `--internal` bridge.
3. **Gateway Proxy & Echo-Screening Test:**
   - Send a valid placeholder request from Cell A targeting an approved provider -> assert `loom-gateway` injects `cred_key_a` and logs pre/post audit entries.
   - Send Cell A's placeholder to an unapproved host -> assert HTTP 403 block at catalog match.
   - Simulate an upstream response echoing `cred_key_a` in plaintext and base64 -> assert `loom-gateway` scrubs/blocks the response before it enters the container.
   - Simulate audit logger failure -> assert `loom-gateway` fails closed and refuses to dispatch the upstream call.
4. **Cross-Project Authorization Test:** Using Cell A's Session Token, attempt to invoke inference against Project B's pool or read Project B's worktree via `loom-mcp`. Assert HTTP 403 and immutable security audit log entry.
5. **Container & Socket Hardening Check:** Verify `CapEff == 0`, non-root UID `10001`, read-only rootfs, `noexec` on `/tmp`, and `CetusGuard` rejecting `GET /containers/{id}/archive` and `/export` (mitigating CVE-2026-78122).

## Exit Criteria
All five checks pass deterministically in CI and emit timestamped JSON evidence stored in `docs/evidence/credential-cell-verification.json`.

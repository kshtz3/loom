---
trigger: always_on
description: Mandatory Credential-Scoped Execution Cell isolation, zero-plaintext-secret sandboxes, CetusGuard daemon proxying, and OWASP ASI/AST10 controls.
---

# Security, Credential Cells & Execution Isolation Rules

1. **Zero-Credential Sandboxes:** Worker containers (`loom-agent`) MUST hold zero real AI provider API keys, cloud secrets, or Git push tokens in environment variables, mounted files, prompts, or MCP payloads. Workers send placeholder tokens exclusively to `loom-gateway`.
2. **Credential-Scoped Execution Cells:**
   - Every configured API key or explicitly authorized pool operates in its own segregated virtual network (`docker network create --internal`), with independent Valkey rate/token/cost quotas and strict Project + Role ACLs.
   - Cross-project key fallback is strictly forbidden unless explicitly opted in by the operator.
   - `loom-gateway` enforces a 7-step fail-closed proxy pipeline: out-of-band caller verification -> request validation -> catalog host/path/method match -> vault fetch & placeholder swap -> immutable pre-log audit (fail-closed on audit failure) -> forward without cross-host redirect creds + response echo screening -> post-log usage accounting.
3. **Hardened Ephemeral Containers:** Every Task Attempt runs in a fresh container with `--cap-drop=ALL`, `--security-opt=no-new-privileges:true`, `--user 10001:10001`, `--read-only`, `--tmpfs /tmp:rw,noexec,nosuid,size=64m`, `seccomp=RuntimeDefault`, explicit `--pids-limit`, `--memory`, and `--cpus`. Enable `gVisor (runsc)` runtime wherever the host kernel supports it.
4. **Docker Socket Hardening (CVE-2026-78122 Mitigation):** Never mount `/var/run/docker.sock` directly into application containers. Never deploy unpatched `Tecnativa/docker-socket-proxy <= 0.5.0` (CVE-2026-78122 exposes `/archive`, `/export`, `/logs`, `/top` when `CONTAINERS=1`). Use **CetusGuard** with default-deny ABNF allowlists and frontend/backend mTLS.
5. **CaMeL Prompt-Injection Privilege Separation:** Untrusted repository files, web pages, and external issues MUST be parsed by Quarantined read-only agents with zero write/exec/network tools, returning strict Pydantic schemas tagged with untrusted provenance. Untrusted data may never override system invariants or widen tool permissions.
6. **OWASP AST10 Skill Vetting:** Pin every procedural Skill by version and SHA-256 content hash. Reject skills that fetch mutable runtime instructions from external URLs (AST05). Log every skill activation in append-only audit trails.

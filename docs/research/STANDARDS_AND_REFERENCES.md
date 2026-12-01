# Loom Standards, Frameworks & Project References

Single reference index for all internal governance documents, architectural decision records, external security/protocol specifications, and empirical engineering benchmarks guiding Loom's autonomous SDLC platform.

## 1. Internal Project References

| Artifact | Purpose & Authority |
| --- | --- |
| [AGENTS.md](../../AGENTS.md) | Root AI coding agent entry point, tech stack, and verification gates |
| [.agents/INDEX.md](../../.agents/INDEX.md) | Master map of rules, workflows, skills, and governance docs |
| [.agents/RULES.md](../../.agents/RULES.md) | Non-negotiable coding, hygiene, and safety rules |
| [.agents/DEPENDENCY_REGISTER.md](../../.agents/DEPENDENCY_REGISTER.md) | Approved direct dependencies and license verification |
| [.agents/approved_licenses.txt](../../.agents/approved_licenses.txt) | Allowlisted OSS licenses enforced by `hygiene/check_licenses.py` |
| [.kiro/specs/loom-platform/requirements.md](../../.kiro/specs/loom-platform/requirements.md) | Granular numbered acceptance criteria (`R.C`) |
| [.kiro/specs/loom-platform/design.md](../../.kiro/specs/loom-platform/design.md) | System architecture, properties (`1..17`), and component boundaries |
| [.kiro/specs/loom-platform/tasks.md](../../.kiro/specs/loom-platform/tasks.md) | Single authoritative task board and wave dependency graph |
| [docs/INDEX.md](../INDEX.md) | Milestone-owned documentation index |
| [docs/TRACEABILITY.md](../TRACEABILITY.md) | Auto-generated requirement-to-task matrix (`scripts/gen_traceability.py`) |
| [LOOM_AUTONOMOUS_SDLC_BLUEPRINT.md](LOOM_AUTONOMOUS_SDLC_BLUEPRINT.md) | Full-SDLC architectural blueprint, 13-role fleet, and Antigravity execution pack |

### Key Architectural Decision Records (ADRs)
- [ADR-001](../../.agents/adr/ADR-001-modular-monolith.md): Modular monolith service boundaries (`loom-api`, `loom-gateway`, `loom-mcp`, `loom-agent`, `loom-common`)
- [ADR-003](../../.agents/adr/ADR-003-valkey-coordination.md): Valkey (`valkey-py`) for distributed leases, rate limits, and kill-switch fan-out
- [ADR-004](../../.agents/adr/ADR-004-postgres-checkpointing.md): PostgreSQL durable checkpointing and transactional outbox
- [ADR-006](../../.agents/adr/ADR-006-container-egress-docker-network.md): Default-deny container egress via `--internal` Docker bridges
- [ADR-007](../../.agents/adr/ADR-007-own-gateway-adapters.md): Independent provider adapters inside `loom-gateway`
- [ADR-008](../../.agents/adr/ADR-008-open-agent-skills-format.md): Open Agent Skills (`SKILL.md`) format
- [ADR-010](../../.agents/adr/ADR-010-frontend-stack-consolidation.md): React + TypeScript + Vite + `openapi-typescript` + `fetch()`-based authenticated SSE (supersedes `ADR-005`)
- [ADR-011](../../.agents/adr/ADR-011-zero-external-ide-mcp-only.md): Permanent retirement of external IDE integrations and `M12`; MCP-only external access
- [ADR-012](../../.agents/adr/ADR-012-credential-scoped-execution-cells-and-cetusguard.md): Credential-Scoped Execution Cells + `CetusGuard` mTLS socket proxy (supersedes `ADR-009`, mitigates `CVE-2026-78122`)

## 2. External Engineering & Security Standards

### Google Antigravity Conventions
- **Rule Scanning & Triggers**: Flat `.agents/rules/*.md` files with YAML frontmatter and snake_case triggers (`always_on`, `glob`, `model_decision`), each under 24,000 bytes and within the 20,000-token `always_on` budget.
- **Open Agent Skills (`agentskills.io`)**: `.agents/skills/<name>/SKILL.md` replaces deprecated `.agents/workflows/` (retired Oct 2026). Metadata (`~100` tokens) loads at startup; bodies (`<500` lines / `<5,000` tokens) load on demand.
- **Subagents & Orchestration**: `.agents/agents/*.md` (`subagent: true`), `/teamwork` 4-gate anti-mocking verification (`Critic`, `Challenger`, `Auditor`, `Success Auditor`), `/swarm` parallel worktree execution, `/boost` adversarial debugging, and deterministic `PreToolUse` hooks in `.agents/hooks.json`.

### Model Context Protocol (MCP 2025-11-25 / 2026-07-28)
- **Transport**: Streamable HTTP only (reject legacy HTTP+SSE); strict `Origin` validation returning `HTTP 403` on invalid origins.
- **Authorization**: Layer 1 (client-to-MCP scoped Bearer API keys / OAuth 2.1 CIMD + PKCE `S256`) strictly separated from Layer 2 (internal/upstream credentials). No token passthrough; RFC 8707 `resource`/`aud` binding; no tokens in URL query strings; SSRF blocklist for RFC 1918 and `169.254.169.254`; SHA-256 tool schema/description pinning.

### AI Agent Security & Supply Chain
- **OWASP Top 10 for Agentic Applications (ASI01-ASI10, 2026)**: Mitigations for goal hijack, tool misuse, NHI privilege abuse, supply chain poisoning, sandbox RCE, memory poisoning, spoofed inter-agent messages, cascading failures, trust exploitation, and rogue agents.
- **OWASP Agentic Skills Top 10 (AST01-AST10, v1.0-2026)**: Publisher signing, SHA-256 content pinning, blocking AST05 runtime remote instruction fetches, and sandboxed execution.
- **CaMeL Dual-LLM Privilege Separation (`arXiv:2503.18813`)**: Privileged planner separated from Quarantined tool-less content parser emitting strict Pydantic schemas tagged with untrusted provenance.

### Container, Socket & Credential Proxy Standards
- **CetusGuard**: Zero-dependency Go Docker socket proxy with default-deny ABNF allowlists and mTLS, replacing `Tecnativa/docker-socket-proxy <= 0.5.0` (`CVE-2026-78122` / `GHSA-gxmj-gjp2-h2mv`, CVSS 8.3 High).
- **TRM Labs Gatehouse Pattern**: 7-step fail-closed out-of-sandbox credential proxy with placeholder token swap, redirect stripping, response secret-echo screening, and immutable pre/post audit logging.
- **Worker Hardening**: `--cap-drop=ALL`, `--security-opt=no-new-privileges:true`, `--user 10001:10001`, `--read-only`, `--tmpfs /tmp:rw,noexec,nosuid,size=64m`, `seccomp=RuntimeDefault`, and `gVisor (runsc)` where supported.

### Reliability, Observability & Multi-Agent Empirical Baselines
- **UC Berkeley MAST Study (Cemri et al., 2025)**: Bounding concurrent write workers (`2-5` per wave), capping task trajectories at `20` steps, and pairing workers with single-retry independent verification gates.
- **OpenTelemetry GenAI Semantic Conventions**: Standardized spans (`plan`, `invoke_workflow`, `invoke_agent`, `execute_tool`, `chat {gen_ai.request.model}`) and token/cost/latency metrics.
- **PostgreSQL + Valkey Durability**: 3-table checkpointing + transactional outbox (`mission_runs`, `mission_events`, `execution_outbox`) claimed via `SELECT ... FOR UPDATE SKIP LOCKED`, plus `valkey-py` Lua-atomic locks (`fakeredis` with `server_type="valkey"` in unit tests) and single-writer linear `alembic heads == 1`.

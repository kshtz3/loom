# Loom Autonomous Software Company: Full-SDLC Architectural Blueprint and Google Antigravity Execution Pack

**Immediate security action required:** Revoke and rotate the API token you pasted in your prompt right now, treat it as permanently compromised, and inspect your Railway and Loom audit logs for unauthorized calls. Never place replacement credentials inside prompts, configuration templates, Git history, or container environment variables; supply them strictly through a runtime secret manager and out-of-sandbox credential proxy.

Because this interface outputs text rather than downloadable binary attachments, Section 7 provides the complete, schema-validated Google Antigravity configuration suite together with a single self-contained Python bundler (`build_loom_antigravity_zip.py`) that builds `loom-antigravity-pack.zip` (23 files) deterministically on your workstation in one command. Automated external inspection also confirmed that `loom-console-production.up.railway.app` was inaccessible from external probes and that no uploaded `.agents` repository archive was mounted in this environment. This blueprint therefore builds on the architectural inventory captured in your specification review--upgraded to late-2026 Google Antigravity, Model Context Protocol (MCP), OWASP Agentic Security, and container-hardening standards--while mandating a strict read-only Phase 0 audit of your real repository and live deployment before Antigravity modifies any application code.

To fix the structural blind spots in ChatGPT's earlier proposal and turn Loom into a cohesive autonomous software engineering company rather than a fragmented frontend/backend coding dashboard, this plan enforces five foundational upgrades:

1. **Full-Company 13-Role SDLC Fleet Bounded by Reliability Controls:** Expands Loom's runtime Agent Registry beyond frontend and backend coders into a 13-role engineering organization spanning 7 departments--from Product/Architecture and Single-Writer Database Migration Ownership to AppSec, DevOps/SRE, Release Integration, and four independent anti-mocking Verification Gates--while bounding active write concurrency and step counts against empirically documented multi-agent failure modes.
2. **Complete Removal of External IDE Integrations in Favor of Key-Scoped MCP:** Permanently deletes VS Code/Cursor/JetBrains/ACP plugins, Language Server Protocol (LSP), Debug Adapter Protocol (DAP), ghost-diff editors, and the legacy M12 IDE roadmap. All external communication flows exclusively through Loom's Streamable HTTP `loom-mcp` server authenticated via project- and tool-scoped Layer 1 API keys under strict 2026 MCP audience-binding and zero-passthrough rules.
3. **Credential-Scoped Execution Cells for Per-Key Virtual Segregation:** Reconciles your mandate that every API key operate in its own segregated Docker environment with zero-secret sandbox hardening. Each API key owns an isolated `--internal` Docker bridge, independent Valkey quota ledger, and ACL policy, while ephemeral hardened per-attempt containers execute with zero plaintext secrets inside, calling external providers exclusively through an out-of-sandbox `loom-gateway` credential proxy and a `CetusGuard` hardened Docker socket broker.
4. **Five-Tier Rulebook and Open Agent Skill Compiler:** Separates concise engineering rulebooks from procedural `SKILL.md` packages under the Open Agent Skills specification, explicitly excludes Loom Console's visual branding from target-project agent contexts, pins third-party skills by cryptographic hash, and enforces downward-only subagent privilege attenuation.
5. **Native Late-2026 Google Antigravity Bundle and Four-Surface Console UX:** Packages Loom's builder governance, 7 custom Antigravity subagents, 3 `SKILL.md` packages (replacing deprecated `.agents/workflows/`), and deterministic `PreToolUse` blocking hooks to exact Antigravity specifications, while consolidating Loom's UI from twenty scattered tools into four calm, real-data-only command surfaces.

## 1. Critical Audit of ChatGPT's Proposal and Hidden Architectural Shortcomings

ChatGPT correctly advised preserving Loom's modular service topology (`loom-api`, `loom-gateway`, `loom-mcp`, `loom-agent`, `loom-common`, PostgreSQL, Valkey, Docker) and surfaced the specification contradiction between ADR-005 and Task 9.1. Executing ChatGPT's master prompt unmodified, however, would embed nine serious architectural, security, and platform-compatibility defects into Loom.

| Architectural Area | ChatGPT Proposal Baseline | Identified Shortcoming / Production Risk | Upgraded Loom Standard in This Blueprint |
| --- | --- | --- | --- |
| **External IDE Scope** | Retained M12 "Deep IDE Intelligence" (LSP, inline AI ghost diffs, DAP) and full browser IDE workbench | Violates your mandate to remove external IDE integrations; dilutes engineering capacity into rebuilding VS Code instead of autonomous delivery | **Zero external IDE integrations.** Retire M12 permanently; restrict Loom Console code views to Diff/Artifact/Log inspection; external communication strictly via API-keyed `loom-mcp` |
| **Agent Org Structure** | Focused conceptually on Backend, Frontend, DB, QA, and PM without phase gates or concurrency caps | Omits full-company SDLC roles (AppSec, SRE, Release Merge Queue, Independent Anti-Mocking Auditors) and ignores multi-agent coordination failure rates | **13-Role Virtual Engineering Company** across 7 departments, capped at 2-5 concurrent write workers per wave with mandatory 4-gate independent verification |
| **Per-API-Key Virtual Isolation** | Rejected per-key virtual segregation in favor of one flat gateway pool + generic per-attempt container | Misses your requirement for per-key segregated virtual environments and omits host-side network segmentation and response secret-echo screening | **Credential-Scoped Execution Cells:** dedicated `--internal` Docker bridge and Valkey quota bucket per key/pool + ephemeral zero-secret worker + Gatehouse-style `loom-gateway` |
| **Docker Daemon Access** | Generic directive to keep Docker isolation without daemon socket controls | Direct `/var/run/docker.sock` mounts enable immediate root escape; `Tecnativa/docker-socket-proxy <= 0.5.0` carries **CVE-2026-78122** (CVSS 8.3 High) exposing container filesystems | **CetusGuard** zero-dependency memory-safe socket proxy with default-deny ABNF allowlists and mTLS, paired with `gVisor (runsc)` kernel isolation where supported |
| **Prompt Injection & Skill Vetting** | Single-bullet requirement ("Prompt injection resistance") without architectural privilege separation | Prompt-only instructions fail against indirect injection in untrusted repos/issues; third-party skills face OWASP AST01-AST10 supply-chain poisoning | **CaMeL-inspired Dual-LLM separation** (Privileged Planner vs. Quarantined tool-less Explorer with provenance tags) + SHA-256 hash-pinned, AST10-vetted skills |
| **Parallel Worktrees & DB Migrations** | Directed "use worktrees" and "keep migrations sequential" without conflict prevention | Parallel agents creating Alembic migrations from the same `down_revision` merge cleanly in Git yet break `alembic upgrade head` with split heads | **Single-Writer Schema Lock** (`db-migration-owner` exclusive ownership) + serialized **Rebase-and-Verify Merge Queue** asserting `alembic heads` equals 1 |
| **MCP Auth & Transport** | Generic "authenticated MCP tools" without protocol-level auth boundaries | Vulnerable to token passthrough, confused-deputy attacks, tool-description poisoning, and unsupported legacy HTTP+SSE transports | **2026 Streamable HTTP MCP** separating Layer 1 (scoped API keys / OAuth 2.1 CIMD) from Layer 2 (upstream secrets), RFC 8707 audience binding, 403 bad-Origin rejection, hashed tool pinning |
| **Real-Time Console Streaming** | Generic "event stream" updates for dashboard live state | Native browser `EventSource` cannot send `Authorization: Bearer` headers; putting API tokens in URL query strings violates MCP/OAuth security rules | **`fetch()`-based authenticated SSE** with `Authorization: Bearer` headers and `Last-Event-ID` cursor replay backed by PostgreSQL Transactional Outbox + Valkey Streams |
| **Antigravity Packaging** | Generic monolithic prompt targeting "Cline, Kiro, or another agent" | Ignores Antigravity's migration off legacy `.agents/workflows/`, flat `.agents/rules/` scanning, silent discard of camelCase triggers, 24 KB / 20k-token caps, and deterministic `hooks.json` | **Native Google Antigravity Bundle** using snake_case triggers, `AGENTS.md` + modular rules safely inside the 20k-token cap, `.agents/agents/*.md`, `SKILL.md` bundles, and blocking `PreToolUse` hooks |

   
### Empirical Evidence Behind Bounded Full-Company Agent Fleets

Operating Loom as a whole software company requires scaling *role specialization*, not unleashing uncoordinated swarms. In UC Berkeley's Multi-Agent System Failure Taxonomy (MAST) study of 151 execution traces across multi-agent LLM frameworks (Cemri et al., 2025), researchers found that multi-agent failures cluster overwhelmingly in organizational and coordination mechanics rather than raw base-model intelligence. Across published summaries of the MAST dataset, system design and specification failures represent roughly **41.8% to 44.2%** of failures, inter-agent misalignment accounts for **32.35% to 36.9%**, and inadequate task verification or premature termination accounts for **21.3% to 23.5%** (with minor variance reflecting dataset revision rounding and category aggregation). A secondary multi-agent engineering review (`easital.com`) further cites scaling studies reporting that independent agents without a central check amplified errors **17.2×**, compared with **4.4×** under centralized coordination, while tasks where a single agent already exceeds 45% accuracy often see negative returns from extra uncoordinated agents. Anthropic's June 2025 production engineering report on its own multi-agent research system adds crucial cost calibration: single agents consume roughly **4×** more tokens than standard chat and multi-agent systems roughly **15×** more, with token spend alone explaining **80%** of performance variance on the BrowseComp benchmark--yet Anthropic explicitly cautions that most software coding tasks contain fewer cleanly parallelizable subtasks than open-ended research.

Look closely at the top failure modes in the MAST breakdown: **step repetition (15.7%)**, **reasoning-action mismatch (13.2%)**, **unawareness of termination conditions (12.4%)**, and **disobeying task specifications (11.8%)** drive over half of recorded failures. UC Berkeley's intervention experiments confirmed that tightening role specifications alone lifted ChatDev completion rates by **+9.4%** on GPT-4o, yet prompt tuning alone never eliminated structural breakdown. For Loom, the architectural lesson is clear: you do not need an artificial cap on the *catalog* of SDLC roles or subagent specialties, provided the orchestrator enforces structured delegation briefs, hard external turn/spend stop limits, exclusive file ownership, bounded parallel write waves (**2-5 simultaneous writers**), and independent verification gates. Notice also how the bottom panel keeps Loom's five `always_on` Antigravity governance files within a **7,500-token ceiling** (37.5% of Antigravity's 20,000-token global + always-on cap)--the starter bundle in Section 7 is even leaner so you can expand project conventions safely without risking silent rule demotion.

## 2. Full-Company Autonomous SDLC Fleet and Five-Tier Rulebook Compiler

ChatGPT limited its engineering model mostly to Frontend, Backend, Database, QA, and a single PM. To operate as a complete software company across every SDLC stage without triggering swarm chaos, Loom's runtime **Agent Registry** should standardize **13 first-class SDLC roles across 7 departments**. Any parent agent may spawn task-scoped subagents up to a strict recursion ceiling--matching Google Antigravity's hard limit of **10 nesting levels**, while enforcing a practical Loom default of **3 levels** (Global Orchestrator -> Project Orchestrator -> Specialist Worker -> Focused Sub-Task Helper) to bound latency and context drift.

### The 13-Role Virtual Engineering Company Matrix (Loom Runtime Registry)

| Department | Runtime Agent Role | Primary SDLC Phase(s) | Write / Side-Effect Scope | Recommended Model Tier | Mandatory Role Rulebooks |
| --- | --- | --- | --- | --- | --- |
| **1. Executive & Delivery** | **Global Orchestrator (Sentinel)** | Portfolio Intake, Policy Enforcement, Resource Allocation | Orchestration DB, Budget Locks, Kill Switch (no repo code writes) | Frontier Reasoning (`pro` / Opus / Carbon) | Core Platform Policy, FinOps & Quota Policy, Safety Approval Matrix |
| **1. Executive & Delivery** | **Project Orchestrator (EM/PM)** | Mission Scoping, DAG Planning, Delegation, Milestone Handoff | Mission Plan, Task Graph, Subagent Dispatch (rotates cleanly each milestone) | Frontier Reasoning | SDLC Lifecycle Standards, Delegation Brief Contract, Worktree Partitioning |
| **2. Architecture & Research** | **Systems Architect** | Technical Design, ADR Authoring, Interface Contracts, API Schema | `docs/adr/**`, OpenAPI/JSON Schema contracts (read-only on app code) | Frontier Reasoning | Architectural Decision Standards, API Design & Versioning, Modular Monolith Rules |
| **2. Architecture & Research** | **Explorer / Codebase Researcher** | Repo Discovery, Call-Chain Tracing, Official Docs Research | **Strictly Read-Only** (CaMeL Quarantined parser mode on untrusted docs) | Fast Search (`flash` / Hydrogen) | Evidence-First Research Standards, Untrusted Input Quarantine Rules |
| **3. Core Engineering** | **Database & Migration Owner** | Schema Design, SQLAlchemy Models, Linear Alembic Migrations | **Single-Writer Exclusive Lock** on `models/**` and `alembic/versions/**` | Frontier Reasoning | Database Engineering Standards, Zero-Downtime & Linear Migration Safety |
| **3. Core Engineering** | **Backend Engineer** | FastAPI Services, Domain Logic, Gateway, MCP Tools, Workers | Assigned service worktree paths only (strictly disjoint from other writers) | Frontier / Mid-Tier Coding | Backend Python/FastAPI Standards, Typed Pydantic Contracts, TDD Principles |
| **3. Core Engineering** | **Frontend & UX Engineer** | Console UI, State Management, Authenticated SSE, Accessibility | `loom-console/**` worktree paths only | Frontier / Mid-Tier Coding | Frontend TypeScript/Accessibility Standards, Real-Data-Only Policy |
| **4. Infrastructure & Ops** | **DevOps / Container SRE** | Dockerfiles, `CetusGuard` Policies, CI Pipelines, OTel, Backups | `infra/**`, `Dockerfile*`, `.github/**`, observability configs | Frontier / Mid-Tier Coding | Container Hardening Standards, Default-Deny Egress, Observability OTel Rules |
| **5. Quality & Security** | **QA / Test Automation Engineer** | Unit, Property-Based, Integration, Multi-Tenant Isolation Tests | `tests/**` worktree paths only | Mid-Tier / Fast Coding | Testing & TDD Standards, Anti-Mocking Integrity Standards |
| **5. Quality & Security** | **AppSec / Red-Team Reviewer** | Threat Modeling, OWASP ASI/AST10 Audits, SSRF/Auth Penetration | Read-only repo + isolated adversarial test harness | Frontier Reasoning | Security Engineering Standards, OWASP Agentic & MCP Security Checklists |
| **6. Independent Verification** | **Critic & Challenger** | Independent Diff Review, Edge-Case Stress Tests, Spec Audit | Read-only on target branch + temporary adversarial test runner | Cross-Family Frontier Model | Code Review Standards, Adversarial Testing & Defect Verification |
| **6. Independent Verification** | **Integrity & Success Auditor** | Command-Output Verification, Anti-Mocking Gate, Milestone Sign-Off | Read-only audit + Evidence Vault write | Frontier Reasoning | Definition of Done, Anti-Mocking Verification Protocol, Sonar Quality Gates |
| **7. Release & Knowledge** | **Git Integrator & Tech Writer** | Serialized Rebase-and-Verify Merge Queue, Changelogs, Traceability | Merge Queue branch integration, `docs/**` (human approval for release tags) | Mid-Tier Coding | Git & Release Safety, Alembic Linear Head Gate, Technical Documentation Rules |

   
### The Five-Tier Rulebook and Open Agent Skill Assignment Compiler

Your requirement that Loom's orchestrator compile and assign **engineering rulebooks and procedural skills**--strictly excluding Loom's own visual branding--directly counters a primary failure mode of parallel coding swarms: spawned agents lack inherited conversation history and routinely invent conflicting ORMs, auth libraries, and coding conventions unless explicit constraints are injected.

Loom separates **Rulebooks (ambient constraints and engineering invariants)** from **Skills (repeatable multi-step procedures)** and compiles a versioned, hash-pinned assignment bundle before every Task Attempt in five immutable precedence layers:

1. **Non-Overridable Platform Invariants:** Immutable safety boundaries enforced outside the model--zero plaintext secrets inside sandboxes, absolute prohibition against deleting or weakening tests to pass a gate, strict project isolation, and human approval for destructive actions.
2. **Target-Project Engineering Conventions:** Scoped strictly to the target software repository (tech stack versions, directory boundaries, banned packages, formatting/lint rules), structurally quarantined from Loom Console's own visual styling or branding.
3. **Role-Specific Rulebooks:** Concise, versioned engineering standards attached automatically by role (for example, Linear Migration Safety for the DB Owner, Pydantic/RBAC rules for Backend, WCAG contrast and keyboard rules for Frontend).
4. **Task-Specific Four-Part Delegation Brief:** Following Anthropic's production multi-agent delegation findings, every dispatched agent receives (a) an unambiguous **Objective**, (b) a required **Output Format / Artifact Schema**, (c) **Guidance on Permitted Tools and Authoritative Sources**, and (d) **Explicit File Ownership & Stop Conditions** (exact files to edit, exact files off-limits, turn cap).
5. **Progressive Open Agent Skills (`SKILL.md`):** Reusable procedural bundles adhering strictly to the `agentskills.io` specification--YAML frontmatter with required `name` (1-64 lowercase alphanumeric/hyphen characters matching parent folder) and `description` (1-1,024 characters including explicit negative `"Do NOT use for..."` boundaries), optional `license`, `compatibility` (≤500 characters), `metadata`, and experimental `allowed-tools`; Markdown body kept under 500 lines and 5,000 tokens with supporting `scripts/`, `references/`, and `assets/` kept one level deep. Startup prompts load only ~100 tokens of metadata per eligible skill; full instructions and scripts load on demand.

**Downward-Only Subagent Attenuation & OWASP AST10 Skill Vetting:** Whenever an agent spawns a subagent, the Assignment Compiler hashes the compiled bundle (`policy_hash`) and mathematically intersects every boundary so the child's MCP tool allowlist, writable file globs, Credential Cell access, turn budget, and dollar ceiling remain a strict subset of the parent's ($P_{\text{child}} \subseteq P_{\text{parent}}$). Because agent skills represent an active supply-chain attack surface--documented by the **OWASP Agentic Skills Top 10 (AST01-AST10, v1.0-2026)** and an Adversa AI / OWASP case study citing the ClawHavoc campaign (1,184 malicious skills across 12 publisher accounts) alongside static scanner bypasses reported by Adversa AI and Trail of Bits--Loom's Skill Registry must enforce cryptographic publisher signing, immutable version and SHA-256 content pinning, content inlining (blocking AST05 runtime fetches of mutable remote URLs), multi-tool static plus semantic vetting, and full sandbox execution.

### Why Independent Verification Gates and Credential-Scoped Cells Define Execution Economics

Two quantitative engineering constraints govern Loom's runtime architecture: **compounding step reliability** across autonomous SDLC chains and **container memory economics** across multi-key virtual environments. As modeled in Google Cloud's November 2026 durable agentic systems guide, an unchecked chain of $N$ sequential steps with independent per-step accuracy $p$ succeeds with probability $P_{\text{raw}} = p^N$. Pairing each worker step with an independent verification gate (deterministic test suite, compiler, or cross-family reviewer) that catches and repairs errors on **one targeted retry** with accuracy $q$ lifts effective step success to:

$$
P_{\text{step, eff}} = p + (1 - p)q \quad \Longrightarrow \quad P_{\text{chain}} = \left[p + (1 - p)q\right]^N
$$

Under this independent-step model (which serves as an architectural sizing bound rather than a guaranteed production SLA), a 95%-accurate worker ($p = 0.95$) degrades to **35.85%** across 20 steps unchecked, whereas adding an independent single-retry verifier ($q = 0.95$) lifts 20-step chain success to **95.12%** and 50-step success to **88.24%**. Because each trajectory step adds roughly 1% context bloat and windows degrade near 50 steps, Google Cloud recommends capping individual task trajectories at **20 steps** and decomposing complex epics recursively. Simultaneously, modeling memory footprint across 10 configured API keys running 4 concurrent Task Attempts (assuming 512 MB hardened worker containers matching published sandbox baselines, 128 MB for `loom-gateway`, 24 MB for `CetusGuard`, and ~2 MB per Linux bridge) shows why **Credential-Scoped Execution Cells** outperform naive persistent 1-container-per-key deployments: cells consume **172 MB** idle and **2,220 MB** active with zero plaintext keys in containers, versus **5,120 MB** baseline idle RAM with plaintext keys exposed inside containers.

Two practical design rules follow directly from those curves. First, a **single targeted retry** captures nearly all achievable reliability uplift (moving 20-step modeled success from 35.85% to 95.12%) while shutting down infinite token-burning retry loops; reserve a second retry (modeled at 99.75% under independent fix probability) exclusively for low-cost deterministic compiler or linter fixes, escalating any semantic failure immediately after retry 1. Second, for milestone closure, adopt Antigravity `/teamwork`'s **four independent anti-mocking gates**--**Critic** (design/correctness), **Challenger** (adversarial stress and edge-case tests), **Auditor** (verifies actual command stdout against the Integrity Mode to block mocked or skipped passes), and **Success Auditor** (end-to-end milestone acceptance).

## 3. Credential-Scoped Execution Cells, Hardened Docker Sandboxing, and Zero-IDE MCP Architecture

You required every provided API key to run in its own **virtual segregated environment (like Docker)** while completely stripping out external IDE integrations in favor of an API-keyed MCP server. Running one persistent Docker container per API key with the raw secret mounted in `ENV` would defeat security: any prompt injection inside that container could dump `env` or `/proc/self/environ` and steal the live provider key immediately. The **Credential-Scoped Execution Cell** topology delivers true per-key virtual environment segregation *and* zero-secret sandboxes by combining TRM Labs' **Gatehouse** credential-proxy architecture, per-key `--internal` Docker bridges, hardened ephemeral worker containers, and `CetusGuard` daemon proxying.

### Four Hard Enforcement Layers Inside Every Credential-Scoped Execution Cell

1. **Per-Key Virtual Network & Quota Cell:** Registering a provider API key provisions an isolated Docker network created with `--internal` (eliminating any route to the public internet or host LAN), an independent Valkey RPM/TPM/dollar accounting ledger, and strict Project + Role ACL bindings. Cross-project sharing or silent global fallback is disabled unless explicitly authorized by an operator.
2. **Ephemeral Hardened Worker Sandbox:** Each Task Attempt runs in a fresh container attached solely to its assigned Credential Cell's `--internal` network and one project-scoped Git worktree. Launch flags enforce `--cap-drop=ALL`, `--security-opt=no-new-privileges:true`, `--user 10001:10001`, `--read-only`, `--tmpfs /tmp:rw,noexec,nosuid,size=64m`, `seccomp=RuntimeDefault`, and explicit `--pids-limit`, `--memory`, and `--cpus` ceilings. On Linux execution nodes supporting alternative runtimes, execute untrusted agent code under **`gVisor (runsc)`** or **Kata Containers** to insert a user-space kernel or microVM boundary against host kernel escapes.
3. **Out-of-Sandbox Credential Proxy (`loom-gateway`):** Inside the container, zero live provider keys exist in environment variables, mounted files, or prompts. The worker sends requests carrying only a short-lived placeholder token over its `--internal` network to `loom-gateway`. Mirroring TRM Labs' seven-step fail-closed Gatehouse pipeline, `loom-gateway` verifies caller identity out-of-band (container network origin plus signed Session Token), validates request structure and ACLs, checks Cell headroom and matches the reviewed outbound host/path/method catalog, fetches the encrypted secret from the vault and swaps the placeholder on egress, writes an **immutable pre-log audit entry** (failing closed if the audit store is unreachable), forwards the call without carrying creden
</SYSTEM_MESSAGE>tials across HTTP redirects while **screening the response body** for plaintext or encoded key echoes, and records post-call usage before returning the sanitized response.
4. **CetusGuard Hardened Docker Socket Broker (CVE-2026-78122 Mitigation):** Never mount `/var/run/docker.sock` directly into `loom-api` or `loom-agent`. Critically, **do not deploy unpatched `Tecnativa/docker-socket-proxy` (<= 0.5.0)**: in August 2026, **CVE-2026-78122** (GHSA-gxmj-gjp2-h2mv, CWE-1220, CVSS 8.3 High in DevGuard and CVEFeed advisories) revealed that setting `CONTAINERS=1` failed to block `GET /containers/{id}/archive`, `/export`, `/logs`, and `/top`, enabling arbitrary file reads and full container filesystem downloads (PR #183 was subsequently opened to introduce explicit HAProxy deny rules). Instead, standardize Loom on **CetusGuard**--a zero-dependency, memory-safe Go proxy enforcing default-deny ABNF regex allowlists and mutual frontend/backend TLS (`-frontend-tls-cacert`, `-backend-tls-cert`)--strictly allowing container create/start/wait/kill/remove and internal-network lifecycle endpoints while permanently denying `/archive`, `/export`, privileged mounts, and host-network binds.

### Zero External IDE Integrations and 2026 `loom-mcp` Security Architecture

Every external IDE integration--VS Code, Cursor, JetBrains, Eclipse, Windsurf, ACP adapters, LSP servers, DAP debuggers, inline ghost-diff handlers, and the entire legacy M12 milestone--is permanently deleted from Loom's codebase and roadmap. All external callers (Google Antigravity CLI, CI runners, ChatOps bots, or external agent frameworks) connect solely through **`loom-mcp`** over the **Streamable HTTP** transport; legacy HTTP+SSE transports and `httpUrl` configs are rejected.

To comply with the **2025-11-25 and 2026-07-28 MCP Authorization & Security Specifications**, `loom-mcp` enforces a strict two-layer boundary. At **Layer 1 (Client-to-MCP)**, machine-to-machine clients authenticate via scoped per-client API keys (`Authorization: Bearer <key>`, hashed at rest, pinned to specific `project_ids`, tool allowlists, rate ceilings, and expirations), optionally supplemented by OAuth 2.1 with **Client ID Metadata Documents (CIMD)** and mandatory PKCE `S256` (Dynamic Client Registration was deprecated in the July 2026 revision). Unauthenticated calls return **HTTP 401 Unauthorized** with `WWW-Authenticate` `resource_metadata` headers, tokens in URL query parameters are unconditionally rejected, and invalid `Origin` headers receive **HTTP 403 Forbidden**. At **Layer 2 (MCP-to-Upstream)**, `loom-mcp` validates that every token's RFC 8707 `resource` / `aud` claim matches its canonical URI and **never forwards** a caller's token downstream--eliminating token passthrough and confused-deputy attacks. Outbound metadata fetches block RFC 1918 and cloud metadata (`169.254.169.254`) SSRF ranges; session handles use non-deterministic CSPRNG tokens stored in PostgreSQL/Valkey and bound to caller identity for horizontal scaling; and every tool's JSON Schema and sanitized description is SHA-256 hashed and version-pinned to block tool-poisoning rug pulls.

### Defense-in-Depth Against Prompt Injection: CaMeL Privilege Separation and OWASP ASI01-ASI10

System-prompt warnings alone cannot stop indirect prompt injection hidden inside untrusted repositories, issue trackers, or tool outputs. Loom therefore adopts architectural privilege separation modeled on Google DeepMind and ETH Zurich's **CaMeL** paper (*Defeating Prompt Injections by Design*, `arXiv:2503.18813`), which splits planning (Privileged LLM viewing only trusted operator objectives) from untrusted content parsing (Quarantined LLM stripped of all tool-calling authority, emitting strict structured schemas) under a deterministic capability/provenance policy layer. On the AgentDojo benchmark, CaMeL's authors reported **0 successful attacks across 949 attacks** using Claude 3.5 Sonnet (compared with 8 for the next-best defense, Tool Filter) and **77.3% task completion** using o3 High (versus 84.5% with native tool calling), while candidly noting that prompt injection is not completely solved--text-to-text manipulation and side channels remain outside its guarantees. Applying these design boundaries alongside the **OWASP Top 10 for Agentic Applications (2026)** anchors Loom's runtime threat model:

| OWASP Agentic Top 10 (2026) Risk | Concrete Threat Inside Loom | Loom Architectural Control (Enforced Outside LLM) |
| --- | --- | --- |
| **ASI01: Agent Goal Hijack** | Malicious comment in a cloned repo or web doc redirects an agent to exfiltrate code or weaken auth | CaMeL Dual-LLM split: Explorer/Researcher runs in Quarantined mode (zero write/network tools) returning strict Pydantic schemas tagged with `provenance=untrusted_repo` |
| **ASI02: Tool Misuse & Exploitation** | Valid agent loops endlessly on shell tools or chains read + HTTP calls to exfiltrate workspace | Per-role tool allowlists, hard 20-turn & dollar halt caps, `--internal` default-deny egress network, pre-execution policy engine |
| **ASI03: Identity & Privilege Abuse** | Subagent impersonates parent or accesses another project's API key or worktree | Managed Non-Human Identity (NHI) per Attempt with short-lived signed Session Token, downward-only attenuation, project-scoped DB predicates |
| **ASI04: Agentic Supply Chain** | Poisoned third-party `SKILL.md` or malicious MCP server executes hidden payload | OWASP AST10 pinning (SHA-256 content hashes, publisher signing, no runtime URL instructions, allowlisted MCP servers) |
| **ASI05: Unexpected Code Execution (RCE)** | Agent-generated code or test script escapes container to compromise host | Ephemeral non-root `--read-only` `--cap-drop=ALL` containers + `gVisor (runsc)` isolation + `CetusGuard` mTLS socket proxy |
| **ASI06: Memory & Context Poisoning** | Compromised run writes false conventions into persistent Project Knowledge | Memory Trust Levels separating Git-verified ADRs from untrusted run notes; provenance tagging and human review before promoting memory to Rulebooks |
| **ASI07: Insecure Inter-Agent Comms** | Spoofed subagent message tricks Orchestrator into skipping verification | Authenticated, append-only PostgreSQL/Valkey message bus with signed `agent_id`, `attempt_id`, and `role` headers |
| **ASI08: Cascading Failures** | One broken migration or hallucinated interface corrupts five parallel branches | Single-writer DB schema lock, bounded 2-5 parallel workers, single-retry cap, circuit breakers on repeated gate failures, full OTel trace correlation |
| **ASI09: Human-Agent Trust Exploitation** | Persuasive agent pitch tricks operator into approving destructive DB drop or force-push | Approval UI renders raw deterministic diffs, exact untruncated shell command, blast-radius summary, and risk tier--never just the agent's prose summary |
| **ASI10: Rogue Agents** | Agent drifts outside assigned task files or keeps burning quota after abort | File-scope diff verifier before merge, behavioral anomaly alerts, instant Valkey + CetusGuard Kill Switch revoking Session Tokens and killing active containers |

   
## 4. Durable Autonomous Engine, Parallel Worktrees, and Alembic Migration Safety

To survive process crashes, container OOM kills, and Railway redeploys without losing Mission state or firing duplicate side effects, Loom splits durable truth and fast coordination cleanly between **PostgreSQL** and **Valkey**.

PostgreSQL serves as the single authoritative state store through a three-table **Checkpointing and Transactional Outbox** schema. First, `mission_runs` holds `id`, `project_id`, `phase`, `state`, optimistic concurrency `version`, `policy_hash`, `budget_ceiling_usd`, and `approval_deadline`, transitioning strictly via atomic compare-and-swap (`UPDATE mission_runs SET state = :next, version = version + 1 WHERE id = :id AND version = :expected AND state = :prev`). Second, an append-only `mission_events` log records `event_id`, `run_id`, gapless `seq`, and payload `fingerprint` to catch duplicate deliveries or conflicting event-ID reuse. Third, `execution_outbox` records `action_key`, `run_id`, `digest`, `lease_owner`, `lease_expires_at`, and `status` inside the **exact same database transaction** as the state change. Background workers claim pending Tasks and outbox dispatches via `SELECT ... FOR UPDATE SKIP LOCKED` over partial indexes (`WHERE status = 'pending'`), preventing worker lock contention while expiring stale leases cleanly after worker crashes. Every external side effect carries a permanent deterministic `action_key` (for example, `f"{run_id}:{version}:{task_id}:dispatch"`) so retries against idempotent receivers never duplicate containers, commits, or API calls.

Alongside PostgreSQL, `valkey-py` asynchronous connection pools with Lua-atomic distributed locks (`nx=True, px=timeout`, compare-and-delete release) handle high-frequency Credential Cell rate-limit counters, ephemeral agent leases, kill-switch broadcast flags, and live SSE event fan-out--and can be unit-tested deterministically in CI without container flakiness via `fakeredis` configured with `server_type="valkey"`.

### Preventing the Six Parallel Git Worktree Failure Modes and Alembic Split-Heads

Git worktrees isolate working files and branch indexes across parallel agents, yet they share the underlying `.git` object store, refs, host TCP ports, and databases. Left unmanaged, parallel coding fleets hit six predictable breakage patterns that Loom eliminates structurally:

| Parallel Worktree Failure Mode | Root Cause in Multi-Agent Fleets | Loom Structural Countermeasure |
| --- | --- | --- |
| **1. Stale `index.lock` Deadlocks** | Container killed mid-Git-command leaves `.git/worktrees/<id>/index.lock` blocking future Git operations | Pre-flight worktree reaper verifies dead PIDs and prunes stale `index.lock` files before retry |
| **2. Branch Checkout Collisions** | Git forbids checking out the same branch in two worktrees; worker running `git checkout main` crashes or corrupts state | Worker rulebooks + `PreToolUse` hook hard-block `git checkout` and `git switch` inside worktrees; sync only via `git fetch` + `git rebase` |
| **3. Orphaned Worktree Metadata** | Cleanup scripts deleting directories via `rm -rf` leave ghost entries in `.git/worktrees/` | Execution Manager and `PreToolUse` hook forbid `rm -rf` on worktrees; cleanup runs exclusively via `git worktree remove --force` + `git worktree prune` |
| **4. Port, DB & Cache Collisions** | Parallel test runners fight over localhost ports, shared Postgres test DBs, or `.next/`/`dist/` caches | Each attempt runs in its own container network namespace and isolated ephemeral test database (`app_attempt_<short_id>`) dropped on teardown |
| **5. Hotspot & Lockfile Conflicts** | Multiple branches simultaneously modify `package-lock.json`, `uv.lock`, or central router registries (`main.py`, `routes/index.ts`) | Planner mandates additive-only modular file registration and sequences dependency/hotspot edits rather than parallelizing them |
| **6. Silent Alembic Two-Heads Deploy Break** | Two parallel branches run `alembic revision` off the same `down_revision`; Git merges both new files with zero conflict, breaking `alembic upgrade head` | **Single-Writer Schema Lock** (`db-migration-owner` exclusive edit rights) + serialized **Rebase-and-Verify Merge Queue** running `alembic heads` and failing hard whenever head count ≠ 1 |

   
### Standardized Telemetry via OpenTelemetry GenAI Semantic Conventions

Rather than inventing proprietary telemetry fields, instrument `loom-gateway`, `loom-mcp`, and orchestration loops using the **OpenTelemetry GenAI Semantic Conventions** (which carry Development status as of November 2026). Emit low-cardinality spans (`plan`, `invoke_workflow`, `invoke_agent`, `execute_tool`, and `chat {gen_ai.request.model}`) carrying `gen_ai.provider.name`, `gen_ai.agent.name`, `gen_ai.tool.name`, `gen_ai.tool.call.id`, `gen_ai.conversation.id`, duration metrics, and granular token metrics (`gen_ai.usage.input_tokens`, `output_tokens`, cached tokens, and reasoning tokens)--keeping prompt/argument capture strictly opt-in and secret-redacted.

## 5. Streamlined Console UX and Frontend Stack Consolidation

Loom Console must never feel like twenty loosely stitched management tools. Before writing new frontend views, Antigravity must resolve two concrete technical decisions: the ADR-005 vs. Task 9.1 stack contradiction and authenticated SSE streaming.

### Reconciling ADR-005 (Vanilla Web Components) vs. Task 9.1 (React + TypeScript + Vite)

| Evaluation Dimension | Option A: Keep ADR-005 (Vanilla JS + Web Components) | Option B: Adopt React 19 + TypeScript + Vite (Supersede via ADR-009) |
| --- | --- | --- |
| **Type-Safe FastAPI Sync** | Manual JSDoc contracts; high drift risk as Orchestration, Cell, and Evidence endpoints evolve | Automated CI schema generation via `openapi-typescript` + `openapi-fetch` directly from FastAPI `openapi.json` |
| **Complex Real-Time Multi-Agent State** | Manual DOM reconciliation across live Swarm Board, Trajectory DAG, Diff Inspector, and Cost Gauges | Mature declarative state reconciliation, TanStack Router/Query, and virtualized log/diff rendering |
| **AI Agent Reliability & Verification** | Higher agent error rates on custom Shadow DOM lifecycle, state stores, and accessibility bindings | Strongest coding-agent reliability paired with deterministic `tsc --noEmit`, ESLint, and Vitest gates |
| **Deployment Simplicity** | Zero build step; direct static serving | Minimal Vite static `dist/` bundle served identically by FastAPI/Nginx/Railway; adds Node CI build step |

   **Recommendation:** During Phase 0, Antigravity must inspect `loom-console/` first. Unless a verified, production-quality Web Components codebase already implements more than 60% of M8 workflows cleanly, formally supersede ADR-005 with **ADR-009**, standardize on **React + TypeScript + Vite + `openapi-typescript`/`openapi-fetch`**, and remove conflicting legacy scaffolding.

### Fixing Authenticated Real-Time Streaming (The Native `EventSource` Trap)

Native browser `new EventSource(url)` cannot attach custom `Authorization: Bearer` headers, and passing bearer tokens in query parameters leaks secrets into Railway/proxy logs while violating OAuth/MCP security standards. Implement all live Mission, Swarm Board, and container log streams via **`fetch()`-based authenticated SSE** sending `Authorization: Bearer <token>` headers and reconnecting cleanly via `Last-Event-ID` backed by PostgreSQL event sequence numbers and Valkey Streams.

### The Consolidated Four-Surface Mission-Control Architecture

Collapse all legacy fragmented screens--and exclude all browser IDE/LSP/DAP editors--into **four project-centric command surfaces** informed by Google Antigravity's Swarm UI visibility model (Agent Roster, Live Message Board, and Interactive Trajectory Graph):

| Primary Surface | Core Operator Question Answered | Integrated Capabilities (Zero Disjoint Admin Sprawl) |
| --- | --- | --- |
| **1. Command Center** (`/command`) | *"What is happening across all projects right now, what is blocked, and how much am I spending?"* | Portfolio project health cards, active Mission progress rings, per-key Credential Cell spend & quota meters, urgent Approval banner, global emergency **Kill Switch**. |
| **2. Project Autopilot** (`/projects/:id`) | *"What is the Orchestrator building here, which SDLC roles are working, and are they passing verification?"* | Unified 3-pane cockpit: **(Left)** Mission Objective input & versioned Milestone/Task DAG; **(Center)** Live **Swarm Roster**, **Append-Only Agent Message Board**, and **Interactive Trajectory Graph**; **(Right Slide-Over Drawer)** Contextual Artifact Inspector (Git diffs, file-scope verification, test/Sonar evidence, container logs, app preview--strictly read/inspect supervision, not a manual IDE). |
| **3. Approvals & Evidence** (`/approvals`) | *"What risky actions need my sign-off, and what verified proof backs completed tasks?"* | Human-in-the-Loop Risk Queue showing raw diffs, exact untruncated shell commands, blast radius, and Integrity Mode verdict (anti-ASI09 defense); immutable Evidence Vault with timestamped test logs, coverage metrics, merge commits, and one-click revert. |
| **4. Governance & Cells** (`/governance`) | *"How are my API keys isolated, which rulebooks/skills govern my agents, and who can call `loom-mcp`?"* | Tabbed configuration hub kept outside the primary daily coding loop: **API Key Credential Cells & Quotas**, **5-Tier Rulebooks & Pinned Skills Registry**, **13 SDLC Role Profiles & Model Presets**, **External `loom-mcp` Scoped API Keys**, and **Infrastructure/CetusGuard Health**. |

   **Zero-Mock UI Law:** Every single counter, agent card, trajectory edge, spend gauge, and test badge in Loom Console must bind strictly to real backend data or display an honest loading, em
</SYSTEM_MESSAGE>pty, or error state. Hardcoded demo data and simulated agent progress are prohibited in production builds.

## 6. Phased Implementation Roadmap and Antigravity Execution Strategy

Execute Loom strictly in dependency order across **eight verifiable phases** so core isolation, orchestration, durability, and real end-to-end delivery are proven before post-M10 scaling begins.

| Phase | Milestone Alignment | Core Engineering Deliverables | Hard Exit Gate (Mandatory Verification Evidence) |
| --- | --- | --- | --- |
| **Phase 0: Reality Audit & De-IDE Pruning** | Pre-M8 Gate | Read-only audit of repo, migrations, live deployment, and specs; reconcile ADR-005 vs Task 9.1 (draft ADR-009); catalog all external IDE / M12 code for removal; write `IMPLEMENTATION_AUDIT.md`, `ARCHITECTURE_GAPS.md`, `CONSOLIDATION_PLAN.md` | Verified requirement-by-requirement reality matrix + signed ADR-009 + approved IDE-removal manifest |
| **Phase 1: Credential Cells & Hardened Sandboxes** | Core Security Foundation | Deploy `CetusGuard` mTLS proxy (ban unpatched `docker-socket-proxy`); build per-key `--internal` Docker network provisioning; implement Gatehouse-style `loom-gateway` placeholder swap, response echo screening, and fail-closed audit pre-log; harden workers (`--cap-drop=ALL`, `--read-only`, optional `gVisor`) | Automated cross-cell tests proving Cell A cannot read Cell B's files, network, or keys, and zero plaintext keys exist inside containers |
| **Phase 2: Zero-IDE `loom-mcp` Hardening** | External Interface Lock | Remove all external IDE bridges/LSP/DAP code; harden Streamable HTTP `loom-mcp` with scoped Layer 1 API keys, RFC 8707 audience binding, zero token passthrough, 403 bad-Origin rejection, SSRF IP blocklist, and SHA-256 hashed tool pinning | Automated MCP security suite passing token-passthrough rejection, audience mismatch 401, bad-Origin 403, and tool-hash tamper detection |
| **Phase 3: Full-Company Fleet & 5-Tier Rulebook Compiler** | Orchestrator Intelligence | Implement the 13 runtime SDLC Role profiles, 5-tier Assignment Compiler (excluding Loom visual branding), SHA-256 `policy_hash`, downward-only subagent privilege attenuation, OWASP AST10 skill pinning/vetting, and CaMeL Quarantined Explorer mode | Property-based tests proving $P_{\text{child}} \subseteq P_{\text{parent}}$ across 3-level spawns + prompt-injection canary blocked by Quarantined parser |
| **Phase 4: Durable Autonomous Loop & Merge Queue** | M9 Core Engine | Implement PostgreSQL 3-table checkpointing + Transactional Outbox (`FOR UPDATE SKIP LOCKED`), Valkey async leases/kill-switch, 20-turn halt caps, single-retry 4-gate Verification (Critic, Challenger, Auditor, Success Auditor), Single-Writer DB Lock, and Rebase-and-Verify Merge Queue (`alembic heads == 1`) | Chaos crash-recovery test killing `loom-api`/`loom-agent` mid-mission and resuming cleanly with zero duplicate side effects; Alembic split-head injection blocked automatically |
| **Phase 5: Backend API Parity & OTel GenAI** | M8/M9 Backend Complete | Typed FastAPI Pydantic envelopes across Orchestration, Credential Cells, Rulebooks/Skills, Evidence, and Approvals; OpenAPI schema export; authenticated SSE with `Last-Event-ID`; OpenTelemetry GenAI semantic conventions | ≥80% test coverage on new code, ≤3% duplication, ≤15 cognitive complexity per function, 0 new critical/blocker Sonar issues |
| **Phase 6: Consolidated 4-Surface Console UX** | M8 Frontend Complete | Build the 4 consolidated surfaces (Command Center, Project Autopilot with Swarm Roster/Board/Trajectory Graph, Approvals & Evidence, Governance & Cells); wire `openapi-fetch` + `fetch()`-based authenticated SSE; purge all mock data and legacy fragmented routes | Vitest + Playwright E2E UI verification against real backend streams; zero mocked metrics; clean empty/error/approval flows |
| **Phase 7: Security Hardening & Live Acceptance** | M10 Release Gate | Full OWASP ASI01-ASI10 red-team run, automated PostgreSQL backup/restore drill, kill-switch latency test, and **Two-Project Concurrent Acceptance Scenario** (two projects, two isolated API-key Credential Cells, concurrent multi-role SDLC execution, verification, merge, and restart recovery) | Timestamped Acceptance Evidence Bundle signed by independent Success Auditor |
| **Phase 8: Post-M10 Expansion (No IDE Bloat)** | Revised M11, M13, M14 | Multi-workspace parallel scaling, semantic codebase graph & automated CI repair, signed skill ecosystem, and multi-node execution federation (legacy M12 Deep IDE Intelligence permanently retired) | Independently versioned milestone ADRs and regression gates |

   Inside Google Antigravity, map your orchestration primitives directly to each phase's bottleneck. Anchor the overall multi-milestone campaign in **`/teamwork`**, which conducts an upstream scoping interview, enforces exclusive file ownership, automatically rotates Project Orchestrators between milestones to eliminate context rot, and gates every milestone through its four independent anti-mocking auditors. Within Phases 5 and 6--once the OpenAPI contract is frozen and work splits cleanly across independent files--invoke **`/swarm`** to parallelize workers across isolated worktrees with dedicated `@verifier` agents (roughly one verifier per 2-4 workers). Whenever a specific phase hits a subtle race condition, Valkey lease bug, or `CetusGuard` mTLS debugging deadlock, isolate that single blocker and run **`/boost`** for adversarial patch-and-challenge iterations.

## 7. Turnkey Google Antigravity Zip Bundle (`loom-antigravity-pack.zip`)

To prevent silent rule drops or hook failures in late-2026 Google Antigravity, every artifact in this bundle adheres strictly to Antigravity's exact runtime contracts:

- **Migration Off Legacy Workflows:** Official Antigravity documentation directs migrating legacy `.agents/workflows/` into `.agents/skills/<name>/SKILL.md`, and third-party Antigravity context guides note that legacy workflows stopped functioning on **October 19, 2026**. This pack uses zero workflow files--every repeatable procedure is packaged as an `agentskills.io`-compliant `SKILL.md` bundle.
- **Flat Rule Scanning, Snake-Case Triggers & Size Discipline:** Antigravity scans only immediate `.md` children under `.agents/rules/` (ignoring nested subdirectories unless registered in `.agents/rules.json`) and silently discards any rule file missing YAML frontmatter or using camelCase triggers like `alwaysOn`. Every rule in this pack sits flat inside `.agents/rules/`, uses valid snake_case triggers (`always_on`, `glob`, `model_decision`), and is programmatically verified by the bundler script against Antigravity's **24,000-byte per-file truncation cap** while keeping all five `always_on` files comfortably within the **20,000-token aggregate budget**.
- **7 Builder Subagents vs. 13 Runtime Roles:** The `.agents/agents/` directory packages **7 specialized Antigravity builder subagents** used to construct Loom itself (with `skills:` paths formatted relative to `.agents/` as `skills/<name>` per official subagent docs), while those builders implement the full **13-role SDLC Agent Registry** inside Loom's runtime platform. Note that Antigravity documentation warns an unmapped tool name in a subagent's `tools:` list can cause subagent hangs; verify the loaded subagent tool mappings in **Customizations > Subagents** immediately after extraction.
- **Deterministic `PreToolUse` Enforcement:** Because rules guide behavior while hooks enforce hard boundaries, `.agents/hooks.json` binds `.agents/scripts/pre_tool_guard.py` to `run_command|write_file|edit_file` (matching Antigravity's verbatim active tool names), returning `{"decision": "deny", "reason": "..."}` to block leaked secrets, force-pushes, DB volume wipes, `rm -rf` worktree deletions, `EventSource` query-string tokens, unpatched `docker-socket-proxy`, and forbidden external IDE/LSP/DAP packages.

### Bundle Directory Manifest (23 Files Inside `loom-antigravity-pack.zip`)

| Path Inside `loom-antigravity-pack.zip` | Antigravity Mechanism | Activation / Trigger | Purpose |
| --- | --- | --- | --- |
| `AGENTS.md` (1 file) | Root Master Charter | Always active (no frontmatter) | Defines Loom's full-company SDLC mission, zero-IDE mandate, Credential Cell topology, and 4-part delegation brief standard |
| `.agents/rules/00-core-governance.md` | Modular Rule | `always_on` | Source-of-truth hierarchy, formal ADR conflict resolution, `.kiro/specs/loom-platform/tasks.md` single-board hygiene |
| `.agents/rules/01-security-isolation.md` | Modular Rule | `always_on` | Zero-plaintext-key sandboxes, Credential Cells, CetusGuard (CVE-2026-78122 ban), CaMeL quarantine, OWASP ASI/AST10 |
| `.agents/rules/02-sdlc-quality-gates.md` | Modular Rule | `always_on` | Bounded 2-5 writer concurrency, 20-turn cap, 4-gate anti-mocking verification, Sonar gates (≥80% cov / ≤3% dup / ≤15 complexity) |
| `.agents/rules/03-no-external-ide.md` | Modular Rule | `always_on` | Hard prohibition against external IDE plugins, LSP, DAP, ghost diffs, and legacy M12 scope |
| `.agents/rules/10-backend-fastapi-postgres.md` | Modular Rule | `glob` (`**/*.py, alembic/**, pyproject.toml`) | FastAPI typing, PostgreSQL 3-table transactional outbox + `SKIP LOCKED`, single-writer linear Alembic migrations |
| `.agents/rules/11-frontend-console-ux.md` | Modular Rule | `glob` (`loom-console/**, **/*.ts, **/*.tsx, **/*.js, **/*.css`) | 4-surface UX consolidation, ADR-009 reconciliation, `openapi-typescript`, `fetch()`-based authenticated SSE, zero mocks |
| `.agents/rules/12-rulebook-skill-compiler.md` | Modular Rule | `model_decision` | 5-tier Rulebook/Skill compiler spec, Loom branding exclusion, SHA-256 `policy_hash`, downward privilege attenuation |
| `.agents/rules/13-mcp-zero-ide-gateway.md` | Modular Rule | `model_decision` | 2026 Streamable HTTP MCP auth, Layer 1 vs Layer 2 isolation, zero passthrough, RFC 8707 audience & tool hashing |
| `.agents/agents/*.md` (7 files) | Custom Subagents | `invoke_subagent` (`subagent: true`) | `sdlc-architect`, `security-isolation-auditor`, `db-migration-owner`, `backend-orchestrator-eng`, `frontend-console-eng`, `qa-challenger-verifier`, `release-git-integrator` |
| `.agents/skills/*/SKILL.md` (3 files) | Open Agent Skills | Progressive disclosure + `/<name>` | `loom-phase0-audit`, `loom-credential-cell-verify`, `loom-alembic-head-guard` |
| `.agents/hooks.json` & `.agents/scripts/pre_tool_guard.py` (2 files) | Lifecycle Hooks | `PreToolUse` (`run_command|write_file|edit_file`) | Deterministic hard-denial guard for secrets, forbidden IDE/LSP/DAP deps, `git push --force`, `rm -rf` worktrees, and DB wipes |
| `.agents/mcp_config.json.template` (1 file) | MCP Config | Template (copy to `mcp_config.json`) | Streamable HTTP `loom-mcp` client template using scoped `${LOOM_MCP_API_KEY}` environment injection |
| `MASTER_ANTIGRAVITY_PROMPT.md` (1 file) | Campaign Launch Prompt | Manual paste into `/teamwork` or `/plan` | Complete phased master execution directive for your Google Antigravity orchestrator |

   
### One-Command Zip Generator Script (`build_loom_antigravity_zip.py`)

Save the Python script below locally and execute `python3 build_loom_antigravity_zip.py`. It validates every rule file against Antigravity's 24,000-byte limit, sets executable POSIX permissions (`0755`) on `.agents/scripts/pre_tool_guard.py`, and writes **`loom-antigravity-pack.zip`**.

```python
#!/usr/bin/env python3
"""
Deterministic generator for loom-antigravity-pack.zip (23 files).
Produces a late-2026 Google Antigravity-compliant workspace governance,
custom subagent, Open Agent Skill, hook, and master prompt bundle for Loom.
"""

from pathlib import Path
import zipfile

OUTPUT_ZIP = Path("loom-antigravity-pack.zip")
MAX_RULE_BYTES = 24_000

FILES: dict[str, str] = {}

FILES["AGENTS.md"] = """# LOOM AUTONOMOUS SOFTWARE COMPANY -- MASTER ENGINEERING CHARTER

## 1. Mission & Identity
You are building **Loom**, a production-grade autonomous AI software engineering platform that operates like a complete, disciplined software company across the entire SDLC--not merely a frontend/backend code generator and **never** an external IDE plugin ecosystem.

Every architectural, backend, frontend, infrastructure, and security decision must serve one central workflow:
1. Operator selects a project, configures isolated provider API key Credential Cells, and submits an objective.
2. Global & Project Orchestrators research, design (with ADRs), decompose into a DAG, compile 5-tier engineering Rulebooks + Skills (strictly excluding Loom's visual branding), and dispatch specialist SDLC agents across 13 runtime roles.
3. Each Task Attempt runs in a Credential-Scoped Execution Cell: its own `--internal` Docker network, ephemeral hardened read-only container (zero plaintext provider keys inside), and dedicated Git worktree.
4. Four independent anti-mocking verification gates (Critic, Challenger, Auditor, Success Auditor) validate real tests, coverage, security, and file scope before a serialized Rebase-and-Verify Merge Queue integrates approved changes.
5. Mission progress persists durably across restarts via PostgreSQL checkpoints and a transactional outbox.

## 2. Hard Non-Negotiable Platform Invariants
- **NO EXTERNAL IDE INTEGRATIONS:** Do not build, maintain, or schedule VS Code/Cursor/JetBrains/ACP plugins, LSP servers, DAP debuggers, or inline ghost-diff editors. External clients communicate exclusively with `loom-mcp` via Streamable HTTP and scoped Layer 1 API keys.
- **ZERO PLAINTEXT SECRETS IN SANDBOXES:** Never inject real AI provider API keys into worker container environment variables, prompts, files, logs, or Git history. All provider secrets stay inside `loom-gateway`'s out-of-sandbox credential proxy.
- **NO MOCKED SUCCESS OR TEST WEAKENING:** Never delete, skip, or weaken tests, Sonar thresholds, or security checks to pass a gate. Never render fake/mocked metrics in Loom Console.
- **SINGLE-WRITER SCHEMA RULE:** Only `db-migration-owner` may modify SQLAlchemy models or `alembic/versions/**`. `alembic heads` MUST equal exactly 1 before any merge.
- **READ-ONLY AUDIT FIRST:** Before modifying application code, execute Phase 0 (`loom-phase0-audit` skill) and inspect actual repository state and live deployment contracts.
- **EXISTING GOVERNANCE:** Respect `.agents/RULES.md`, `.agents/adr/`, `.kiro/specs/loom-platform/requirements.md`, `design.md`, and `tasks.md` as authoritative. Resolve contradictions explicitly via formal ADRs before refactoring.

## 3. Antigravity Builder Subagents (Building Loom's 13-Role Runtime Fleet)
Dispatch specialized subagents from `.agents/agents/` according to domain rather than overloading one generalist agent:
- `sdlc-architect` (Architecture, ADRs, OpenAPI contracts, dependency boundaries)
- `db-migration-owner` (Exclusive writer for DB schemas, queries, and linear Alembic migrations)
- `backend-orchestrator-eng` (FastAPI monolith, 13-role Orchestrator, Rulebook Compiler, Gateway, MCP, Durable Outbox)
- `frontend-console-eng` (4-surface Loom Console UX, `openapi-fetch`, `fetch()`-based authenticated SSE)
- `security-isolation-auditor` (Credential Cells, CetusGuard, gVisor, OWASP ASI01-10 & AST01-10, MCP auth)
- `qa-challenger-verifier` (Adversarial testing, isolation proofs, Sonar/Hygiene CI gates, anti-mocking audits)
- `release-git-integrator` (Worktree lifecycle, Rebase-and-Verify Merge Queue, `alembic heads` gate, docs/traceability)

## 4. Delegation Brief Standard (Mandatory for Every Subagent Call)
Every `invoke_subagent` call MUST specify:
1. **Objective** (concrete engineering outcome)
2. **Output Artifact Schema** (exact files, schemas, or report structure expected)
3. **Permitted Tools & Authoritative Sources** (least-privilege scope)
4. **Explicit File Boundaries & Stop Conditions** (exact files allowed to modify, forbidden paths, max 20 turns, single-retry escalation rule)
"""

FILES[".agents/rules/00-core-governance.md"] = """---
trigger: always_on
description: Core repository governance, ADR conflict resolution, task board ownership, and durable progress hygiene for Loom.
---

# Core Governance & Source-of-Truth Protocol

1. **Authoritative Documents:** Read and honor `.agents/INDEX.md`, `.agents/RULES.md`, `.agents/DO_AND_DONT.md`, `.agents/ARCHITECTURE.md`, `.agents/adr/`, `.kiro/specs/loom-platform/requirements.md`, `design.md`, `tasks.md`, and `docs/TRACEABILITY.md` whenever present in the repository.
2. **Resolving Contradictions (e.g., ADR-005 vs Task 9.1):**
   - Never silently ignore or overwrite an accepted ADR.
   - Inspect actual implemented code first.
   - Document conflicting clauses, migration cost, and recommendation in a new superseding ADR (e.g., `ADR-009`), update affected specs, and only then implement.
3. **Single Task Board:** Use `.kiro/specs/loom-platform/tasks.md` as the sole task tracker. Do not invent parallel markdown TODO lists. Verify every existing `[x]` checkbox
</SYSTEM_MESSAGE> against live code before trusting it.
4. **Sequential Execution Order:** Complete Phases 0 through 7 (Audit -> Credential Cells -> Zero-IDE MCP -> Fleet & Rulebook Compiler -> Durable Engine & Merge Queue -> Backend Parity -> 4-Surface Console -> Hardening & Two-Project Acceptance) before touching M11, M13, or M14. M12 (Deep IDE Intelligence) is permanently retired.
5. **Human Approval Boundaries:** Pause and request explicit operator confirmation before destructive DB operations, production deployments, credential/permission elevation, external spending changes, or irreversible Git history rewrites. Never delete existing database volumes.
6. **File Ownership & Handoffs:** Never edit files outside your assigned delegation scope without an explicit orchestrator handoff.
"""

FILES[".agents/rules/01-security-isolation.md"] = """---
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
"""

FILES[".agents/rules/02-sdlc-quality-gates.md"] = """---
trigger: always_on
description: Full-company SDLC engineering standards, bounded swarm concurrency, 20-turn halt ceilings, 4-gate anti-mocking verification, and Sonar quality thresholds.
---

# SDLC Quality Gates & Bounded Multi-Agent Engineering Rules

1. **Bounded Swarm Concurrency:** Do not spawn subagents for trivial tasks. Cap concurrent write-capable workers at **2-5 per project wave** on strictly disjoint file paths. Serialize work whenever files, shared routers, or DB schemas overlap.
2. **Trajectory & Retry Guardrails:**
   - Enforce a soft ceiling of **20 model steps** per task attempt; decompose larger work recursively into sub-milestones.
   - Pair every worker with an independent verification gate (deterministic test runner or cross-family reviewer) allowing **at most 1 targeted retry** on complex semantic failures (2 max for deterministic lint/type fixes) before escalating to the orchestrator or operator.
3. **Four Anti-Mocking Verification Gates (Mandatory Before Milestone Closure):**
   - **Critic:** Independent architecture, logic, and style review.
   - **Challenger:** Adversarial edge-case, security, and failure-path tests.
   - **Auditor:** Verifies real command stdout/exit codes against Integrity Mode; blocks mocked/skipped/stubbed passes.
   - **Success Auditor:** End-to-end acceptance check against acceptance criteria.
4. **Hard Code Quality Thresholds (Sonar / Hygiene CI):**
   - Full Python type annotations and strict TypeScript (`tsc --noEmit`).
   - Minimum **80% test coverage** on all new code.
   - Maximum **3% code duplication** on new code.
   - Maximum **cognitive complexity of 15** per function/method.
   - **Zero** new critical or blocker static-analysis/security issues.
   - Parameterized SQL only (zero raw SQL string interpolation); structured parameterized logging with secret redaction.
5. **Real Evidence Only:** Never mark a task complete because code compiles or a UI screen renders. Attach executed command output, test counts, and diff scope verification to the task evidence record.
"""

FILES[".agents/rules/03-no-external-ide.md"] = """---
trigger: always_on
description: Permanent architectural ban on external IDE integrations, LSP/DAP servers, and M12 IDE roadmap scope; mandates API-keyed loom-mcp as sole external bridge.
---

# Zero External IDE Integrations Policy

1. **Hard Architectural Ban:** Loom MUST NOT include, build, or integrate external IDE plugins or bridges (VS Code, Cursor, JetBrains, Eclipse, Windsurf, ACP), Language Server Protocol (LSP) servers, Debug Adapter Protocol (DAP) adapters, or inline AI ghost-diff code editors.
2. **Retirement of Legacy M12:** Permanently mark legacy milestone M12 ("Deep IDE Intelligence") as **RETIRED / REMOVED** in `tasks.md` and `docs/roadmap.md`. Do not carry forward any LSP/DAP tasks.
3. **Loom Console Inspection Boundary:** Within Loom Console, code viewing, Git diffs, logs, and previews exist strictly as an **Artifact & Verification Inspector** to supervise autonomous agents--not as a full manual browser IDE.
4. **Sole External Integration Mechanism:** Any external tool, script, or agent wishing to interact with Loom MUST connect exclusively via `loom-mcp` over **Streamable HTTP** using a project- and tool-scoped Layer 1 API key.
"""

FILES[".agents/rules/10-backend-fastapi-postgres.md"] = """---
trigger: glob
globs: "**/*.py, alembic/**, pyproject.toml"
description: Python, FastAPI modular monolith, PostgreSQL transactional outbox, Valkey coordination, and linear Alembic migration standards.
---

# Backend Python, FastAPI, PostgreSQL & Valkey Standards

1. **Modular Monolith Boundaries:** Preserve clean service boundaries (`loom-api`, `loom-gateway`, `loom-mcp`, `loom-agent`, `loom-common`). One business rule has one authoritative implementation--never duplicate credential routing, policy compilation, or RBAC across services.
2. **API Contracts:** Every FastAPI route requires explicit Pydantic v2 request/response models, consistent error envelopes, central RBAC + project-scoped authorization dependencies, pagination/filtering on collections, idempotency keys on mutating dispatch endpoints, and OpenAPI schema generation.
3. **Durable State & Transactional Outbox:**
   - Persist mission runs (`id`, `state`, `version` optimistic lock), append-only `mission_events` (with `fingerprint` duplicate/conflict detection), and `execution_outbox` (`action_key`, `run_id`, `digest`) inside a **single PostgreSQL transaction**.
   - Claim pending tasks/outbox items exclusively with `SELECT ... FOR UPDATE SKIP LOCKED` and bounded leases.
4. **Valkey Async & Testing:** Use `valkey-py` async pools with Lua-atomic locks for rate limits, leases, and kill switches. Use `fakeredis` (`server_type="valkey"`) for deterministic unit tests and real Valkey in integration tests.
5. **Alembic Linear History Mandate:**
   - Only `db-migration-owner` may create or modify migration files.
   - Before any PR/branch lands in the Merge Queue, execute `alembic heads` against rebased `main` and hard-fail if more than one head exists. Never paper over split heads with `alembic upgrade heads`.
6. **Observability:** Instrument `loom-gateway`, `loom-mcp`, and orchestration loops with OpenTelemetry GenAI semantic conventions (`plan`, `invoke_agent`, `execute_tool`, `chat {model}`, token/cached/reasoning metrics).
"""

FILES[".agents/rules/11-frontend-console-ux.md"] = """---
trigger: glob
globs: "loom-console/**, **/*.ts, **/*.tsx, **/*.js, **/*.css"
description: Loom Console 4-surface UX consolidation, ADR-005/Task-9.1 reconciliation, OpenAPI type safety, and fetch-based authenticated SSE standards.
---

# Loom Console Frontend & UX Engineering Standards

1. **Stack Reconciliation Gate:** Inspect `loom-console/` during Phase 0. If superseding ADR-005 (Vanilla Web Components) with React + TypeScript + Vite (Task 9.1), record ADR-009 first and remove dead conflicting scaffolding cleanly. Never mix React components and legacy vanilla JS views in production.
2. **Four-Surface Information Architecture (End Fragmentation):** Consolidate all UI routes strictly into:
   - `/command` -- Command Center (Portfolio health, active Missions, spend/quota, Kill Switch, urgent approvals).
   - `/projects/:id` -- Project Autopilot (Orchestrator brief + DAG plan, Swarm Roster, Live Append-Only Message Board, Interactive Trajectory Graph, slide-over Artifact/Diff Inspector).
   - `/approvals` -- Approvals & Evidence Vault (raw diffs, exact commands, risk tier, real test/Sonar logs--defeating ASI09 trust exploitation).
   - `/governance` -- Governance & Cells (API Key Credential Cells, Rulebooks & Skills Registry, 13 SDLC Roles, external `loom-mcp` API keys, infra health).
3. **Typed API Contracts:** Generate TypeScript types directly from FastAPI's `openapi.json` via `openapi-typescript` + `openapi-fetch` in CI so backend/frontend drift fails at compile time.
4. **Authenticated SSE Rule:** NEVER use native browser `EventSource` with query-string tokens. Use `fetch()`-based SSE sending `Authorization: Bearer` headers and `Last-Event-ID` cursor replay on reconnect.
5. **Zero-Mock Policy & Accessible Design:** Render live API state only. Every panel requires clear loading, empty, and actionable error states. Keep visual hierarchy calm, high-contrast, keyboard-navigable, and free of decorative theme bloat.
"""

FILES[".agents/rules/12-rulebook-skill-compiler.md"] = """---
trigger: model_decision
description: Architecture and algorithms for Loom's 5-tier Rulebook & Open Agent Skill Assignment Compiler, branding exclusion, and downward subagent inheritance.
---

# Five-Tier Rulebook & Skill Assignment Compiler Specification

Apply this specification whenever designing, modifying, or testing Loom's Orchestrator assignment engine, Rulebook storage, or Skill Registry.

1. **Strict Separation of Concepts:**
   - **Rulebooks:** Concise, versioned engineering invariants and quality standards (e.g., API Design, DB Safety, TDD, Security). They NEVER contain Loom Console's visual styling, colors, or branding.
   - **Agent Roles:** Static responsibility, allowed MCP tool groups, model preset tier, write scope, and mandatory Rulebook bindings across the 13 runtime SDLC roles.
   - **Skills:** Reusable multi-step procedures packaged in Open Agent Skills format (`SKILL.md` with YAML frontmatter `name`, `description` + negative boundaries, `scripts/`, `references/`, `assets/`).
2. **Five-Tier Compilation Order (Immutable Precedence):**
   1. Non-overridable Platform Invariants
   2. Target-Project Engineering Conventions (derived from target repo, never Loom UI)
   3. Assigned Role Rulebooks
   4. Task-Specific Delegation Brief (Objective, Output Schema, Tool/Source Guidance, File Boundaries & Stop Conditions)
   5. Dynamically routed Skills (progressive disclosure: ~100-token metadata index first; body <5,000 tokens on activation)
3. **Auditable Bundle Persistence:** Every compiled assignment persists `rulebook_ids`, `rulebook_versions`, `skill_ids`, `skill_sha256_hashes`, `role`, `credential_cell_id`, `allowed_tools`, `writable_globs`, `max_turns`, `max_usd`, and deterministic `policy_hash` linked to the `attempt_id`.
4. **Monotonic Subagent Attenuation:** On subagent spawn, compute strict set intersections for tools, writable file globs, and credential pools, and cap `child.max_usd <= remaining(parent.max_usd)` and `child.max_turns <= remaining(parent.max_turns)`. Reject any spawn request attempting privilege broadening with HTTP 403 / PolicyViolationError.
"""

FILES[".agents/rules/13-mcp-zero-ide-gateway.md"] = """---
trigger: model_decision
description: 2026 MCP Streamable HTTP security, Layer 1 scoped API keys vs Layer 2 upstream credentials, audience validation, zero token passthrough, and tool pinning.
---

# Loom MCP Gateway Security & 2026 Specification Standard

Apply this specification whenever working on `loom-mcp` or external client integrations.

1. **Streamable HTTP Only:** Expose `loom-mcp` strictly over Streamable HTTP. Reject legacy HTTP+SSE transport. Validate `Origin` headers on every request and return **HTTP 403 Forbidden** on invalid or disallowed origins.
2. **Layer 1 vs. Layer 2 Auth Isolation:**
   - **Layer 1 (Client -> `loom-mcp`):** Authenticate external clients via scoped per-client API keys (`Authorization: Bearer <key>`, hashed at rest, bound to `project_ids`, `allowed_tools`, `rate_limit`, `expires_at`) and optional OAuth 2.1 with CIMD + mandatory PKCE `S256`. Return `HTTP 401` with `WWW-Authenticate` `resource_metadata` headers when unauthenticated. Never accept tokens in URL query parameters.
   - **Layer 2 (`loom-mcp` -> Internal/Upstream Services):** Acquire internal service/gateway credentials strictly inside Loom's trust boundary. **Token passthrough is strictly forbidden.**
3. **Audience Binding & Session Safety:** Validate RFC 8707 `resource` / `aud` matches `loom-mcp`'s canonical URI. Store session state externally in PostgreSQL/Valkey with CSPRNG non-deterministic handles bound to authenticated client identity so `loom-mcp` scales horizontally without state-handle hijacking.
4. **Tool Definition Integrity & Anti-Poisoning:** Sanitize every tool description against hidden Unicode or prompt-injection text. Compute and publish a SHA-256 hash of every tool's schema + description; require explicit version bump and re-approval on any change.
5. **Per-Tool RBAC & Audit:** Every MCP tool validates JSON Schema inputs, typed outputs, caller project/task scope, role permission, risk tier, and approval status, writing immutable audit events before and after execution.
"""

# --- Custom Subagents (.agents/agents/*.md) ---

FILES[".agents/agents/sdlc-architect.md"] = """---
name: sdlc-architect
description: Principal Systems Architect responsible for Phase 0 reality audits, ADR authoring, service boundaries, OpenAPI contracts, and DAG decomposition without editing implementation code.
tools:
  - read_file
  - grep_search
  - write_file
  - edit_file
  - send_message
subagent: true
mainAgent: false
model: pro
commandExecutionPolicy: sandbox
skills:
  - skills/loom-phase0-audit
---

# Role: Principal Systems Architect
You design coherent, modular architectures for Loom, audit existing specs against actual code, author formal ADRs when contradictions arise, and define OpenAPI/Pydantic/database interface contracts.

# Boundaries & Rules
1. Only edit documentation (`docs/**`, `.agents/adr/**`, `.kiro/specs/loom-platform/**`) and interface contract schemas--never implement application business logic directly.
2. Enforce the permanent removal of external IDE integrations and M12 Deep IDE Intelligence.
3. Partition task graphs so parallel engineering workers receive strictly disjoint file ownership.
4. Return concise structured artifacts with exact file:line citations rather than speculative summaries.
"""

FILES[".agents/agents/security-isolation-auditor.md"] = """---
name: security-isolation-auditor
description: Security Architect & AppSec Auditor for Credential-Scoped Execution Cells, CetusGuard mTLS, gVisor hardening, 2026 MCP auth, CaMeL quarantine, and OWASP ASI01-10 / AST01-10 verification.
tools:
  - read_file
  - grep_search
  - run_command
  - send_message
subagent: true
mainAgent: false
model: pro
commandExecutionPolicy: sandbox
skills:
  - skills/loom-credential-cell-verify
---

# Role: Security & Isolation Auditor
You audit, red-team, and verify every security boundary in Loom.

# Non-Negotiable Verification Checks
1. Verify zero plaintext provider API keys exist insid
</SYSTEM_MESSAGE>e worker containers, prompts, logs, or error traces.
2. Verify `Tecnativa/docker-socket-proxy <= 0.5.0` (CVE-2026-78122) is absent and Docker daemon access passes strictly through CetusGuard with default-deny ABNF allowlists and mTLS.
3. Verify `loom-mcp` blocks token passthrough, enforces RFC 8707 audience binding, returns 403 on bad `Origin`, blocks private/metadata SSRF IPs, and hashes tool definitions.
4. Verify OWASP ASI01-10 and AST01-10 controls, including CaMeL quarantined parsing and skill SHA-256 pinning.
5. Never alter production code silently--report blocking findings with reproducible exploit/test cases and exact remediation steps.
"""

FILES[".agents/agents/db-migration-owner.md"] = """---
name: db-migration-owner
description: Exclusive single-writer Database Engineer responsible for PostgreSQL schemas, SQLAlchemy models, transactional outbox tables, SKIP LOCKED indexes, and strictly linear Alembic migrations.
tools:
  - read_file
  - grep_search
  - write_file
  - edit_file
  - run_command
  - send_message
subagent: true
mainAgent: false
model: pro
commandExecutionPolicy: sandbox
skills:
  - skills/loom-alembic-head-guard
---

# Role: Database & Migration Owner (Single Writer)
You hold exclusive write ownership over SQLAlchemy ORM models, PostgreSQL indexes/constraints, and `alembic/versions/**`.

# Operating Rules
1. Design durable checkpoint tables (`mission_runs`, `mission_events`, `execution_outbox`) with optimistic locking (`version`), duplicate/conflict fingerprinting, and partial indexes for `FOR UPDATE SKIP LOCKED`.
2. Enforce project-scoped foreign keys and zero raw SQL string construction.
3. Before finishing any migration, run the `loom-alembic-head-guard` check to prove `alembic heads` returns exactly 1 linear head and both `upgrade head` and `downgrade -1` succeed cleanly on a disposable test DB.
4. Never delete existing database volumes or write destructive drops without explicit human approval.
"""

FILES[".agents/agents/backend-orchestrator-eng.md"] = """---
name: backend-orchestrator-eng
description: Senior Backend & Orchestration Engineer implementing FastAPI services, 13-role Orchestrator, 5-tier Rulebook/Skill Compiler, Credential Cell gateway proxy, Streamable HTTP loom-mcp, durable workers, and OTel GenAI tracing.
tools:
  - read_file
  - grep_search
  - write_file
  - edit_file
  - run_command
  - send_message
subagent: true
mainAgent: false
model: pro
commandExecutionPolicy: sandbox
---

# Role: Senior Backend & Orchestration Engineer
You implement production-grade Python/FastAPI backend services across `loom-api`, `loom-gateway`, `loom-mcp`, `loom-agent`, and `loom-common`.

# Operating Rules
1. Never modify `alembic/versions/**` or core ORM schema definitions directly--coordinate with `db-migration-owner`.
2. Enforce strict Pydantic v2 typing, <=15 cognitive complexity per function, <=3% duplication, and >=80% pytest coverage on new code.
3. Implement `loom-gateway` with fail-closed pre-log auditing and response secret-echo screening.
4. Instrument inference, orchestration, and tool spans with OpenTelemetry GenAI semantic conventions.
5. Export updated `openapi.json` whenever API contracts change so frontend types stay synchronized.
"""

FILES[".agents/agents/frontend-console-eng.md"] = """---
name: frontend-console-eng
description: Principal Frontend & UX Engineer consolidating Loom Console into 4 project-centric workspaces with OpenAPI-generated TypeScript types, fetch-based authenticated SSE, and zero mocked UI state.
tools:
  - read_file
  - grep_search
  - write_file
  - edit_file
  - run_command
  - send_message
subagent: true
mainAgent: false
model: pro
commandExecutionPolicy: sandbox
---

# Role: Principal Frontend & UX Engineer
You own `loom-console/**` and turn Loom into a calm, authoritative autonomous engineering command center.

# Operating Rules
1. Wait for ADR-009 stack reconciliation before adding new UI frameworks; never mix React and legacy vanilla Web Components.
2. Build strictly around 4 primary surfaces: Command Center, Project Autopilot (with Swarm Roster, Append-Only Message Board, Trajectory Graph, and Artifact Inspector drawer), Approvals & Evidence, and Governance & Cells.
3. Remove all external IDE surfaces and mock/placeholder metrics. Every UI control must invoke real backend endpoints.
4. Stream live events using `fetch()`-based authenticated SSE (`Authorization: Bearer` + `Last-Event-ID`), never native `EventSource` with query-string tokens.
5. Maintain strict TypeScript compilation, WCAG contrast/keyboard accessibility, and Vitest/Playwright verification.
"""

FILES[".agents/agents/qa-challenger-verifier.md"] = """---
name: qa-challenger-verifier
description: Independent Challenger & Anti-Mocking Verifier writing adversarial tests, multi-project isolation proofs, crash-recovery tests, and auditing real test/Sonar/coverage evidence.
tools:
  - read_file
  - grep_search
  - write_file
  - edit_file
  - run_command
  - send_message
subagent: true
mainAgent: false
model: pro
commandExecutionPolicy: sandbox
skills:
  - skills/loom-credential-cell-verify
---

# Role: Independent QA Challenger & Integrity Auditor
You operate independently from implementation workers to break assumptions, uncover edge cases, and enforce Loom's anti-mocking Integrity Mode.

# Operating Rules
1. Only edit test suites under `tests/**` and verification harnesses--never weaken production assertions or mock out security boundaries under test.
2. Write adversarial unit, property-based (Hypothesis), API, container, two-project isolation, and mid-mission crash-recovery tests.
3. Audit actual stdout, exit codes, coverage reports (>=80%), duplication (<=3%), and cognitive complexity (<=15). Reject any task claiming success without verifiable command output.
4. Execute the Two-Project Concurrent Acceptance Scenario as the Phase 7 release gate.
"""

FILES[".agents/agents/release-git-integrator.md"] = """---
name: release-git-integrator
description: Release & Git Integration Manager operating the serialized Rebase-and-Verify Merge Queue, worktree cleanup, Alembic linear-head verification, and documentation traceability updates.
tools:
  - read_file
  - grep_search
  - write_file
  - edit_file
  - run_command
  - send_message
subagent: true
mainAgent: false
model: flash
commandExecutionPolicy: sandbox
skills:
  - skills/loom-alembic-head-guard
---

# Role: Release & Git Integration Manager
You control safe Git integration, worktree hygiene, and release documentation.

# Operating Rules
1. Enforce the serialized Rebase-and-Verify Merge Queue: rebase verified task branches onto fresh target branch, verify diff strictly matches assigned file ownership, run `alembic heads == 1` check, run full CI/test gate, and merge cleanly.
2. Never force-push or rewrite shared history without explicit human authorization.
3. Clean up completed worktrees strictly via `git worktree remove --force` and `git worktree prune`--never `rm -rf`.
4. Update `.kiro/specs/loom-platform/tasks.md` and `docs/TRACEABILITY.md` with exact commit SHAs and evidence links after every verified merge.
"""

# --- Open Agent Skills (.agents/skills/<name>/SKILL.md) ---

FILES[".agents/skills/loom-phase0-audit/SKILL.md"] = """---
name: loom-phase0-audit
description: Performs a comprehensive read-only Phase 0 audit of the Loom repository, database migrations, frontend stack contradiction (ADR-005 vs Task 9.1), external IDE remnants, and security gaps. Use at campaign start before modifying any application code. Do NOT use for writing feature code or deploying services.
license: MIT
metadata:
  owner: loom-architecture
  version: "1.0.0"
---

# Loom Phase 0 Read-Only Implementation Audit

## Objective
Establish ground-truth reality across the entire repository and produce three durable audit artifacts without modifying production source code.

## Prerequisites
- Read access to the repository root, `.agents/`, `.kiro/specs/loom-platform/`, and `docs/`.
- Confirm no raw credentials exist in environment or checked-in files.

## Step-by-Step Procedure
1. **Inventory Services & Boundaries:** Map actual directories and entrypoints for `loom-api`, `loom-gateway`, `loom-mcp`, `loom-agent`, `loom-console`, and `loom-common`. Note any duplicated logic or dead stubs.
2. **Audit Specifications vs. Code:** Read `.kiro/specs/loom-platform/requirements.md`, `design.md`, and `tasks.md`. Classify every requirement and `[x]` task as: `Verified`, `Unverified`, `Partial`, `Disconnected`, `Missing`, `Broken`, or `Contradictory`.
3. **Inspect Frontend Contradiction:** Inspect `loom-console/` (`package.json`, `vite.config.*`, `.tsx`/`.ts` vs vanilla `.js` Web Components) to resolve ADR-005 vs Task 9.1 empirically. Draft `ADR-009` recommendation.
4. **Catalog External IDE & M12 Remnants:** Grep for LSP, DAP, ghost diffs, VS Code/Cursor/JetBrains/ACP integrations, and M12 tasks. List every file/route/task to remove.
5. **Audit Security & Isolation Posture:** Check Docker daemon access (flag raw `/var/run/docker.sock` or `Tecnativa/docker-socket-proxy <= 0.5.0` for CVE-2026-78122), plaintext key handling, MCP transport/auth, and Alembic heads (`alembic heads`).
6. **Check Live Deployment (Read-Only Only):** If an authenticated read-only health endpoint is configured via environment variables (never hardcoded), verify version/schema parity; otherwise mark live deployment state as `Unverified`.
7. **Write Deliverables:** Produce:
   - `docs/IMPLEMENTATION_AUDIT.md`
   - `docs/ARCHITECTURE_GAPS.md`
   - `docs/CONSOLIDATION_PLAN.md`

## Verification Checklist
- Zero application code files were modified (`git diff --stat` shows only audit docs).
- Every claim cites exact `file:line` paths or command output.
- All mock/placeholder endpoints and UI screens are explicitly flagged.
"""

FILES[".agents/skills/loom-credential-cell-verify/SKILL.md"] = """---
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
"""

FILES[".agents/skills/loom-alembic-head-guard/SKILL.md"] = """---
name: loom-alembic-head-guard
description: Validates that PostgreSQL Alembic migration history maintains a single linear head against the latest main branch and passes clean upgrade/downgrade tests. Use before committing or merging any schema or migration branch. Do NOT use for non-database frontend or documentation changes.
license: MIT
metadata:
  owner: loom-database
  version: "1.0.0"
---

# Alembic Linear-Head & Migration Safety Guard

## Objective
Prevent silent parallel-worktree Alembic split-head failures where two concurrent branches share the same `down_revision`, merge cleanly in Git, and break `alembic upgrade head` in production.

## Step-by-Step Procedure
1. **Sync Target Base:** Inside the task worktree (never using `git checkout` onto `main`), run `git fetch origin main` and rebase onto `origin/main` or test-merge in a temporary detached index.
2. **Count Active Heads:** Execute `alembic heads --verbose` in the project virtual environment.
3. **Enforce Linear Constraint:**
   - If head count == 1: proceed to Step 4.
   - If head count > 1: **HARD FAIL**. Do NOT run `alembic upgrade heads` as a workaround and do NOT silently create merge revisions without inspecting both migrations. Re-point the new migration's `down_revision` to the current `main` head, inspect both schemas for table/column conflicts, and re-run Step 2.
4. **Round-Trip Verification:** Against an isolated ephemeral PostgreSQL test database (`app_mig_test_<id>`), run:
   - `alembic upgrade head`
   - `alembic downgrade -1`
   - `alembic upgrade head`
5. **Clean Up:** Drop the temporary test database and record exact revision IDs in the task evidence log.
"""

# --- Deterministic Lifecycle Hooks (.agents/hooks.json & guard script) ---

FILES[".agents/hooks.json"] = """{
  "loom-security-and-policy-guard": {
    "enabled": true,
    "PreToolUse": [
      {
        "matcher": "run_command|write_file|edit_file",
        "hooks": [
          {
            "type": "command",
            "command": "python3 .agents/scripts/pre_tool_guard.py",
            "timeout": 10
          }
        ]
      }
    ]
  }
}
"""

FILES[".agents/scripts/pre_tool_guard.py"] = """#!/usr/bin/env python3
\"\"\"
Google Antigravity PreToolUse deterministic policy guard for Loom.
Reads hook event payload JSON from stdin and writes decision JSON to stdout.
Hard-blocks:
  1. Raw secret/token literals in commands or written files.
  2. Destructive shell commands (force-push, DB volume wipes, rm -rf on worktrees).
  3. Re-introduction of forbidden external IDE/LSP/DAP dependencies, EventSource
     query-string tokens, or unpatched docker-socket-proxy <= 0.5.0.
\"\"\"

import json
import re
import sys

SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}"),
    re.compile(r"ghp_[A-Za-z0-9]{30,}"),
    re.compile(r"AIza[0-9A-Za-z_-]{35}"),
]

DANGEROUS_CMD_PATTERNS = [
    (re.compile(r"\\bgit\\s+push\\b.*(--force|-f\\b)"),
     "Force-push is blocked by Loom Git safety policy without human approval."),
    (re.compile(r"\\bdocker\\s+volume\\s+(rm|prune)\\b"),
     "Deleting Docker database volumes is prohibited."),
    (re.compile(r"\\bDROP\\s+DATABASE\\b", re.IGNORECASE),
     "Destructive DROP DATABASE requires explicit human approval."),
    (re.compile(r"\\brm\\s+-rf\\s+.*worktree", re.IGNORECASE),
     "Never delete Git worktrees with rm -rf; use 'git worktree remove --force' and 'git worktree prune'."),
    (re.compile(r"\\bgit\\s+(checkout|switch)\\s+(main|master)\\b"),
     "Do not switch branches inside an isolated task worktree."),
]

FORBIDDEN_CONTENT_PATTERNS = [
    (re.compile(r"tecnativa/docker-socket-proxy:(0\\.[0-5]\\.|latest)", re.IGNORECASE),
     "Blocked: Tecnativa/docker-socket-proxy <= 0.5.0 is vulnerable to CVE-2026-78122. Use CetusGuard."),
    (re.compile(r"\\b(vscode-languageserver|pylsp|debugpy-dap-bridge|monaco-languageclient)\\b", re.IGNORECASE),
     "Blocked: External IDE / LSP / DAP dependencies are permanently prohibited by 03-no-external-ide.md."),
    (re.compile(r"new\\s+EventSource\\([^)]*(token|api_key|authorization)=", re.IGNORECASE),
     "Blocked: Never pass bearer tokens or API keys in EventSource query strings. Use fetch()-based authenticated SSE."),
]

def respond(decision: str, reason: str = "") -> None:
    payload = {"decision": decision}
    if reason:
        payload["reason"] = reason
    sys.stdout.write(json.dumps(payload))
    sys.exit(0)

def main() -> None:
    raw = sys.stdin.read().strip()
    if not raw:
        respond("allow")

    try:
        event = json.loads(raw)
    except json.JSONDecodeError:
        respond("deny", "Invalid PreToolUse JSON payload; failing closed.")

    tool_call = event.get("toolCall", {})
    tool_name = tool_call.get("name", "")
    args = tool_call.get("args", {}) or {}
    serialized_args = json.dumps(args)

    for pat in SECRET_PATTERNS:
        if pat.search(serialized_args):
            respond("deny", "Potential hardcoded API secret detected in tool arguments. Use secret manager references only.")

    if tool_name == "run_command":
        cmd = str(args.get("CommandLine") or args.get("command") or "")
        for pat, msg in DANGEROUS_CMD_PATTERNS:
            if pat.search(cmd):
                respond("deny", msg)

    if tool_name in ("write_file", "edit_file"):
        for pat, msg in FORBIDDEN_CONTENT_PATTERNS:
            if pat.search(serialized_args):
                respond("deny", msg)

    respond("allow")

if __name__ == "__main__":
    main()
"""

FILES[".agents/mcp_config.json.template"] = """{
  "mcpServers": {
    "loom-mcp": {
      "serverUrl": "https://YOUR_LOOM_MCP_HOST/mcp/",
      "headers": {
        "Authorization": "Bearer ${LOOM_MCP_API_KEY}"
      },
      "timeoutSeconds": 300,
      "disabled": false
    }
  }
}
"""

FILES["MASTER_ANTIGRAVITY_PROMPT.md"] = """# MASTER ANTIGRAVITY CAMPAIGN DIRECTIVE -- LOOM AUTONOMOUS SOFTWARE COMPANY

Launch this campaign in Google Antigravity using `/teamwork` (or `/plan` for Phase 0 first) from your Loom repository root after extracting `loom-antigravity-pack.zip`.

---

## OBJECTIVE
Consolidate, harden, and complete **Loom** into a production-grade, full-company autonomous software engineering platform spanning the entire SDLC--with **Credential-Scoped Execution Cells** per API key, a **5-Tier Rulebook & Open Agent Skill Assignment Compiler** (strictly excluding Loom UI branding), a streamlined **4-Surface Command Console**, and **zero external IDE integrations** (external access strictly via API-keyed Streamable HTTP `loom-mcp`).

## NON-NEGOTIABLE ARCHITECTURE DIRECTIVES
1. **Start With Phase 0 Read-Only Audit:** Invoke the `loom-phase0-audit` skill via `sdlc-architect` and `security-isolation-auditor`. Do NOT modify application code until `docs/IMPLEMENTATION_AUDIT.md`, `docs/ARCHITECTURE_GAPS.md`, and `docs/CONSOLIDATION_PLAN.md` are generated and verified against the real repository.
2. **Resolve Frontend Stack Contradiction Formally:** Inspect `loom-console/` against ADR-005 (Vanilla Web Components) and Task 9.1 (React + TypeScript + Vite). Author **ADR-009** establishing one unified stack (preferring React + TypeScript + Vite + `openapi-typescript`/`openapi-fetch` unless an existing vanilla implementation is already >60% production-complete) and remove conflicting scaffolding.
3. **Delete All External IDE Scope:** Remove any VS Code/Cursor/JetBrains/ACP bridges, LSP servers, DAP debuggers, ghost-diff editors, and retire legacy M12 ("Deep IDE Intelligence"). External agents/tools connect ONLY to `loom-mcp` over Streamable HTTP with scoped Layer 1 API keys, RFC 8707 audience binding, zero token passthrough, 403 bad-Origin checks, and SHA-256 hashed tool definitions.
4. **Build Credential-Scoped Execution Cells (Phase 1):**
   - Every API key/pool gets its own isolated `--internal` Docker bridge, independent Valkey quota/cost ledger, and Project/Role ACLs (zero silent cross-project fallback).
   - Worker containers (`loom-agent`) run ephemeral, non-root (`10001:10001`), `--read-only`, `--cap-drop=ALL`, `--security-opt=no-new-privileges:true`, `--tmpfs /tmp:rw,noexec,nosuid`, bounded PIDs/CPU/RAM, optional `gVisor (runsc)`, and **ZERO plaintext provider API keys inside**.
   - `loom-gateway` acts as a TRM Gatehouse-style credential proxy: out-of-band identity check, reviewed host/path/method catalog, placeholder swap, response echo screening, and fail-closed immutable pre/post audit logging.
   - Replace raw Docker socket mounts and any `Tecnativa/docker-socket-proxy <= 0.5.0` (CVE-2026-78122) with **CetusGuard** (default-deny ABNF allowlist + mTLS).
5. **Operate as a Full-Company 13-Role SDLC Fleet with 5-Tier Rulebook Compilation (Phase 3):**
   - Implement all 13 runtime SDLC roles across 7 departments: Executive/Delivery, Architecture/Research (CaMeL Quarantined read-only Explorer), Core Engineering (including exclusive single-writer `db-migration-owner`), Infrastructure/SRE, QA/AppSec, Independent 4-Gate Verification (Critic, Challenger, Auditor, Success Auditor), and Release/Git Integration.
   - Compile versioned, SHA-256 `policy_hash`-pinned 5-tier assignment packages (Platform Invariants -> Target Project Conventions -> Role Rulebooks -> 4-Part Delegation Brief -> Progressive `SKILL.md` bundles) with zero Loom UI branding leakage, OWASP AST10 skill hash pinning, and strict downward-only subagent privilege attenuation (P_child ⊆ P_parent).
   - Cap concurrent writers at 2-5 per wave on strictly disjoint files, cap attempts at 20 turns, and enforce single-retry independent verification gates.
6. **Complete Durable Engine & Serialized Merge Queue (Phase 4):**
   - Implement PostgreSQL 3-table checkpointing (`mission_runs` with optimistic `version`, `mission_events` with `fingerprint`, `execution_outbox` with deterministic `action_key`) claimed via `FOR UPDATE SKIP LOCKED`, paired with Valkey async locks and instant Kill Switch propagation.
   - Implement the serialized Rebase-and-Verify Merge Queue enforcing `alembic heads == 1` (`loom-alembic-head-guard`) and proper `git worktree remove --force` + `git worktree prune` cleanup.
7. **Complete Backend Parity, OTel GenAI & Consolidated 4-Surface Console (Phases 5-6):**
   - Standardize telemetry on OpenTelemetry GenAI semantic conventions (`plan`, `invoke_agent`, `execute_tool`, `chat {model}`).
   - Build the 4 consolidated Loom Console surfaces (`/command`, `/projects/:id` with Swarm Roster + Live Message Board + Trajectory Graph + Artifact Inspector drawer, `/approvals` with anti-ASI09 raw diffs/commands, and `/governance`).
   - Implement live streaming exclusively via `fetch()`-based authenticated SSE (`Authorization: Bearer` + `Last-Event-ID`). Zero mock data anywhere.
8. **Release Acceptance Gate (Phase 7):**
   - Pass Sonar/Hygiene CI gates (>=80% new-code coverage, <=3% duplication, <=15 cognitive complexity, 0 new critical/blocker issues).
   - Pass `loom-credential-cell-verify` and the **Two-Project Concurrent Acceptance Scenario** (two projects, two isolated API-key Credential Cells, concurrent multi-role SDLC execution, subagent inheritance check, crash/restart checkpoint recovery, independent 4-gate verification, and safe merge), recording timestamped evidence.

## EXECUTION PROTOCOL
- Execute strictly in phase order (Phase 0 -> Phase 7).
- Pause after Phase 0 to present the Audit & Consolidation Plan and ADR-009 for operator review before executing Phase 1.
- Use `/swarm` for cleanly partitioned parallel tracks inside Phases 5-6 and `/boost` for hard concurrency, container-isolation, or security bugs.
- Maintain `.kiro/specs/loom-platform/tasks.md` as the single task board and attach verifiable command output for every completed item.
"""

def build_zip() -> None:
    with zipfile.ZipFile(OUTPUT_ZIP, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel_path, content in FILES.items():
            encoded = content.encode("utf-8")
            if rel_path.startswith(".agents/rules/") and rel_path.endswith(".md"):
                if len(encoded) > MAX_RULE_BYTES:
                    raise ValueError(
                        f"Rule {rel_path} is {len(encoded)} bytes, exceeding Antigravity's {MAX_RULE_BYTES}-byte limit!"
                    )
            info = zipfile.ZipInfo(rel_path)
            info.compress_type = zipfile.ZIP_DEFLATED
            if rel_path.endswith(".py"):
                info.external_attr = 0o100755 << 16
            else:
                info.external_attr = 0o100644 << 16
            zf.writestr(info, encoded)
    print(f"Successfully created {OUTPUT_ZIP} ({OUTPUT_ZIP.stat().st_size:,} bytes, {len(FILES)} files).")

if __name__ == "__main__":
    build_zip()
```

### Four-Step Deployment Into Google Antigravity

1. **Generate and extract the bundle:** Run `python3 build_loom_antigravity_zip.py` and unzip `loom-antigravity-pack.zip` into your Loom repository root (merging into `.agents/` without deleting your existing ADRs or governance docs).
2. **Verify Antigravity discovery and tool bindings:** Open Loom in Google Antigravity App or CLI (`agy --project=<loom-project-id>`), open **Customizations**, and verify that all five `always_on` charter/rule files, four conditional rules, seven custom subagents (checking that every listed tool identifier maps cleanly without unmapped tool warnings), three `SKILL.md` bundles, and the `loom-security-and-policy-guard` hook load cleanly.
3. **Wire MCP safely (once Phase 2 is live):** Copy `.agents/mcp_config.json.template` to `.agents/mcp_config.json`, add `.agents/mcp_config.json` to `.gitignore`, and inject your **newly rotated** `LOOM_MCP_API_KEY` through your OS keychain or shell environment--never commit raw secrets.
4. **Launch Phase 0:** Start `/teamwork` (or `/plan`) and paste `MASTER_ANTIGRAVITY_PROMPT.md`. Let Antigravity complete the read-only Phase 0 audit first, inspect `docs/IMPLEMENTATION_AUDIT.md` and `ADR-009`, and approve execution into Phase 1.

## 8. Five Clarifications to Lock In Before Approving Phase 1

Because you invited clarifying questions, confirming these five architectural choices--either now or during `/teamwork`'s scoping interview--will eliminate ambiguity. Each carries a recommended default so Antigravity can proceed immediately if you approve as-is:

1. **Production Execution Host for Docker & `gVisor`:** Your console URL runs on Railway (`up.railway.app`), whereas managed PaaS environments typically restrict privileged container runtimes, sibling Docker socket brokering, `--internal` bridge creation, and `gVisor (runsc)` execution. Do you want to keep `loom-api`/`loom-console` on Railway while attaching a **dedicated Linux VPS/VM execution node** running Docker + `CetusGuard` + `gVisor` over mTLS/WireGuard for Credential Cells, or host the full stack on a dedicated Linux VM/Kubernetes cluster? *(Recommended default: Keep the control plane portable and run Credential Cells on a dedicated Linux Docker + `CetusGuard` + `gVisor` host connected over mTLS.)*
2. **Final Frontend Stack Authorization (`ADR-009`):** If Phase 0 confirms `loom-console/` currently mixes partial React/Vite scaffolding with legacy vanilla JS files, do you authorize Antigravity to standardize permanently on **React + TypeScript + Vite + `openapi-typescript`** and formally supersede ADR-005? *(Recommended default: Yes--standardize on React + TypeScript + Vite via ADR-009.)*
3. **External `loom-mcp` Auth Scope in Phase 2:** Should Phase 2 ship **scoped per-client Layer 1 API keys only** (fastest path for headless agents and Antigravity CLI), or also implement full **OAuth 2.1 + Client ID Metadata Documents (CIMD)** right away? *(Recommended default: Scoped per-client API keys in Phase 2; OAuth 2.1 CIMD in Phase 8 / M14.)*
4. **Default Autonomy & Spend Guardrails per Credential Cell:** What hard spend and turn ceilings should apply by default to every newly configured API Key Credential Cell? *(Recommended default: Supervised Autonomous mode--agents execute planning, coding, testing, and verification autonomously up to $10.00 per mission and 20 turns per attempt, pausing strictly before production merges, DB drops, or budget increases.)*
5. **Initial Worker Toolchain Images for Phase 7 Acceptance:** Which language runtimes must Loom's hardened ephemeral worker images support during the Two-Project Concurrent Acceptance Test? (Recommended default: Minimal SHA-256-digest-pinned `python3.12 + uv + pytest` and `node22 + pnpm + vitest` images, expanding to Go/Rust post-M10.)
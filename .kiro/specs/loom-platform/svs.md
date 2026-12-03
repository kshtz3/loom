# Security Verification Specification: Loom Self-Coding Platform

**Project:** loom
**Version:** 1.0
**Status:** Draft — derived from approved BRD v0.2 and SRS v1.0
**Milestone:** M11 — Self-Coding Platform Activation

---

## 1. Purpose

This SVS defines the security invariants, 4-gate verification criteria, approval gates, and audit requirements for the Loom self-coding platform. It is the security companion to the SRS. No M11 implementation may proceed without SVS approval.

---

## 2. Security Invariants

| ID | Invariant | Enforcement |
|----|-----------|-------------|
| SVS-INV-01 | No plaintext provider API keys inside any sandbox, container, or agent context | Credentials resolved server-side by loom-gateway; agents carry Session_Token only |
| SVS-INV-02 | Audit log is append-only; no update or delete path exists | Database role restriction; no code path mutates audit rows |
| SVS-INV-03 | Every project-owned table carries `project_id`; all queries filter by it | Schema constraint + service-layer enforcement |
| SVS-INV-04 | Branch creation and source changes require approval | Approval gate in API middleware; unapproved changes return 403 |
| SVS-INV-05 | No Docker socket inside any sandbox | Container access via CetusGuard proxy only; raw socket mount prohibited |
| SVS-INV-06 | Outbound fetches validated by SSRF guard (loopback, link-local, private, metadata ranges blocked) | Shared SSRF guard in loom-common |
| SVS-INV-07 | 4-gate verification is independent: gates executed by different roles/models than implementer | Role separation in verification service |
| SVS-INV-08 | External AI integrations are project-scoped only | Credential cell ACL binds keys to project; cross-project fallback disabled |
| SVS-INV-09 | Kill switch at agent/project/platform scope halts dispatch, claims, and model calls | Hot-path check on claim, spawn, and model call |
| SVS-INV-10 | Autonomy transitions require supervisor approval | Approval gate with separation of duties |


---

## 3. Four-Gate Verification Criteria

Every self-generated artifact must pass all four gates before merge. Gates are independent — each is executed by a different role or model family than the implementer.

### Gate 1: Critic — Design and Correctness

**Purpose:** Review the generated artifact's design correctness, adherence to specs, and architectural fit.

| Criterion | Pass Condition |
|-----------|---------------|
| SVS-4G-C-01 | Artifact matches the SRS section it implements |
| SVS-4G-C-02 | No deviation from Loom folder structure rules (RULES §12) |
| SVS-4G-C-03 | Import layering respected (downward only, per ARCHITECTURE.md) |
| SVS-4G-C-04 | Full type hints on every Python function/method |
| SVS-4G-C-05 | Pydantic models for all request/response bodies |
| SVS-4G-C-06 | Route has summary and response schema (if API route) |
| SVS-4G-C-07 | MCP tool has description and JSON schema (if MCP tool) |
| SVS-4G-C-08 | No em-dash/en-dash characters; plain hyphens only |
| SVS-4G-C-09 | File under line limit; function under length limit (limits.toml) |
| SVS-4G-C-10 | Public classes/functions have docstrings |

**Reviewer:** Systems Architect or Backend Engineer (different from implementer)  
**Model tier:** Frontier reasoning, different from implementation model

### Gate 2: Challenger — Adversarial and Edge-Case Stress

**Purpose:** Attempt to break the artifact with adversarial inputs, edge cases, and stress conditions.

| Criterion | Pass Condition |
|-----------|---------------|
| SVS-4G-CH-01 | Property-based tests pass (150+ Hypothesis examples) |
| SVS-4G-CH-02 | Illegal state transitions return structured errors |
| SVS-4G-CH-03 | Unauthenticated route calls rejected (401/403) on every route |
| SVS-4G-CH-04 | SSRF guard blocks loopback, private, metadata addresses |
| SVS-4G-CH-05 | No plaintext secrets in logs, events, audit, or responses |
| SVS-4G-CH-06 | Cross-project data/file/credential/token leakage impossible |
| SVS-4G-CH-07 | Concurrent claims: exactly one grant under N simultaneous requests |
| SVS-4G-CH-08 | Lock CAS succeeds iff holder tokens match |
| SVS-4G-CH-09 | Path validation idempotent under traversal/symlink/absolute inputs |
| SVS-4G-CH-10 | Credential selection never returns ineligible credential |

**Reviewer:** QA / Test Automation Engineer or AppSec Reviewer  
**Model tier:** Cross-family frontier model

### Gate 3: Auditor — Command-Output and Integrity Verification

**Purpose:** Verify actual command stdout/stderr against the Integrity Mode; block mocked, skipped, or faked passes.

| Criterion | Pass Condition |
|-----------|---------------|
| SVS-4G-A-01 | Every done Task carries complete evidence for all required acceptance criteria |
| SVS-4G-A-02 | Evidence checksum, creator, and timestamp stored |
| SVS-4G-A-03 | No commented-out code, no unused imports/variables, no bare `except:` |
| SVS-4G-A-04 | No magic numbers outside config |
| SVS-4G-A-05 | `os.getenv`/`os.environ` only in config module |
| SVS-4G-A-06 | API routes only in `routers/` |
| SVS-4G-A-07 | No `create_all` outside throwaway test databases |
| SVS-4G-A-08 | Migration has working `downgrade()` or documented recovery |
| SVS-4G-A-09 | Migration model metadata diff check passes |
| SVS-4G-A-10 | Secret scan: no committed keys/tokens/credentials |

**Reviewer:** Integrity & Success Auditor  
**Model tier:** Frontier reasoning with deterministic tool use

### Gate 4: Success Auditor — End-to-End Milestone Acceptance

**Purpose:** Verify the complete milestone delivers against BRD requirements with live acceptance evidence.

| Criterion | Pass Condition |
|-----------|---------------|
| SVS-4G-S-01 | BR traceability: every BR requirement maps to at least one M11 task |
| SVS-4G-S-02 | `python -m hygiene.run_all` reports 0 findings |
| SVS-4G-S-03 | SonarQube gate passes for all changed files |
| SVS-4G-S-04 | Component tests pass (loom-api, loom-mcp, loom-gateway, loom-agent, loom-console) |
| SVS-4G-S-05 | Supervisor dashboard surfaces render and are informational |
| SVS-4G-S-06 | External integrations confirmed project-scoped only |
| SVS-4G-S-07 | Host runner capacity > 0; tasks can be dispatched |
| SVS-4G-S-08 | Approval gate active: branch creation/source changes require approval |
| SVS-4G-S-09 | Kill switch functional at all three scopes |
| SVS-4G-S-10 | 4-gate verification itself is audited (gate results stored in `four_gate_verdicts`) |

**Reviewer:** Git Integrator & Tech Writer or Global Orchestrator  
**Model tier:** Frontier reasoning

---

## 4. Approval Gates

| ID | Gate | Trigger | Approver | Expiry |
|----|------|---------|----------|--------|
| SVS-APP-01 | Branch creation | New worktree branch for self-coding task | Supervisor | 24 hours |
| SVS-APP-02 | Source change | Merge of generated artifact to main branch | Supervisor (not implementer) | 24 hours |
| SVS-APP-03 | Autonomy transition | `autonomous=False` → `True` for a project | Supervisor | 24 hours |
| SVS-APP-04 | Meta-skill promotion | Pending `Skill_Version` → active | Supervisor | 24 hours |
| SVS-APP-05 | High-risk operation | Any operation classified High in risk table | Supervisor | 24 hours |

All approvals record: approver, timestamp, reason. Default 24-hour expiry aborts the operation.

---

## 5. Credential Scoping

| Rule | Requirement |
|------|-------------|
| SVS-CRED-01 | Provider API keys bound to a Credential Cell per project |
| SVS-CRED-02 | Cross-project credential sharing disabled unless explicitly authorized |
| SVS-CRED-03 | Agents never receive plaintext keys; Session_Token only |
| SVS-CRED-04 | Credential revocation applies within 10 seconds |
| SVS-CRED-05 | Key rotation re-encrypts rows without data loss |
| SVS-CRED-06 | API responses show at most last 4 characters of credentials |
| SVS-CRED-07 | CLINE_API_KEY_1 and other provider keys are project-scoped to `loom` |

---

## 6. Audit Requirements

| ID | Requirement |
|----|-------------|
| SVS-AUD-01 | Every 4-gate verdict recorded in `four_gate_verdicts` (gate, verdict, reasoning, reviewer) |
| SVS-AUD-02 | Every approval decision recorded (approver, time, reason, outcome) |
| SVS-AUD-03 | Every self-coding tool generation logged (generator, artifact, status, project) |
| SVS-AUD-04 | Audit entries are append-only; no update/delete path |
| SVS-AUD-05 | Audit log fields: actor user, actor agent, action, project, target, outcome, request id, timestamp |
| SVS-AUD-06 | Read-only filtered query by actor, project, action, time range |

---

## 7. Acceptance Criteria (SVS Sign-Off)

1. All 10 security invariants enforced and testable
2. 4-gate verification implemented for all 4 gates with independence
3. All 5 approval gates functional with 24-hour default expiry
4. Credential scoping verified: project-only, no plaintext to agents
5. Audit append-only verified (no mutation path in code)
6. `python -m hygiene.run_all` reports 0 findings
7. SonarQube gate passes: zero new bugs/vulnerabilities, all hotspots reviewed

---

## 8. Traceability

| SVS ID | SRS Reference | M11 Task |
|--------|---------------|----------|
| SVS-INV-01 to SVS-INV-10 | §3.9, §3.10 | 11.6, 11.8 |
| SVS-4G-C-01 to SVS-4G-C-10 | §3.7 | 11.5 |
| SVS-4G-CH-01 to SVS-4G-CH-10 | §3.7 | 11.5 |
| SVS-4G-A-01 to SVS-4G-A-10 | §3.7 | 11.5 |
| SVS-4G-S-01 to SVS-4G-S-10 | §5 | 11.5 |
| SVS-APP-01 to SVS-APP-05 | §3.10 | 11.8 |
| SVS-CRED-01 to SVS-CRED-07 | §3.9 | 11.6 |
| SVS-AUD-01 to SVS-AUD-06 | §3.7 | 11.5 |


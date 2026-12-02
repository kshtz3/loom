"""Loom rules -> BRD -> SRS -> SVS specification pipeline."""
from collections.abc import Callable, Mapping, Sequence
import inspect
import json
import logging
from pathlib import Path
import re
from typing import Any

from lib.exceptions import KillSwitchActive
from orchestrator import compiler

logger = logging.getLogger(__name__)

MAX_RULE_BODY_CHARS = 1200
NO_PREMATURE_CODE_RULE = (
    "NO PREMATURE IMPLEMENTATION CODE: Do NOT write source code, SQL DDL, file diffs, "
    "or function bodies during BRD, SRS, or SVS synthesis. Specify requirements, tech stack, "
    "boundaries, contracts, and verification criteria only."
)

_CODE_FENCE_RE = re.compile(r"```[\s\S]*?```", re.MULTILINE)
_HEADING_RE = re.compile(r"^#[ \t]+(\S.*)$", re.MULTILINE)

_STR_ARR: dict[str, Any] = {"type": "array", "items": {"type": "string"}}


def _obj_schema(props: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": list(props.keys())}


BRD_SCHEMA: dict[str, Any] = _obj_schema({
    "problem_statement": {"type": "string"},
    "target_users": _STR_ARR,
    "functional_requirements": _STR_ARR,
    "non_functional_requirements": _STR_ARR,
    "out_of_scope": _STR_ARR,
    "assumptions": _STR_ARR,
    "success_criteria": _STR_ARR,
})

SRS_SCHEMA: dict[str, Any] = _obj_schema({
    "recommended_tech_stack": _obj_schema({
        "language": {"type": "string"}, "framework": {"type": "string"},
        "database": {"type": "string"}, "cache_queue": {"type": "string"},
        "frontend": {"type": "string"}, "testing": {"type": "string"},
        "infra": {"type": "string"}, "rationale": {"type": "string"},
    }),
    "system_requirements": _STR_ARR,
    "api_requirements": _STR_ARR,
    "data_requirements": _STR_ARR,
    "non_functional_targets": _STR_ARR,
})

SVS_SCHEMA: dict[str, Any] = _obj_schema({
    "architecture_boundaries": _STR_ARR,
    "contracts": _STR_ARR,
    "security_invariants": _STR_ARR,
    "verification_matrix": {
        "type": "array",
        "items": _obj_schema({
            "requirement": {"type": "string"},
            "verification_method": {"type": "string"},
            "expected_evidence": {"type": "string"},
        }),
    },
    "four_gate_criteria": _obj_schema({
        "critic": {"type": "string"}, "challenger": {"type": "string"},
        "auditor": {"type": "string"}, "success_auditor": {"type": "string"},
    }),
})


def _resolve_repo_root(repo_root: Path | None) -> Path:
    if repo_root is not None:
        return Path(repo_root).resolve()
    for candidate in Path(__file__).resolve().parents:
        if (candidate / ".agents" / "rules").is_dir() or (candidate / ".agents" / "RULES.md").is_file():
            return candidate
    return Path.cwd().resolve()


def _parse_frontmatter(raw_text: str) -> tuple[dict[str, str], str]:
    stripped = raw_text.lstrip()
    if not stripped.startswith("---"):
        return {}, raw_text
    parts = stripped.split("---", 2)
    if len(parts) < 3:
        return {}, raw_text
    meta: dict[str, str] = {}
    for line in parts[1].splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        clean_key = key.strip().lower()
        clean_val = value.strip().strip('"').strip("'")
        if clean_key and clean_val:
            meta[clean_key] = clean_val
    return meta, parts[2].strip()


def _clean_rule_body(body_text: str) -> str:
    clean_lines = compiler.filter_non_branding_rules(body_text.splitlines())
    joined = "\n".join(clean_lines).strip()
    if len(joined) > MAX_RULE_BODY_CHARS:
        return joined[: MAX_RULE_BODY_CHARS - 3].rstrip() + "..."
    return joined


def _parse_rule_file(path: Path, rel_source: str, default_trigger: str) -> dict[str, str] | None:
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        logger.warning("unable to read rule file %s", path)
        return None
    meta, body = _parse_frontmatter(raw)
    heading_match = _HEADING_RE.search(body)
    name = meta.get("name") or (heading_match.group(1).strip() if heading_match else path.stem)
    clean_name = " ".join(compiler.filter_non_branding_rules([name])) or path.stem
    clean_body = _clean_rule_body(body)
    if not clean_body:
        return None
    return {
        "name": clean_name, "trigger": meta.get("trigger", default_trigger),
        "description": meta.get("description", ""), "body": clean_body, "source": rel_source,
    }


def load_loom_rules(repo_root: Path | None = None) -> list[dict[str, str]]:
    """Load sorted `.agents/rules/*.md` and `.agents/RULES.md`, excluding Loom visual branding."""
    agents_dir = _resolve_repo_root(repo_root) / ".agents"
    if not agents_dir.is_dir():
        return []
    rules: list[dict[str, str]] = []
    rules_dir = agents_dir / "rules"
    if rules_dir.is_dir():
        for path in sorted(rules_dir.glob("*.md"), key=lambda p: p.name):
            parsed = _parse_rule_file(path, f".agents/rules/{path.name}", "model_decision")
            if parsed is not None:
                rules.append(parsed)
    main_rules = agents_dir / "RULES.md"
    if main_rules.is_file():
        parsed = _parse_rule_file(main_rules, ".agents/RULES.md", "always_on")
        if parsed is not None:
            rules.append(parsed)
    return rules


def summarize_rules(rules: Sequence[Mapping[str, str]], max_chars: int = 4000) -> str:
    """Render loaded Loom rules into a concise non-branding summary for prompts."""
    if not rules:
        return "- (no repository Loom rule files loaded)"
    lines: list[str] = []
    total = 0
    for rule in rules:
        name = str(rule.get("name", "unnamed"))
        trigger = str(rule.get("trigger", "always_on"))
        body = str(rule.get("body", "")).strip()
        excerpt_lines = [ln.strip() for ln in body.splitlines() if ln.strip() and not ln.strip().startswith("#")]
        excerpt = " ".join(excerpt_lines[:4])[:260]
        entry = f"- [{trigger}] {name}: {excerpt}" if excerpt else f"- [{trigger}] {name}"
        clean_entry = "\n".join(compiler.filter_non_branding_rules([entry]))
        if not clean_entry or total + len(clean_entry) + 1 > max_chars:
            continue
        lines.append(clean_entry)
        total += len(clean_entry) + 1
    return "\n".join(lines) or "- (no non-branding rules active)"


def _strip_code_blocks(text: str) -> str:
    cleaned = _CODE_FENCE_RE.sub("[code omitted per specification rule]", str(text or ""))
    return " ".join(compiler.filter_non_branding_rules([cleaned])).strip()


def _clean_str_list(items: Any, fallback: list[str]) -> list[str]:
    if not isinstance(items, list):
        return list(fallback)
    cleaned = [val for val in (_strip_code_blocks(str(item)) for item in items) if val]
    return cleaned or list(fallback)


def _render_context(project_context: Mapping[str, Any] | str) -> tuple[str, list[str]]:
    if isinstance(project_context, str):
        return _strip_code_blocks(project_context) or "(none)", []
    comps = [str(c) for c in (project_context.get("components") or []) if str(c).strip()]
    files = list((project_context.get("files") or {}).keys()) if isinstance(project_context.get("files"), Mapping) else []
    parts = []
    if comps:
        parts.append(f"Components: {', '.join(comps)}")
    if files:
        parts.append(f"Key files: {', '.join(files[:10])}")
    if project_context.get("summary"):
        parts.append(f"Summary: {_strip_code_blocks(str(project_context['summary']))}")
    if project_context.get("git"):
        parts.append(f"Git state: {_strip_code_blocks(str(project_context['git']))[:500]}")
    return ("\n".join(parts) if parts else "(repository context minimal)"), comps


def _normalize_rules_input(rules_summary: str | Sequence[Mapping[str, str]]) -> str:
    if isinstance(rules_summary, str):
        lines = compiler.filter_non_branding_rules(rules_summary.splitlines())
        return "\n".join(lines).strip() or "- (no rules supplied)"
    return summarize_rules(rules_summary)


def _invoke_llm_json(
    llm_fn: Callable[..., Any] | None,
    messages: list[dict[str, str]],
    schema: dict[str, Any],
) -> tuple[dict[str, Any] | None, str]:
    if llm_fn is None:
        return None, "deterministic_fallback"
    try:
        params = [p for p in inspect.signature(llm_fn).parameters.values()
                  if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)]
        raw = llm_fn(messages, schema) if len(params) >= 2 else llm_fn(messages)
        if isinstance(raw, tuple) and raw:
            raw = raw[0]
        if isinstance(raw, dict):
            return raw, "llm"
    except KillSwitchActive:
        raise
    except Exception as exc:
        logger.warning("spec pipeline llm_fn unavailable (%s); using deterministic fallback", type(exc).__name__)
    return None, "deterministic_fallback"


def _fallback_brd(goal: str, comps: list[str], rules_text: str) -> dict[str, Any]:
    scope_target = ", ".join(comps) if comps else "repository root"
    nfr = [
        "Enforce project quality gates, type annotations, and >=80% test coverage on new code.",
        "Maintain <=500 lines per file, <=80 lines per function, and zero em-dash or en-dash characters.",
    ]
    if "security" in rules_text.lower() or "credential" in rules_text.lower():
        nfr.append("Preserve zero-plaintext-credential sandboxes, parameterized SQL, and least-privilege scopes.")
    return {
        "problem_statement": f"Deliver the requested mission objective cleanly within {scope_target}: {goal.strip()}",
        "target_users": [
            "Operators supervising autonomous mission execution",
            "Specialist SDLC subagents executing scoped tasks",
        ],
        "functional_requirements": [
            f"Fulfill primary mission goal: {goal.strip()}",
            f"Partition work along component boundaries ({scope_target}) with explicit acceptance criteria.",
            "Verify every deliverable with deterministic tests before completion.",
        ],
        "non_functional_requirements": nfr,
        "out_of_scope": [
            "Writing premature implementation code during BRD, SRS, or SVS specification stages.",
            "External IDE integrations (LSP, DAP, editor plugins) and unapproved dependencies.",
            "Modifying files outside assigned task touch boundaries or leaking Loom Console visual branding.",
        ],
        "assumptions": [
            f"Target workspace components available: {scope_target}.",
            "Execution proceeds through Loom's bounded SDLC roles and 4-gate verification.",
        ],
        "success_criteria": [
            "All decomposed tasks map cleanly to SDLC roles with valid 5-tier compiled assignments.",
            "Independent Critic, Challenger, Auditor, and Success Auditor gates pass with real command evidence.",
        ],
    }


def generate_brd(
    goal: str,
    project_context: Mapping[str, Any] | str,
    rules_summary: str | Sequence[Mapping[str, str]],
    llm_fn: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Produce a structured BRD with an explicit rule forbidding premature implementation code."""
    ctx_text, comps = _render_context(project_context)
    rules_text = _normalize_rules_input(rules_summary)
    system_msg = f"You are the Loom Project Orchestrator producing a BRD.\n{NO_PREMATURE_CODE_RULE}"
    user_msg = (
        f"GOAL:\n{goal}\n\nPROJECT CONTEXT:\n{ctx_text}\n\n"
        f"APPLICABLE LOOM RULES:\n{rules_text}\n\n{NO_PREMATURE_CODE_RULE}\nReturn JSON matching BRD_SCHEMA."
    )
    raw, mode = _invoke_llm_json(llm_fn, [{"role": "system", "content": system_msg}, {"role": "user", "content": user_msg}], BRD_SCHEMA)
    base = _fallback_brd(goal, comps, rules_text)
    if not raw or not str(raw.get("problem_statement", "")).strip():
        return {**base, "negative_rules": [NO_PREMATURE_CODE_RULE], "mode": "deterministic_fallback"}
    return {
        "problem_statement": _strip_code_blocks(str(raw.get("problem_statement", ""))) or base["problem_statement"],
        "target_users": _clean_str_list(raw.get("target_users"), base["target_users"]),
        "functional_requirements": _clean_str_list(raw.get("functional_requirements"), base["functional_requirements"]),
        "non_functional_requirements": _clean_str_list(raw.get("non_functional_requirements"), base["non_functional_requirements"]),
        "out_of_scope": _clean_str_list(raw.get("out_of_scope"), base["out_of_scope"]),
        "assumptions": _clean_str_list(raw.get("assumptions"), base["assumptions"]),
        "success_criteria": _clean_str_list(raw.get("success_criteria"), base["success_criteria"]),
        "negative_rules": [NO_PREMATURE_CODE_RULE],
        "mode": mode,
    }


def _select_best_tech_stack(goal: str, comps: list[str], ctx_text: str) -> dict[str, str]:
    corpus = f"{goal} {' '.join(comps)} {ctx_text}".lower()
    has_ui = any(tok in corpus for tok in ("console", "frontend", "react", "ui", "tsx", "vite", "dashboard"))
    has_node_api = any(tok in corpus for tok in ("express", "nestjs", "nextjs", "next.js")) and "loom-api" not in corpus
    if has_node_api:
        return {
            "language": "TypeScript 5 (strict)", "framework": "Next.js / Fastify",
            "database": "PostgreSQL 16 with typed migrations", "cache_queue": "Valkey / Redis atomic locks",
            "frontend": "React 18 + TypeScript + Vite", "testing": "Vitest + Playwright",
            "infra": "Hardened non-root Docker containers + OpenTelemetry",
            "rationale": "Selected TypeScript full-stack runtime aligned with explicit web-app service signals and strict type safety.",
        }
    return {
        "language": "Python 3.12 + TypeScript 5" if has_ui else "Python 3.12",
        "framework": "FastAPI + Pydantic v2 + SQLAlchemy 2" + (" with React 18 + Vite" if has_ui else ""),
        "database": "PostgreSQL 16 + pgvector + linear Alembic migrations",
        "cache_queue": "Valkey (Redis-compatible) atomic leases, rate quotas, and SKIP LOCKED outbox",
        "frontend": "React 18, TypeScript, Vite, CSS design tokens" if has_ui else "Not required (headless API/service scope)",
        "testing": "pytest + real PostgreSQL test DB + OpenAPI/tsc strict checks",
        "infra": "Hardened non-root Docker containers, CetusGuard mTLS proxy, and OTel GenAI tracing",
        "rationale": (
            "Selected Python 3.12 + FastAPI + PostgreSQL 16 + Valkey as the optimal stack for durable "
            "transactional orchestration, strict schema validation, and container-isolated execution."
        ),
    }


def _fallback_srs(goal: str, brd: Mapping[str, Any], comps: list[str], ctx_text: str) -> dict[str, Any]:
    stack = _select_best_tech_stack(goal, comps, ctx_text)
    reqs = _clean_str_list(brd.get("functional_requirements"), [f"Implement system capability for: {goal.strip()}"])
    nfrs = _clean_str_list(brd.get("non_functional_requirements"), [])
    return {
        "recommended_tech_stack": stack,
        "system_requirements": [
            f"Translate BRD objective into modular service boundaries ({', '.join(comps) or 'core'}): {reqs[0]}",
            "Enforce deterministic rulebook compilation, skill routing, and 5-tier CaMeL permission attenuation.",
        ],
        "api_requirements": [
            "Typed Pydantic v2 request/response schemas and versioned OpenAPI contracts for all endpoints.",
            "Fail-closed authentication, project-scoped authorization, and consistent error envelopes.",
        ],
        "data_requirements": [
            "Persist BRD, SRS, SVS, task DAG, and 5-tier assignment hashes atomically in PostgreSQL.",
            "Maintain strictly linear Alembic migration heads and parameterized queries only.",
        ],
        "non_functional_targets": nfrs or [
            "Cognitive complexity <=15 per function, >=80% coverage, <=3% duplication, zero em-dashes.",
        ],
    }


def generate_srs(
    goal: str,
    brd: Mapping[str, Any],
    project_context: Mapping[str, Any] | str,
    rules_summary: str | Sequence[Mapping[str, str]],
    llm_fn: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Chain cumulatively from BRD to produce an SRS selecting and justifying the best tech stack."""
    ctx_text, comps = _render_context(project_context)
    rules_text = _normalize_rules_input(rules_summary)
    brd_json = json.dumps(dict(brd), indent=2, default=str)[:3500]
    system_msg = (
        "You are the Loom Systems Architect producing a System Requirements Specification (SRS) "
        "chained from the approved BRD, selecting and justifying the best tech stack.\n"
        f"{NO_PREMATURE_CODE_RULE}"
    )
    user_msg = (
        f"GOAL:\n{goal}\n\nAPPROVED BRD:\n{brd_json}\n\nPROJECT CONTEXT:\n{ctx_text}\n\n"
        f"APPLICABLE LOOM RULES:\n{rules_text}\n\n{NO_PREMATURE_CODE_RULE}\nReturn JSON matching SRS_SCHEMA."
    )
    raw, mode = _invoke_llm_json(llm_fn, [{"role": "system", "content": system_msg}, {"role": "user", "content": user_msg}], SRS_SCHEMA)
    base = _fallback_srs(goal, brd, comps, ctx_text)
    if not raw or not isinstance(raw.get("recommended_tech_stack"), Mapping):
        return {
            **base,
            "brd_problem_statement": _strip_code_blocks(str(brd.get("problem_statement", goal))),
            "negative_rules": [NO_PREMATURE_CODE_RULE],
            "mode": "deterministic_fallback",
        }
    raw_stack = raw["recommended_tech_stack"]
    base_stack = base["recommended_tech_stack"]
    stack = {k: _strip_code_blocks(str(raw_stack.get(k, ""))) or base_stack[k] for k in base_stack}
    return {
        "recommended_tech_stack": stack,
        "system_requirements": _clean_str_list(raw.get("system_requirements"), base["system_requirements"]),
        "api_requirements": _clean_str_list(raw.get("api_requirements"), base["api_requirements"]),
        "data_requirements": _clean_str_list(raw.get("data_requirements"), base["data_requirements"]),
        "non_functional_targets": _clean_str_list(raw.get("non_functional_targets"), base["non_functional_targets"]),
        "brd_problem_statement": _strip_code_blocks(str(brd.get("problem_statement", goal))),
        "negative_rules": [NO_PREMATURE_CODE_RULE],
        "mode": mode,
    }


def _fallback_svs(goal: str, brd: Mapping[str, Any], srs: Mapping[str, Any], comps: list[str]) -> dict[str, Any]:
    reqs = _clean_str_list(brd.get("functional_requirements"), [f"Deliver: {goal.strip()}"])
    sys_reqs = _clean_str_list(srs.get("system_requirements"), [])
    api_reqs = _clean_str_list(srs.get("api_requirements"), [])
    data_reqs = _clean_str_list(srs.get("data_requirements"), [])
    nfrs = _clean_str_list(srs.get("non_functional_targets") or brd.get("non_functional_requirements"), [])
    out_of_scope = _clean_str_list(brd.get("out_of_scope"), [])
    stack = srs.get("recommended_tech_stack") if isinstance(srs.get("recommended_tech_stack"), Mapping) else {}
    boundaries = [f"Component isolation across: {', '.join(comps)}." if comps else "Strict task touch-scope isolation."]
    if stack:
        boundaries.append(f"Tech stack boundary: {stack.get('language', '')} / {stack.get('framework', '')} / {stack.get('database', '')}.")
    boundaries.extend(f"Exclusion boundary: {item}" for item in out_of_scope[:2])
    contracts = api_reqs[:2] + data_reqs[:2]
    if not contracts:
        contracts = ["5-tier CaMeL downward-attenuated task assignment with deterministic SHA-256 policy_hash."]
    matrix = [
        {
            "requirement": req,
            "verification_method": "automated_unit_and_integration_tests",
            "expected_evidence": f"Real pytest or build exit code 0 proving: {req[:140]}",
        }
        for req in (reqs + sys_reqs)[:6]
    ]
    return {
        "architecture_boundaries": boundaries,
        "contracts": contracts,
        "security_invariants": [
            "Zero plaintext credentials in worker sandboxes; placeholder tokens via loom-gateway only.",
            "Untrusted repository content stays isolated in Tier 5 delimiters and never escalates permissions.",
            *(nfrs[:2]),
        ],
        "verification_matrix": matrix,
        "four_gate_criteria": {
            "critic": "Independent diff review confirms BRD/SRS/SVS alignment, modularity, and zero branding leakage.",
            "challenger": "Adversarial edge-case and permission-attenuation tests pass against real interfaces.",
            "auditor": "Hygiene checks report 0 findings and real test stdout/exit codes confirm no mocked passes.",
            "success_auditor": "All BRD success_criteria and SRS targets verified end-to-end against persisted artifacts.",
        },
    }


def _normalize_matrix(raw_matrix: Any, fallback_matrix: list[dict[str, str]]) -> list[dict[str, str]]:
    if not isinstance(raw_matrix, list):
        return fallback_matrix
    normalized: list[dict[str, str]] = []
    for entry in raw_matrix:
        if isinstance(entry, Mapping):
            req = _strip_code_blocks(str(entry.get("requirement", "")))
            method = _strip_code_blocks(str(entry.get("verification_method", ""))) or "automated_test"
            evidence = _strip_code_blocks(str(entry.get("expected_evidence", "")))
            if req and evidence:
                normalized.append({"requirement": req, "verification_method": method, "expected_evidence": evidence})
        elif isinstance(entry, str) and entry.strip():
            clean = _strip_code_blocks(entry)
            normalized.append({"requirement": clean, "verification_method": "automated_test", "expected_evidence": clean})
    return normalized or fallback_matrix


def _normalize_four_gates(raw_gates: Any, fallback_gates: dict[str, str]) -> dict[str, str]:
    if not isinstance(raw_gates, Mapping):
        return dict(fallback_gates)
    return {g: _strip_code_blocks(str(raw_gates.get(g, ""))) or fallback_gates[g]
            for g in ("critic", "challenger", "auditor", "success_auditor")}


def generate_svs(
    goal: str,
    brd: Mapping[str, Any],
    srs: Mapping[str, Any] | None,
    project_context: Mapping[str, Any] | str,
    rules_summary: str | Sequence[Mapping[str, str]],
    llm_fn: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Chain cumulatively from BRD and SRS to produce an SVS without premature code."""
    srs_doc = dict(srs) if isinstance(srs, Mapping) else {}
    ctx_text, comps = _render_context(project_context)
    rules_text = _normalize_rules_input(rules_summary)
    brd_json = json.dumps(dict(brd), indent=2, default=str)[:2500]
    srs_json = json.dumps(srs_doc, indent=2, default=str)[:2500]
    system_msg = (
        "You are the Loom Systems Architect producing a System Verification Specification (SVS) "
        "chained strictly from the approved BRD and SRS.\n"
        f"{NO_PREMATURE_CODE_RULE}"
    )
    user_msg = (
        f"GOAL:\n{goal}\n\nAPPROVED BRD:\n{brd_json}\n\nAPPROVED SRS:\n{srs_json}\n\n"
        f"PROJECT CONTEXT:\n{ctx_text}\n\nAPPLICABLE LOOM RULES:\n{rules_text}\n\n"
        f"{NO_PREMATURE_CODE_RULE}\nReturn JSON matching SVS_SCHEMA."
    )
    raw, mode = _invoke_llm_json(llm_fn, [{"role": "system", "content": system_msg}, {"role": "user", "content": user_msg}], SVS_SCHEMA)
    base = _fallback_svs(goal, brd, srs_doc, comps)
    if not raw or not raw.get("verification_matrix"):
        return {
            **base,
            "brd_problem_statement": _strip_code_blocks(str(brd.get("problem_statement", goal))),
            "srs_tech_stack": srs_doc.get("recommended_tech_stack", {}),
            "negative_rules": [NO_PREMATURE_CODE_RULE],
            "mode": "deterministic_fallback",
        }
    return {
        "architecture_boundaries": _clean_str_list(raw.get("architecture_boundaries"), base["architecture_boundaries"]),
        "contracts": _clean_str_list(raw.get("contracts"), base["contracts"]),
        "security_invariants": _clean_str_list(raw.get("security_invariants"), base["security_invariants"]),
        "verification_matrix": _normalize_matrix(raw.get("verification_matrix"), base["verification_matrix"]),
        "four_gate_criteria": _normalize_four_gates(raw.get("four_gate_criteria"), base["four_gate_criteria"]),
        "brd_problem_statement": _strip_code_blocks(str(brd.get("problem_statement", goal))),
        "srs_tech_stack": srs_doc.get("recommended_tech_stack", {}),
        "negative_rules": [NO_PREMATURE_CODE_RULE],
        "mode": mode,
    }

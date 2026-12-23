"""Workflow discovery, CRUD, and prompt expansion for Antigravity/Kiro-style `/` playbooks."""
from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from lib.exceptions import NotFoundError, ValidationFailed
from models.project import Project
from models.system import Setting
from services import events

logger = logging.getLogger(__name__)
WORKFLOW_DIRS = (".agents/workflows", ".kiro/workflows", ".loom/workflows")
WORKFLOW_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")
SETTING_PREFIX = "workflows:"

BUILTIN_WORKFLOWS: tuple[dict[str, Any], ...] = (
    {
        "id": "spec-driven-pipeline",
        "name": "Spec-Driven Pipeline (BRD -> SRS -> SVS)",
        "slash_command": "/brd",
        "description": "Draft and link BRD, SRS, SVS documents and synchronized task decomposition.",
        "mode": "spec",
        "source": "builtin",
        "steps": [
            "Audit codebase context & Atlas RepoMap for current architecture",
            "Author or update BRD requirements and acceptance criteria",
            "Generate SRS architecture contracts and SVS verification criteria",
            "Emit reviewable tasks on .kiro/specs/loom-platform/tasks.md",
        ],
        "prompt_template": (
            "Execute the Spec-Driven Pipeline (/brd -> /srs -> /svs).\n"
            "Goal: {input}\n"
            "Return structured objectives, explicit acceptance criteria, touched files, and verification plan."
        ),
    },
    {
        "id": "swarm-parallel-build",
        "name": "Swarm Parallel Build",
        "slash_command": "/swarm",
        "description": "Decompose into 2-5 disjoint specialist shards and orchestrate parallel execution.",
        "mode": "swarm",
        "source": "builtin",
        "steps": [
            "Decompose goal into disjoint file-ownership shards",
            "Assign architect, backend, frontend, and security roles",
            "Track live agent threads, handoffs, and completion status",
            "Trigger 4-gate verification and MergeQueue closure",
        ],
        "prompt_template": (
            "/swarm Coordinate bounded parallel shards across registered specialists.\n"
            "Objective: {input}\n"
            "Detail shard ownership, dependencies, and deterministic verification commands."
        ),
    },
    {
        "id": "verify-four-gates",
        "name": "4-Gate Quality & Proof Verification",
        "slash_command": "/verify",
        "description": "Run Critic, Challenger, Auditor, and Success Auditor checks with real evidence.",
        "mode": "agent",
        "source": "builtin",
        "steps": [
            "Critic: inspect architecture, naming, complexity <=15, zero em-dashes",
            "Challenger: test edge cases, negative auth, and failure paths",
            "Auditor: run full pytest/Vitest/Cargo/hygiene commands with real stdout",
            "Success Auditor: validate proof ledger freshness and task closure",
        ],
        "prompt_template": (
            "/verify Run 4-gate verification (Critic, Challenger, Auditor, Success Auditor).\n"
            "Target scope: {input}\n"
            "Identify mocked/skipped gaps and report exact commands to execute."
        ),
    },
    {
        "id": "bugfix-and-regression",
        "name": "Root-Cause Bugfix & Regression Guard",
        "slash_command": "/fix",
        "description": "Reproduce failure, trace root cause across stack, fix cleanly, and lock regression test.",
        "mode": "agent",
        "source": "builtin",
        "steps": [
            "Reproduce exact failure from logs, tracebacks, or screenshots",
            "Locate root cause via codebase search before editing",
            "Apply minimal modular fix and add adversarial regression test",
            "Verify affected unit, integration, and hygiene suites pass",
        ],
        "prompt_template": (
            "Diagnose and fix root cause cleanly without workarounds.\n"
            "Issue: {input}\n"
            "List inspected files, root cause, minimal patch strategy, and regression test."
        ),
    },
    {
        "id": "security-isolation-audit",
        "name": "Execution Cell & OWASP ASI/AST Audit",
        "slash_command": "/audit-sec",
        "description": "Audit Credential Cells, CetusGuard mTLS, MCP tool pins, and CaMeL quarantine.",
        "mode": "plan",
        "source": "builtin",
        "steps": [
            "Verify zero plaintext secrets in sandbox envs, logs, and git diff",
            "Validate CetusGuard allowlist/mTLS and `--internal` network isolation",
            "Audit MCP token scopes, SHA-256 tool pins, and CaMeL untrusted boundaries",
        ],
        "prompt_template": (
            "Run a security & isolation audit checking OWASP ASI01-10 / AST01-10 and ADR-012/ADR-013.\n"
            "Focus: {input}"
        ),
    },
)


def _setting_key(project_id: str | None) -> str:
    return f"{SETTING_PREFIX}{project_id or 'global'}"


def _load_custom_map(db: Session | None, project_id: str | None) -> dict[str, dict[str, Any]]:
    if db is None or not hasattr(db, "get"):
        return {}
    row = db.get(Setting, _setting_key(project_id))
    if row is None or not isinstance(row.value, dict):
        return {}
    items = row.value.get("v")
    return {str(k): v for k, v in items.items() if isinstance(v, dict)} if isinstance(items, dict) else {}


def _parse_markdown_workflow(path: Path) -> dict[str, Any] | None:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return None
    wf_id = re.sub(r"[^a-z0-9_-]+", "-", path.stem.lower()).strip("-") or "workflow"
    name = path.stem.replace("_", " ").replace("-", " ").title()
    description = ""
    mode = "agent"
    slash_command = f"/{wf_id}"
    body = raw.strip()
    if body.startswith("---"):
        parts = body.split("---", 2)
        if len(parts) == 3:
            header, body = parts[1], parts[2].strip()
            for line in header.splitlines():
                key, sep, val = line.partition(":")
                if not sep:
                    continue
                k, v = key.strip().lower(), val.strip().strip('"').strip("'")
                if k == "name" and v:
                    name = v
                elif k == "description" and v:
                    description = v
                elif k in ("slash", "slash_command", "command") and v:
                    slash_command = v if v.startswith("/") else f"/{v}"
                elif k == "mode" and v:
                    mode = v
    steps = [
        line.lstrip("-*0123456789. ").strip()
        for line in body.splitlines()
        if re.match(r"^\s*(?:[-*]|\d+\.)\s+", line)
    ][:12]
    return {
        "id": wf_id,
        "name": name,
        "slash_command": slash_command,
        "description": description or (steps[0] if steps else "Workspace markdown workflow"),
        "mode": mode,
        "source": "workspace",
        "path": path.name,
        "steps": steps,
        "prompt_template": body or name,
    }


def _scan_workspace_workflows(db: Session | None, project_id: str | None) -> list[dict[str, Any]]:
    if db is None or not project_id or not hasattr(db, "get"):
        return []
    project = db.get(Project, project_id)
    if project is None or not project.root_path:
        return []
    root = Path(project.root_path)
    if not root.is_dir():
        return []
    found: list[dict[str, Any]] = []
    for rel_dir in WORKFLOW_DIRS:
        wf_dir = root / rel_dir
        if not wf_dir.is_dir():
            continue
        for md in sorted(wf_dir.glob("*.md"))[:40]:
            parsed = _parse_markdown_workflow(md)
            if parsed is not None:
                parsed["path"] = f"{rel_dir}/{md.name}"
                found.append(parsed)
    return found


def list_workflows(db: Session | None, project_id: str | None = None) -> list[dict[str, Any]]:
    """Return built-in, workspace-discovered, and saved custom workflows (newest custom overrides matching id)."""
    by_id: dict[str, dict[str, Any]] = {w["id"]: dict(w) for w in BUILTIN_WORKFLOWS}
    for wf in _scan_workspace_workflows(db, project_id):
        by_id[wf["id"]] = wf
    for wf_id, wf in _load_custom_map(db, project_id).items():
        by_id[wf_id] = {**wf, "id": wf_id, "source": "custom"}
    return list(by_id.values())


def get_workflow(db: Session | None, project_id: str | None, workflow_id: str) -> dict[str, Any]:
    clean_id = (workflow_id or "").strip().lower()
    for wf in list_workflows(db, project_id):
        if wf["id"] == clean_id or wf.get("slash_command", "").lower() == clean_id:
            return wf
    raise NotFoundError(f"workflow {workflow_id} not found")


def save_workflow(
    db: Session,
    project_id: str | None,
    *,
    workflow_id: str,
    name: str,
    description: str = "",
    slash_command: str = "",
    steps: list[str] | None = None,
    prompt_template: str = "",
    mode: str = "agent",
    actor: str = "operator",
) -> dict[str, Any]:
    clean_id = re.sub(r"[^a-z0-9_-]+", "-", (workflow_id or name).strip().lower()).strip("-")
    if not WORKFLOW_ID_RE.match(clean_id):
        raise ValidationFailed("workflow_id must be 2-64 lowercase alphanumeric, dash, or underscore characters", field="id")
    cmd = (slash_command or f"/{clean_id}").strip()
    if not cmd.startswith("/"):
        cmd = f"/{cmd}"
    entry = {
        "id": clean_id,
        "name": name.strip() or clean_id,
        "slash_command": cmd,
        "description": description.strip() or f"Custom workflow {name.strip()}",
        "mode": mode if mode in ("ask", "plan", "agent", "swarm", "spec") else "agent",
        "source": "custom",
        "steps": [str(s).strip() for s in (steps or []) if str(s).strip()][:20],
        "prompt_template": (prompt_template or name).strip()[:16000],
    }
    key = _setting_key(project_id)
    current = _load_custom_map(db, project_id)
    current[clean_id] = entry
    row = db.get(Setting, key)
    if row is None:
        db.add(Setting(key=key, value={"v": current}))
    else:
        row.value = {"v": current}
    events.record(db, "workflow.saved", f"Saved workflow {clean_id}", actor=actor, project_id=project_id)
    db.commit()
    return entry


def delete_workflow(db: Session, project_id: str | None, workflow_id: str, actor: str = "operator") -> bool:
    key = _setting_key(project_id)
    current = _load_custom_map(db, project_id)
    if workflow_id not in current:
        return False
    del current[workflow_id]
    row = db.get(Setting, key)
    if row is not None:
        row.value = {"v": current}
    events.record(db, "workflow.deleted", f"Deleted workflow {workflow_id}", actor=actor, project_id=project_id)
    db.commit()
    return True


def expand_workflow_prompt(workflow: dict[str, Any], user_input: str = "") -> str:
    """Render workflow playbook template with optional user input and step list."""
    template = str(workflow.get("prompt_template") or workflow.get("description") or workflow.get("name") or "")
    cleaned_input = user_input.strip() or str(workflow.get("name") or "Run workflow")
    rendered = template.replace("{input}", cleaned_input) if "{input}" in template else f"{template}\n\nGoal: {cleaned_input}"
    steps = workflow.get("steps") or []
    if steps and "Workflow steps:" not in rendered:
        step_lines = "\n".join(f"{idx}. {step}" for idx, step in enumerate(steps, start=1))
        rendered = f"{rendered}\n\nWorkflow steps:\n{step_lines}"
    return rendered.strip()
